"""Upload ingestion: decryption, multi-format loading and 26-channel harmonization.

The public entry points are intentionally ordered:

``decrypt_if_needed`` -> ``load_any_eeg_bytes`` -> ``harmonize_to_26_channels``

Every expected ingestion failure raises ``ValueError`` so the API can return an
explicit ``Unscored`` response instead of a generic server error.
"""

from __future__ import annotations

import io
import logging
import re
import tempfile
from pathlib import Path
from typing import Any

import h5py
import mne
import numpy as np
from cryptography.fernet import Fernet, InvalidToken
from scipy.io import loadmat

from app.eeg.formats import array_recording, load_package, read_native
from app.eeg.harmonization import harmonize_to_26_channels as harmonize_to_26_channels
from app.eeg.harmonization import normalized_name
from app.eeg.schema import EXPECTED_CHANNELS

logger = logging.getLogger(__name__)

_TARGET_BY_NORMALIZED = {re.sub(r"[^a-z0-9]", "", channel.lower()): channel for channel in EXPECTED_CHANNELS}
_SFREQ_KEYS = {
    "fs",
    "sfreq",
    "srate",
    "samplingrate",
    "samplerate",
    "samplingfrequency",
    "frequency",
    "hz",
}
_LABEL_KEYS = {
    "labels",
    "label",
    "channels",
    "channel",
    "chnames",
    "channelnames",
    "chanlocs",
    "electrodes",
    "clab",
    "names",
}
_DATA_KEYS = {
    "data",
    "eeg",
    "signal",
    "signals",
    "raw",
    "recording",
    "x",
    "array",
}
_MAT_SIGNATURE = b"MATLAB"
_HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"
_FERNET_PREFIX = b"gAAAA"


def decrypt_if_needed(raw_bytes: bytes, key: str | None = None) -> bytes:
    """Decrypt a Fernet-encrypted upload when ``EEG_ENCRYPTION_KEY`` is set.

    Plain EEG/MAT payloads pass through unchanged. A payload that looks like a
    Fernet token but has no usable key raises ``ValueError``.
    """
    if not raw_bytes:
        raise ValueError("The uploaded file is empty.")

    fernet: Fernet | None = None
    if key:
        try:
            fernet = Fernet(key.encode("utf-8"))
        except (TypeError, ValueError) as exc:
            raise ValueError("EEG_ENCRYPTION_KEY is not a valid Fernet key.") from exc

    if fernet is not None:
        try:
            return fernet.decrypt(raw_bytes)
        except InvalidToken:
            pass

    if raw_bytes.startswith(_FERNET_PREFIX):
        raise ValueError(
            "The uploaded file is encrypted. Configure a valid EEG_ENCRYPTION_KEY "
            "on the backend to decrypt it."
        )
    return raw_bytes


def _suffix_from_name(filename: str | None) -> str:
    return Path(filename or "").suffix.lower()


def _is_hdf5(payload: bytes) -> bool:
    return payload.find(_HDF5_SIGNATURE, 0, 1024) >= 0


def _sniff_suffix(raw_bytes: bytes) -> str | None:
    if len(raw_bytes) >= 8 and raw_bytes[1:8] == b"BIOSEMI":
        return ".bdf"
    if raw_bytes.startswith(b"GDF "):
        return ".gdf"
    if raw_bytes.startswith(b"0       "):
        return ".edf"
    if raw_bytes.startswith(b"FIFF"):
        return ".fif"
    if raw_bytes.startswith(_MAT_SIGNATURE):
        return ".mat"
    if _is_hdf5(raw_bytes):
        return ".mat"
    return None


def load_any_eeg_bytes(
    raw_bytes: bytes,
    filename: str | None = None,
    metadata_override: dict[str, Any] | None = None,
) -> mne.io.BaseRaw:
    """Load BDF, EDF, FIF, EEGLAB SET, or MAT (v5-v7.2 and v7.3) bytes."""
    suffix = _suffix_from_name(filename)
    detected = _sniff_suffix(raw_bytes)
    if detected and suffix != ".set":
        suffix = detected

    if suffix == ".zip":
        return load_package(raw_bytes, lambda b: _mat_bytes_to_raw(b, metadata_override))
    if suffix == ".mat":
        return _mat_bytes_to_raw(raw_bytes, metadata_override)
    if suffix in {".csv", ".npy", ".vhdr", ".eeg", ".vmrk", ".fdt"}:
        raise ValueError("Package the recording with its metadata or companion files in one ZIP.")
    if suffix in {".bdf", ".edf", ".gdf", ".fif", ".set"}:
        raw = _load_with_mne(raw_bytes, suffix)
        meta: dict[str, Any] = {**getattr(raw, "_attune_metadata", {}), "format": suffix[1:].upper()}
        if metadata_override and metadata_override.get("condition"):
            meta["condition"] = metadata_override["condition"]
        raw._attune_metadata = meta
        return raw
    raise ValueError("Unsupported file type. Upload EDF, BDF, GDF, FIF, SET, MAT or a recording ZIP.")


def _load_with_mne(raw_bytes: bytes, suffix: str) -> mne.io.BaseRaw:
    with tempfile.TemporaryDirectory(prefix="attune-eeg-load-") as temp_dir:
        stem = "recording_raw" if suffix == ".fif" else "recording"
        path = Path(temp_dir) / f"{stem}{suffix}"
        path.write_bytes(raw_bytes)
        try:
            return read_native(path)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(
                f"Could not read the {suffix.upper()} recording. "
                "Check that the file is a complete, uncorrupted EEG file."
            ) from exc


def _normalized_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", Path(key).name.lower())


def _as_scalar(value: Any) -> float | None:
    try:
        array = np.asarray(value).squeeze()
    except Exception:
        return None
    if array.ndim != 0:
        return None
    try:
        number = float(array)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _decode_text(value: Any) -> str | None:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8", errors="ignore").strip() or None
        except Exception:
            return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, np.bytes_):
        return bytes(value).decode("utf-8", errors="ignore").strip() or None
    if isinstance(value, np.str_):
        return str(value).strip() or None
    return None


def _coerce_labels(value: Any) -> list[str] | None:
    if value is None:
        return None

    if isinstance(value, (str, bytes, np.bytes_, np.str_)):
        text = _decode_text(value)
        return [text] if text else None
    if isinstance(value, dict):
        for field in ("labels", "label", "names", "name"):
            if field in value:
                labels = _coerce_labels(value[field])
                if labels:
                    return labels
        return None
    if hasattr(value, "_fieldnames"):
        for field in ("labels", "label", "names", "name"):
            if field in value._fieldnames:
                labels = _coerce_labels(getattr(value, field))
                if labels:
                    return labels
        return None

    if isinstance(value, np.ndarray):
        if value.dtype.kind in {"U", "S"}:
            labels = [_decode_text(item) for item in value.reshape(-1)]
            valid = [label for label in labels if label]
            return valid or None
        if value.dtype == object:
            labels = []
            for item in value.reshape(-1):
                if hasattr(item, "_fieldnames") or isinstance(item, dict):
                    nested = _coerce_labels(item)
                    if nested and len(nested) == 1:
                        labels.append(nested[0])
                    elif nested:
                        return nested
                else:
                    text = _decode_text(item)
                    if text:
                        labels.append(text)
            return labels or None
        return _decode_char_matrix(value)

    if isinstance(value, (list, tuple)):
        labels = [label for item in value if (label := _decode_text(item))]
        return labels or None

    return None


def _iter_mat_entries(value: Any, key: str, depth: int = 0):
    if depth > 10:
        return
    if isinstance(value, dict):
        for child_key, child in value.items():
            if not str(child_key).startswith("__"):
                yield from _iter_mat_entries(child, str(child_key), depth + 1)
        return
    if hasattr(value, "_fieldnames"):
        for field in value._fieldnames:
            yield from _iter_mat_entries(getattr(value, field), field, depth + 1)
        return
    if isinstance(value, np.ndarray) and value.dtype == object and value.size <= 10_000:
        yield key, value
        for item in value.reshape(-1):
            if hasattr(item, "_fieldnames"):
                yield from _iter_mat_entries(item, key, depth + 1)
        return
    yield key, value


def _mat_entries(payload: bytes) -> list[tuple[str, Any]]:
    if _is_hdf5(payload):
        return _h5_entries(payload)
    try:
        mat = loadmat(
            io.BytesIO(payload),
            squeeze_me=True,
            struct_as_record=False,
            chars_as_strings=True,
        )
    except NotImplementedError:
        return _h5_entries(payload)
    except Exception as exc:
        raise ValueError("Could not parse the MAT file.") from exc

    return list(_iter_mat_entries(mat, "root"))


def _find_sfreq(entries: list[tuple[str, Any]]) -> float | None:
    for key, value in entries:
        if _normalized_key(key) in _SFREQ_KEYS:
            number = _as_scalar(value)
            if number is not None and 1.0 <= number <= 100_000.0:
                return number
    return None


def _find_labels(entries: list[tuple[str, Any]]) -> list[str] | None:
    for key, value in entries:
        normalized = _normalized_key(key)
        if normalized in _LABEL_KEYS or "label" in normalized or "chan" in normalized:
            labels = _coerce_labels(value)
            if labels and len(labels) >= 2:
                return labels
    return None


def inspect_mat_bytes(raw_bytes: bytes) -> dict[str, Any]:
    """Inspect a MAT (v5-v7.2 or v7.3) file and return 2D array candidates and any embedded metadata."""
    entries = _mat_entries(raw_bytes)
    variables: list[dict[str, Any]] = []
    for key, value in entries:
        if isinstance(value, np.ndarray) and value.dtype.kind in "fiu" and value.ndim == 2:
            variables.append(
                {
                    "name": key,
                    "shape": [int(value.shape[0]), int(value.shape[1])],
                    "dtype": str(value.dtype),
                }
            )
    labels = _find_labels(entries)
    sfreq = _find_sfreq(entries)
    values = {_normalized_key(k): v for k, v in entries}
    units = next(
        (_coerce_labels(values[k]) for k in ("units", "unit", "voltageunits", "dataunits") if k in values),
        None,
    )
    unit = units[0] if units and len(set(units)) == 1 else None
    condition = _decode_text(values.get("condition"))
    reference = _decode_text(values.get("reference"))
    missing: list[str] = []
    if not variables:
        missing.append("data_variable")
    if not labels:
        missing.append("labels")
    if sfreq is None:
        missing.append("sfreq")
    if not unit:
        missing.append("units")
    return {
        "variables": variables,
        "detected": {
            "data_variable": variables[0]["name"] if len(variables) == 1 else None,
            "labels": labels,
            "sfreq": sfreq,
            "units": unit,
            "condition": condition,
            "reference": reference,
        },
        "missing": missing,
    }


def _select_mat_array(
    entries: list[tuple[str, Any]],
    channel_count: int,
    preferred_name: str | None = None,
) -> np.ndarray:
    candidates = [
        (key, value)
        for key, value in entries
        if isinstance(value, np.ndarray)
        and value.dtype.kind in "fiu"
        and value.ndim == 2
        and channel_count in value.shape
    ]
    if preferred_name:
        exact = [value for key, value in candidates if key == preferred_name or _normalized_key(key) == _normalized_key(preferred_name)]
        if len(exact) == 1:
            return exact[0]
        if not exact:
            raise ValueError(f"Selected MAT variable '{preferred_name}' does not match {channel_count} channels.")
    named = [value for key, value in candidates if _normalized_key(key) in _DATA_KEYS]
    possible = named or [value for _, value in candidates]
    if len(possible) != 1:
        raise ValueError("Provide one continuous, uniquely identifiable EEG data array matching the labels.")
    return possible[0]


def _mat_bytes_to_raw(
    raw_bytes: bytes,
    metadata_override: dict[str, Any] | None = None,
) -> mne.io.BaseRaw:
    entries = _mat_entries(raw_bytes)
    override = metadata_override or {}

    raw_labels = override.get("channels") or override.get("labels")
    labels = (
        [str(item).strip() for item in raw_labels if str(item).strip()]
        if isinstance(raw_labels, list) and raw_labels
        else _find_labels(entries)
    )
    raw_sfreq = override.get("sfreq")
    sfreq = (
        float(raw_sfreq)
        if isinstance(raw_sfreq, (int, float)) and np.isfinite(raw_sfreq)
        else _find_sfreq(entries)
    )
    if not labels or sfreq is None:
        raise ValueError("MAT files require explicit electrode names and sampling-rate metadata.")

    preferred_var = override.get("data_variable") if isinstance(override.get("data_variable"), str) else None
    array = _select_mat_array(entries, len(labels), preferred_name=preferred_var)
    if array.ndim != 2:
        raise ValueError("Export continuous 2D MAT data with one unambiguous labelled channel axis.")

    orientation = override.get("orientation")
    if orientation == "channels_by_samples":
        if array.shape[0] != len(labels):
            raise ValueError("Selected data array rows do not match the declared channel count.")
        data = array
    elif orientation == "samples_by_channels":
        if array.shape[1] != len(labels):
            raise ValueError("Selected data array columns do not match the declared channel count.")
        data = array.T
    else:
        if sum(n == len(labels) for n in array.shape) != 1:
            raise ValueError("Export continuous 2D MAT data with one unambiguous labelled channel axis.")
        data = array if array.shape[0] == len(labels) else array.T

    values = {_normalized_key(k): v for k, v in entries}
    override_unit = override.get("units") if isinstance(override.get("units"), str) and override.get("units").strip() else None
    if override_unit:
        unit = override_unit.strip()
        unit_source = "User-confirmed MAT voltage units: " + unit
    else:
        units = next((_coerce_labels(values[k]) for k in ("units", "unit", "voltageunits", "dataunits") if k in values), None)
        if not units or len(set(units)) != 1:
            raise ValueError("Declare calibrated voltage units for the MAT recording.")
        unit = units[0]
        unit_source = "Declared MAT voltage units: " + unit

    raw = array_recording(data, labels, sfreq, unit, _coerce_labels(values.get("types")))
    raw._attune_metadata = {
        "format": "MAT",
        "units": unit_source,
        "reference": (
            override.get("reference")
            if isinstance(override.get("reference"), str) and override.get("reference").strip()
            else _decode_text(values.get("reference"))
        ),
        "condition": (
            override.get("condition")
            if isinstance(override.get("condition"), str) and override.get("condition").strip()
            else _decode_text(values.get("condition"))
        ),
    }
    return raw


def _iter_h5_datasets(group, prefix="", visited=None):
    visited = set() if visited is None else visited
    if group.id in visited or len(visited) >= 4096:
        raise ValueError("Repeated or excessive groups in the MAT recording.")
    visited.add(group.id)
    for name in group:
        if not isinstance(group.get(name, getlink=True), h5py.HardLink):
            raise ValueError("MAT recordings must be self-contained.")
        item = group[name]
        path = f"{prefix}/{name}" if prefix else name
        if isinstance(item, h5py.Dataset):
            if item.external or item.is_virtual or item.nbytes > 64 * 1024 * 1024:
                raise ValueError("MAT dataset is external or exceeds the supported decoded size.")
            yield path, item
        elif isinstance(item, h5py.Group):
            yield from _iter_h5_datasets(item, path, visited)


def _h5_char_text(value: Any) -> str | None:
    array = np.asarray(value)
    if array.ndim == 0:
        return None
    codes = [int(code) for code in array.reshape(-1) if int(code) != 0]
    text = "".join(chr(code) for code in codes).strip()
    return text or None


def _h5_reference_value(handle: h5py.File, reference: Any, depth: int = 0) -> Any:
    if depth > 8 or not reference:
        return None
    try:
        item = handle[reference]
    except Exception:
        return None
    if isinstance(item, h5py.Dataset):
        try:
            value = item[()]
        except Exception:
            return None
        matlab_class = item.attrs.get("MATLAB_class")
        if isinstance(matlab_class, bytes):
            matlab_class = matlab_class.decode("ascii", errors="ignore")
        if matlab_class == "char":
            return _h5_char_text(value)
        return value
    if isinstance(item, h5py.Group):
        return {name: _h5_reference_value(handle, item[name].ref, depth + 1) for name in item
                if isinstance(item.get(name, getlink=True), h5py.HardLink)}
    return None


def _h5_entries(payload: bytes) -> list[tuple[str, Any]]:
    entries: list[tuple[str, Any]] = []
    try:
        with h5py.File(io.BytesIO(payload), "r") as handle:
            datasets = list(_iter_h5_datasets(handle))
            if sum(dataset.nbytes for _, dataset in datasets) > 128 * 1024 * 1024:
                raise ValueError("Decoded MAT arrays exceed the supported size.")
            for path, dataset in datasets:
                try:
                    value = dataset[()]
                except Exception:
                    continue
                if h5py.check_dtype(ref=dataset.dtype) is not None:
                    value = np.asarray(
                        [
                            _h5_reference_value(handle, reference)
                            for reference in np.asarray(value).reshape(-1)
                        ],
                        dtype=object,
                    )
                entries.append((path, value))
    except Exception as exc:
        raise ValueError("Could not parse the MAT v7.3 file.") from exc
    return entries


def _char_label_score(labels: list[str]) -> int:
    if len(labels) < 2 or len(labels) > 512:
        return -1
    if not all(re.fullmatch(r"[A-Za-z0-9 _.-]+", label) for label in labels):
        return -1

    score = 0
    for label in labels:
        normalized = normalized_name(label)
        if normalized and normalized in _TARGET_BY_NORMALIZED:
            score += 20
        elif len(label) <= 8:
            score += 2
        else:
            score -= 4
    return score


def _decode_char_matrix(value: np.ndarray) -> list[str] | None:
    if value.ndim != 2 or not np.issubdtype(value.dtype, np.number):
        return None

    candidates: list[list[str]] = []
    for matrix in (value, value.T):
        labels: list[str] = []
        for row in matrix:
            text = "".join(chr(int(code)) for code in row if int(code) != 0).strip()
            if text:
                labels.append(text)
        candidates.append(labels)

    scored = [(score, labels) for labels in candidates if (score := _char_label_score(labels)) > 0]
    if not scored:
        return None
    return max(scored, key=lambda item: item[0])[1]
