"""Participant-level paired montage comparison. Run from backend with -m scripts.evaluate_montages."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import mne
import numpy as np
from scipy.signal import welch

from app.eeg.features import extract_recording_features, plv_matrices
from app.eeg.harmonization import harmonize_to_26_channels, template_positions
from app.eeg.ingestion import load_any_eeg_bytes
from app.eeg.preprocessing import preprocess_raw
from app.eeg.schema import BANDS, EXPECTED_CHANNELS

BASE19 = [n for n in EXPECTED_CHANNELS if n not in {"FC3", "FCz", "FC4", "CP3", "CPz", "CP4", "Oz"}]


def compare(raw, reference, retained):
    adapted = harmonize_to_26_channels(raw.copy().pick(retained))
    mapping = json.loads(adapted.info["description"])
    estimated = mapping["interpolated_channels"]
    channels = estimated or list(EXPECTED_CHANNELS)
    truth = reference.get_data(picks=channels)
    estimate = adapted.get_data(picks=channels)
    rmse = np.sqrt(np.mean((truth - estimate)**2, axis=1))
    sd = truth.std(axis=1)
    if np.any(sd == 0) or np.any(estimate.std(axis=1) == 0):
        raise ValueError("A comparison channel has zero variance.")
    corr = ((truth - truth.mean(axis=1, keepdims=True)) *
            (estimate - estimate.mean(axis=1, keepdims=True))).mean(axis=1) / (sd * estimate.std(axis=1))
    original = preprocess_raw(reference.copy())
    changed = preprocess_raw(adapted)
    lookup = dict(zip(changed.starts, changed.windows, strict=True))
    aligned = [(w, lookup[t]) for t, w in zip(original.starts, original.windows, strict=True) if t in lookup]
    if not aligned:
        raise ValueError("No common accepted windows remain for comparison.")
    left, right = (tuple(w) for w in zip(*aligned, strict=True))
    before, after = [extract_recording_features(w, original.sfreq) for w in (left, right)]
    indices = [EXPECTED_CHANNELS.index(n) for n in channels]
    def spectrum(windows):
        freq, power = welch(np.stack(windows)[:, indices], fs=original.sfreq, nperseg=512)
        return freq, power.mean(axis=0)
    freq, p = spectrum(left)
    _, q = spectrum(right)
    band_errors = {}
    for name, (lo, hi) in BANDS.items():
        keep = (freq >= lo) & (freq < hi)
        band_errors[f"{name}_power_abs_difference_uv2"] = float(np.mean(np.abs(
            p[:, keep].sum(axis=1) - q[:, keep].sum(axis=1))) * (freq[1] - freq[0]) * 1e12)
    # Exclude the unit diagonal. Evaluate the full harmonized graph, including measured-estimated edges.
    edges = np.triu_indices(len(EXPECTED_CHANNELS), k=1)
    plv_error = np.mean([np.abs(plv_matrices(a, original.sfreq) - plv_matrices(b, original.sfreq))
                         [:, edges[0], edges[1]].mean(axis=1) for a, b in aligned], axis=0)
    keep = (freq >= 1) & (freq <= 45)
    floor = np.finfo(float).tiny
    db_error = np.abs(10 * np.log10(np.maximum(p[:, keep], floor)) - 10 * np.log10(np.maximum(q[:, keep], floor)))
    metrics = {"descriptive_weight_abs_difference": abs(before.plv_reliability - after.plv_reliability), "rmse_uv": float(rmse.mean() * 1e6), "nrmse": float((rmse / sd).mean()),
               "pearson_r": float(corr.mean()), "psd_mae_db": float(db_error.mean()),
               "common_windows": len(aligned), **band_errors}
    for band, error in zip(BANDS, plv_error, strict=True):
        metrics[f"{band}_plv_edge_mae"] = float(error)
    for key in before.named:
        if not key.startswith("ec_eo_"):
            metrics[f"feature_abs_difference/{key}"] = abs(before.named[key] - after.named[key])
    return metrics, before, after


def synthetic(participant, condition):
    rng = np.random.default_rng(41 + participant * 2 + (condition == "EO"))
    positions = template_positions()
    names = [*EXPECTED_CHANNELS, "F1", "F2", "P1", "P2", "C1", "C2"]
    xyz = np.array([positions[n] for n in names])
    t = np.arange(2000) / 250
    basis = np.sin(2 * np.pi * np.array([3, 6, 10, 18, 35])[:, None] * t + rng.uniform(0, 3, (5, 1)))
    weights = np.column_stack((xyz, xyz[:, 0]**2 * 10, xyz[:, 1]**2 * 10))
    signal = weights @ basis * 1e-4 + rng.normal(0, 2e-6, (len(names), len(t)))
    return mne.io.RawArray(signal, mne.create_info(names, 250, "eeg"), verbose=False)


def evaluate(manifest, directory, *, synthetic_data=False):
    grouped = defaultdict(list)
    owners, recordings = set(), {}
    for index, subject in enumerate(manifest["participants"]):
        uid, split = subject["id"], subject["split"]
        if uid in owners or split not in {"development", "test"}:
            raise ValueError("Each participant must occur once, in one preassigned split.")
        owners.add(uid)
        pairs = defaultdict(dict)
        for condition in ("EC", "EO"):
            if synthetic_data:
                raw = synthetic(index, condition)
            else:
                path = directory / subject[condition]
                payload = path.read_bytes()
                raw = load_any_eeg_bytes(payload, path.name)
            representative = harmonize_to_26_channels(raw)
            if json.loads(representative.info["description"])["interpolated_channels"]:
                raise ValueError("Validation requires all 26 targets measured as ground truth.")
            digest = hashlib.sha256(representative.get_data().tobytes()).digest()
            if digest in recordings:
                raise ValueError("A recording is duplicated across participants or conditions.")
            recordings[digest] = uid
            for montage, kept in manifest["montages"].items():
                metrics, before, after = compare(raw, representative, kept or raw.ch_names)
                pairs[montage][condition] = (metrics, before, after)
        for montage, pair in pairs.items():
            ec, eo = pair["EC"], pair["EO"]
            metrics = {k: (v + eo[0][k]) / 2 for k, v in ec[0].items()}
            b, a = ec[1].with_ec_eo_reactivity(eo[1]), ec[2].with_ec_eo_reactivity(eo[2])
            for key in b.named:
                if key.startswith("ec_eo_"):
                    metrics[f"feature_abs_difference/{key}"] = abs(b.named[key] - a.named[key])
            grouped[(montage, split)].append(metrics)
    if {s for _, s in grouped} != {"development", "test"}:
        raise ValueError("Provide independent development and held-out test participants.")
    summaries = {}
    for (montage, split), rows in grouped.items():
        summaries.setdefault(montage, {})[split] = {
            "participants": len(rows),
            "participant_mean": {k: float(np.mean([r[k] for r in rows])) for k in rows[0]},
        }
    # A preliminary development-only tolerance can be examined on independent test participants.
    # It does not authorize production classification.
    quantile = float(manifest.get("development_nrmse_quantile", 0.95))
    if not 0 < quantile <= 1:
        raise ValueError("development_nrmse_quantile must lie in (0, 1].")
    for name, item in summaries.items():
        limit = float(np.quantile([r["nrmse"] for r in grouped[name, "development"]], quantile))
        item["development_nrmse_quantile"] = quantile
        item["development_nrmse_limit"] = limit
        item["held_out_fraction_within_development_limit"] = float(np.mean([r["nrmse"] <= limit for r in grouped[name, "test"]]))
    return {"synthetic": synthetic_data, "montages": summaries,
            "classifier_metrics": None, "graph_embedding_similarity": None,
            "limitation": "Training graph and classifier contract unavailable. Signal metrics cannot establish classification agreement or performance."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--manifest", type=Path)
    group.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    if args.synthetic:
        manifest = {"participants": [{"id": str(i), "split": "test" if i >= 2 else "development"} for i in range(4)],
                    "montages": {"native26": list(EXPECTED_CHANNELS), "standard19": BASE19,
                                 "standard21": [*BASE19, "FCz", "CPz"], "dense32": None}}
    else:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    mne.set_log_level("ERROR")
    print(json.dumps(evaluate(manifest, args.manifest.parent if args.manifest else Path.cwd(),
                              synthetic_data=args.synthetic), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
