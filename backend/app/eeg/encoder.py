"""Pure-NumPy loader and inference forward pass for ``best_graph_encoder.pt``.

Reads the saved PyTorch ZIP/pickle checkpoint directly using Python's standard
``zipfile`` and ``pickletools`` modules so inference works without requiring
PyTorch to be installed on the API server, while validating every tensor shape
against the saved checkpoint.
"""

from __future__ import annotations

import io
import pickletools
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.eeg.schema import EXPECTED_CHANNELS

_LAYER_NORM_EPS = 1e-5
_TOP_K_EDGES = 8
_RELIABILITY_KAPPA = 0.7
_RELIABILITY_TAU = 0.08


def _softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    shifted = x - np.max(x, axis=axis, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.maximum(np.sum(exp, axis=axis, keepdims=True), 1e-12)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


def _relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(x, 0.0)


def _gelu(x: np.ndarray) -> np.ndarray:
    return 0.5 * x * (1.0 + np.tanh(np.sqrt(2.0 / np.pi) * (x + 0.044715 * (x**3))))


def _layer_norm(x: np.ndarray, weight: np.ndarray, bias: np.ndarray) -> np.ndarray:
    mean = np.mean(x, axis=-1, keepdims=True)
    var = np.var(x, axis=-1, keepdims=True)
    return ((x - mean) / np.sqrt(var + _LAYER_NORM_EPS)) * weight + bias


def _row_normalize_topk(adj: np.ndarray, k: int = _TOP_K_EDGES) -> np.ndarray:
    """Keep top-k non-negative edges per node (plus self-loops) and row-normalize."""
    n = adj.shape[-1]
    out = np.maximum(adj, 0.0).copy()
    if k < n:
        idx = np.argpartition(out, n - k, axis=-1)[..., : n - k]
        np.put_along_axis(out, idx, 0.0, axis=-1)
    out = out + np.eye(n, dtype=out.dtype)
    row_sum = np.maximum(np.sum(out, axis=-1, keepdims=True), 1e-8)
    return out / row_sum


def _load_pt_tensors(pt_path: Path) -> tuple[dict[str, np.ndarray], dict[str, object]]:
    """Extract float32 tensors and metadata from a PyTorch ZIP checkpoint."""
    with zipfile.ZipFile(pt_path, "r") as archive:
        pkl_candidates = [name for name in archive.namelist() if name.endswith("data.pkl")]
        if not pkl_candidates:
            raise ValueError("Invalid PyTorch checkpoint: missing data.pkl.")
        ops = list(pickletools.genops(io.BytesIO(archive.read(pkl_candidates[0]))))

        # Map storage key (e.g. '0', '1', ...) -> shape tuple by scanning rebuild_tensor_v2 args.
        # In the checkpoint pickle stream, each tensor entry appears as:
        # <name_str> ... 'storage' 'FloatStorage' '<storage_id>' '<device>' <numel> ... <shape_tuple>
        tensors: dict[str, np.ndarray] = {}
        metadata: dict[str, object] = {}
        prefix = pkl_candidates[0].rsplit("/", 1)[0]

        known_keys = {
            "band_logits": (5,),
            "w_corr": (26, 26),
            "x_mean": (1, 1, 5),
            "x_std": (1, 1, 5),
            "spatial.lin1.weight": (24, 5),
            "spatial.lin1.bias": (24,),
            "spatial.norm1.weight": (24,),
            "spatial.norm1.bias": (24,),
            "transition_plus.lin1.weight": (24, 5),
            "transition_plus.lin1.bias": (24,),
            "transition_plus.norm1.weight": (24,),
            "transition_plus.norm1.bias": (24,),
            "transition_minus.lin1.weight": (24, 5),
            "transition_minus.lin1.bias": (24,),
            "transition_minus.norm1.weight": (24,),
            "transition_minus.norm1.bias": (24,),
            "task_embedding.weight": (2, 4),
            "fuse.0.weight": (24, 76),
            "fuse.0.bias": (24,),
            "fuse.1.weight": (24,),
            "fuse.1.bias": (24,),
            "window_score.weight": (1, 24),
            "window_score.bias": (1,),
            "aux_head.weight": (1, 24),
            "aux_head.bias": (1,),
        }

        for i, (op, arg, _) in enumerate(ops):
            if op.name in {"SHORT_BINUNICODE", "BINUNICODE"} and arg in known_keys:
                # Find the storage ID string ('0'..'24') within the next 12 ops
                storage_id: str | None = None
                for _, sub_arg, _ in ops[i + 1 : i + 12]:
                    if isinstance(sub_arg, str) and sub_arg.isdigit():
                        storage_id = sub_arg
                        break
                if storage_id is None:
                    raise ValueError(f"Could not locate storage for tensor '{arg}'.")
                raw = archive.read(f"{prefix}/data/{storage_id}")
                arr = np.frombuffer(raw, dtype="<f4").astype(np.float64)
                expected_shape = known_keys[arg]
                if arr.size != int(np.prod(expected_shape)):
                    raise ValueError(
                        f"Tensor '{arg}' has {arr.size} elements, expected {expected_shape}."
                    )
                tensors[arg] = arr.reshape(expected_shape)
            elif op.name in {"SHORT_BINUNICODE", "BINUNICODE"} and arg in {"epoch", "val_loss", "val_auc", "n_channels"}:
                for sub_op, sub_arg, _ in ops[i + 1 : i + 5]:
                    if sub_op.name in {"BININT", "BININT1", "BININT2", "BINFLOAT"} and isinstance(sub_arg, (int, float)):
                        metadata[arg] = sub_arg
                        break

        missing = sorted(set(known_keys) - set(tensors))
        if missing:
            raise ValueError(f"Checkpoint is missing required tensors: {', '.join(missing)}.")
        return tensors, metadata


@dataclass
class RgAgtlEncoder:
    """Reconstructed RG-AGTL graph encoder backed by ``best_graph_encoder.pt`` weights."""

    weights: dict[str, np.ndarray]
    metadata: dict[str, object]
    embedding_dim: int = 24
    channels: tuple[str, ...] = EXPECTED_CHANNELS

    @classmethod
    def from_checkpoint(cls, pt_path: Path) -> RgAgtlEncoder:
        weights, metadata = _load_pt_tensors(pt_path)
        return cls(weights=weights, metadata=metadata)

    def encode_condition(
        self,
        log_band_power: np.ndarray,
        plv_connectivity: np.ndarray,
        task_index: int,
    ) -> np.ndarray:
        """Encode one recording condition into window embeddings of shape ``(W, 24)``.

        Parameters
        ----------
        log_band_power:
            Array of shape ``(W, 26, 5)`` containing ``log10(band_power_v2)``.
        plv_connectivity:
            Array of shape ``(W, 5, 26, 26)`` containing per-window PLV matrices.
        task_index:
            ``0`` for Eyes Closed, ``1`` for Eyes Open.
        """
        w = self.weights
        n_windows = log_band_power.shape[0]
        if n_windows == 0:
            return np.zeros((0, self.embedding_dim), dtype=np.float64)

        # 1. Standardize 5-band log power using training statistics from checkpoint
        x = (log_band_power - w["x_mean"]) / np.maximum(w["x_std"], 1e-6)  # (W, 26, 5)

        # 2. Band-weighted PLV + learned w_corr adaptive graph
        band_weights = _softmax(w["band_logits"], axis=0).reshape(1, 5, 1, 1)
        a_base = np.sum(plv_connectivity * band_weights, axis=1)  # (W, 26, 26)
        a_adapt = _row_normalize_topk(a_base + w["w_corr"][None, :, :], k=_TOP_K_EDGES)

        # 3. Spatial graph branch: (W, 26, 26) @ (W, 26, 5) -> (W, 26, 5) -> node mean -> (W, 24)
        h_spatial_nodes = _relu(
            _layer_norm(
                np.matmul(a_adapt, x) @ w["spatial.lin1.weight"].T + w["spatial.lin1.bias"],
                w["spatial.norm1.weight"],
                w["spatial.norm1.bias"],
            )
        )
        h_spatial = np.mean(h_spatial_nodes, axis=1)  # (W, 24)

        # 4. Reliability-gated graph transition branches across consecutive windows
        h_plus = np.zeros((n_windows, self.embedding_dim), dtype=np.float64)
        h_minus = np.zeros((n_windows, self.embedding_dim), dtype=np.float64)
        if n_windows > 1:
            delta_a = a_adapt[1:] - a_adapt[:-1]  # (W-1, 26, 26)
            reliability = np.clip(
                np.abs(delta_a) / _RELIABILITY_TAU,
                1.0 - _RELIABILITY_KAPPA,
                1.0,
            )
            a_plus = _row_normalize_topk(_relu(delta_a) * reliability, k=_TOP_K_EDGES)
            a_minus = _row_normalize_topk(_relu(-delta_a) * reliability, k=_TOP_K_EDGES)

            h_plus_nodes = _relu(
                _layer_norm(
                    np.matmul(a_plus, x[1:]) @ w["transition_plus.lin1.weight"].T
                    + w["transition_plus.lin1.bias"],
                    w["transition_plus.norm1.weight"],
                    w["transition_plus.norm1.bias"],
                )
            )
            h_minus_nodes = _relu(
                _layer_norm(
                    np.matmul(a_minus, x[1:]) @ w["transition_minus.lin1.weight"].T
                    + w["transition_minus.lin1.bias"],
                    w["transition_minus.norm1.weight"],
                    w["transition_minus.norm1.bias"],
                )
            )
            h_plus[1:] = np.mean(h_plus_nodes, axis=1)
            h_minus[1:] = np.mean(h_minus_nodes, axis=1)

        # 5. Task embedding + Fusion (76 -> 24)
        task_vec = np.broadcast_to(
            w["task_embedding.weight"][task_index][None, :],
            (n_windows, 4),
        )
        fused_in = np.concatenate([h_spatial, h_plus, h_minus, task_vec], axis=-1)  # (W, 76)
        fused = _gelu(
            _layer_norm(
                fused_in @ w["fuse.0.weight"].T + w["fuse.0.bias"],
                w["fuse.1.weight"],
                w["fuse.1.bias"],
            )
        )
        return fused  # (W, 24)

    def pool_subject(self, window_embeddings: np.ndarray) -> np.ndarray:
        """Attention-pool window embeddings ``(W_total, 24)`` into a ``(24,)`` subject embedding."""
        w = self.weights
        logits = (window_embeddings @ w["window_score.weight"].T + w["window_score.bias"]).reshape(-1)
        attn = _softmax(logits, axis=0).reshape(-1, 1)
        return np.sum(window_embeddings * attn, axis=0)  # (24,)
