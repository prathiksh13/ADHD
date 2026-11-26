"""Transient montage assessment and signal analysis. The deployed RG-AGTL contract is unresolved."""
from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.eeg.artifacts import EegModel

from app.eeg.features import extract_recording_features
from app.eeg.harmonization import MontageError, harmonize_to_26_channels
from app.eeg.ingestion import decrypt_if_needed, load_any_eeg_bytes
from app.eeg.preprocessing import EegValidationError, preprocess_raw
from app.eeg.schema import BAND_ORDER, EXPECTED_CHANNELS
from app.eeg.visualizations import recording_visualizations

MODEL_LIMITATION = (
    "ADHD classification is unavailable. The original encoder, preprocessing contract and "
    "classifier feature order have not been verified together."
)
_CONDITIONS = {"ec": "Eyes Closed", "eyes closed": "Eyes Closed", "restec": "Eyes Closed",
               "eo": "Eyes Open", "eyes open": "Eyes Open", "resteo": "Eyes Open"}


def _check_condition(raw, label):
    metadata = getattr(raw, "_attune_metadata", {})
    declared = metadata.get("condition")
    descriptions = [str(v).strip().casefold().replace("_", " ") for v in raw.annotations.description]
    evidence = {_CONDITIONS[s] for s in descriptions if s in _CONDITIONS}
    if declared:
        condition = _CONDITIONS.get(str(declared).strip().casefold())
        if not condition:
            raise ValueError("Recording condition metadata must specify EC or EO.")
        evidence.add(condition)
    if evidence - {label}:
        raise ValueError("Recording condition conflicts with its upload field. Export one condition per file.")
    return "Recording metadata and upload field" if evidence else "Explicit upload field"


def confidence_level(probability: float, threshold: float) -> str:
    """Classify confidence by distance from the decision threshold."""
    distance = abs(probability - threshold)
    if distance >= 0.20:
        return "High"
    if distance >= 0.10:
        return "Moderate"
    return "Borderline"


def analyze_recording(
    raw_bytes: bytes | None,
    filename: str | None,
    eo_bytes: bytes | None,
    eo_filename: str | None,
    model: EegModel | None,
    settings: Settings,
    *,
    ec_metadata: dict[str, Any] | None = None,
    eo_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    reports, plots, reasons, features = [], [], [], {}
    window_embeddings: list[np.ndarray] = []
    fingerprints = set()
    inputs = [
        ("Eyes Closed", raw_bytes, filename, ec_metadata, 0),
        ("Eyes Open", eo_bytes, eo_filename, eo_metadata, 1),
    ]
    for label, payload, name, meta_override, task_idx in inputs:
        if payload is None:
            continue
        report = {"condition": label, "required_channels": list(EXPECTED_CHANNELS),
                  "model_compatibility": "incompatible"}
        try:
            decoded = decrypt_if_needed(payload, settings.eeg_encryption_key)
            raw = load_any_eeg_bytes(decoded, name, metadata_override=meta_override)
            aligned = harmonize_to_26_channels(raw)
            report.update(json.loads(aligned.info["description"]))
            report["condition_source"] = _check_condition(raw, label)
            wave = aligned.get_data()
            fingerprint = (raw.info["sfreq"], wave.shape, hashlib.sha256(wave.tobytes()).digest())
            if fingerprint in fingerprints:
                raise ValueError("The same signal was supplied for both conditions. Provide distinct EC and EO recordings.")
            fingerprints.add(fingerprint)
            report["signal_quality"] = "Checking windows"
            rec = preprocess_raw(aligned, target_sfreq=settings.eeg_target_sfreq,
                                 window_seconds=settings.eeg_window_seconds, window_overlap=settings.eeg_window_overlap,
                                 reject_amplitude_uv=settings.eeg_reject_amplitude_uv)
            values = extract_recording_features(rec.windows, rec.sfreq)
            left, right = np.triu_indices(len(EXPECTED_CHANNELS), k=1)
            measured = np.isin(EXPECTED_CHANNELS, report["measured_channels"])
            direct = measured[left] & measured[right]
            edges = values.connectivity[:, left, right]
            report["mean_plv_by_band"] = {
                name: {kind: round(float(edges[i, mask].mean()), 5) if mask.any() else None
                       for kind, mask in (("measured_pairs", direct), ("pairs_with_estimates", ~direct))}
                for i, name in enumerate(BAND_ORDER)
            }
            features[label] = values
            if (
                model is not None
                and model.available
                and model.encoder is not None
                and hasattr(values, "window_log_band_power")
                and hasattr(values, "window_connectivity")
            ):
                cond_emb = model.encoder.encode_condition(
                    values.window_log_band_power,
                    values.window_connectivity,
                    task_index=task_idx,
                )
                if cond_emb.shape[0] > 0:
                    window_embeddings.append(cond_emb)
            report.update(final_sfreq_hz=rec.sfreq, windows_accepted=rec.windows_analyzed,
                          windows_rejected=rec.windows_rejected, signal_quality="Accepted windows available",
                          model_compatibility="Compatible" if model and model.available else "Signal analysis only")
            plots.append(recording_visualizations(rec, report, label))
        except (ValueError, EegValidationError) as exc:
            if isinstance(exc, MontageError):
                report.update(exc.report)
            if isinstance(exc, EegValidationError):
                report.update(exc.details or {})
            report.update(reason=str(exc), model_compatibility="incompatible", signal_quality="Analysis unavailable")
            reasons.append(f"{label}: {exc}")
        reports.append(report)

    ec, eo = features.get("Eyes Closed"), features.get("Eyes Open")
    primary = ec or eo
    combined = ec.with_ec_eo_reactivity(eo) if ec and eo else primary
    breakdown = {k: round(v, 6) for k, v in combined.named.items()
                 if primary and (eo or not k.startswith("ec_eo_"))} if combined else {}
    total_windows = sum(r.get("windows_accepted", 0) for r in reports)
    model_status = model.status() if model is not None else {}

    if combined is not None and model is not None and model.available and total_windows > 0:
        if model.encoder is not None and window_embeddings:
            all_windows = np.concatenate(window_embeddings, axis=0)
            classifier_input = model.encoder.pool_subject(all_windows)
            graph_encoder_used = True
        elif model.encoder is None:
            classifier_input = combined.values
            graph_encoder_used = False
        else:
            classifier_input = None
            graph_encoder_used = False

        if classifier_input is not None:
            probabilities = model.predict_proba(classifier_input)
            adhd_probability = min(max(model.adhd_probability(float(probabilities[0, 1])), 0.0), 1.0)
            threshold = float(model.threshold)
            prediction = "ADHD" if adhd_probability >= threshold else "Control"
            inference_mode = (
                "Combined EC/EO"
                if (ec and eo)
                else ("Eyes Closed only" if ec else "Eyes Open only")
            )
            validation_status = (
                "Paired EC/EO protocol (TDBRAIN-aligned)"
                if (ec and eo)
                else "Single-condition inference (unvalidated; EC/EO reactivity unavailable)"
            )
            return {
                "status": "Scored",
                "prediction": prediction,
                "probability": round(adhd_probability, 6),
                "control_probability": round(1.0 - adhd_probability, 6),
                "threshold": threshold,
                "confidence_level": confidence_level(adhd_probability, threshold),
                "inference_mode": inference_mode,
                "validation_status": validation_status,
                "windows_analyzed": total_windows,
                "ec_eo_recording_used": bool(ec and eo),
                "biomarker_highlights": {
                    "frontal_theta_rel": round(combined.frontal_theta_rel, 6),
                    "frontal_posterior_theta_gradient": round(combined.frontal_posterior_theta_gradient, 6),
                    "ec_eo_theta_reactivity": (
                        None if combined.ec_eo_theta_reactivity is None else round(combined.ec_eo_theta_reactivity, 6)
                    ),
                },
                "biomarker_breakdown": breakdown,
                "visualizations": plots,
                "analysis": {
                    "model_compatibility": "compatible",
                    "graph_encoder_used": graph_encoder_used,
                    "encoder_name": "RG-AGTL (best_graph_encoder.pt)" if graph_encoder_used else "None",
                    "classifier_name": "XGBoost (best_xgboost.json)",
                    "encoder_embedding_dim": int(classifier_input.shape[-1]),
                    "validation_status": validation_status,
                    "artifact_version": model.artifact_version,
                    "threshold_source": model_status.get("threshold_source"),
                    "scaler_loaded": model_status.get("scaler_loaded", False),
                    "harmonization_version": "attune-montage-v1",
                    "recordings": reports,
                    "limitations": [
                        "Model output is research information from the RG-AGTL + XGBoost prototype and is not an ADHD diagnosis.",
                        *(
                            [
                                "Single-condition inference omits cross-condition EC/EO contrast and has not been separately validated."
                            ]
                            if not (ec and eo)
                            else []
                        ),
                        *reasons,
                    ],
                },
            }

    inference_mode = (
        "Combined EC/EO"
        if (ec and eo)
        else ("Eyes Closed only" if ec else ("Eyes Open only" if eo else "Unavailable"))
    )
    return {
        "status": "Unscored", "prediction": "Unscored", "probability": None,
        "inference_mode": inference_mode,
        "reason": " ".join([*reasons, MODEL_LIMITATION if not (model and model.available) else "No usable EEG windows were available for classification."]),
        "ec_eo_recording_used": bool(ec and eo),
        "windows_analyzed": total_windows,
        "biomarker_breakdown": breakdown, "visualizations": plots,
        "analysis": {"model_compatibility": "incompatible" if reasons else "unverified_training_contract",
                     "artifact_version": model.artifact_version if model else "unavailable",
                     "harmonization_version": "attune-montage-v1", "recordings": reports},
    }
