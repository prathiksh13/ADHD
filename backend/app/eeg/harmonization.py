"""Named-electrode mapping and geometry-checked spherical spline reconstruction."""
from __future__ import annotations

import json
import re
from functools import lru_cache

import mne
import numpy as np
from scipy.linalg import orthogonal_procrustes
from scipy.spatial.distance import cdist, pdist

from app.eeg.schema import EXPECTED_CHANNELS

ALIASES = {"t3": "T7", "t4": "T8", "t5": "P7", "t6": "P8"}
REFERENCE_SUFFIX = re.compile(r"[-_ ]+(ref|avg|average|le|a1|a2|m1|m2)$", re.I)
AUX = re.compile(r"^(ecg|ekg|eog|heog|veog|emg|exg|stim|status|trigger|trig|aux|resp|misc|gnd|ref|a[12]$|m[12]$)", re.I)


class MontageError(ValueError):
    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


@lru_cache(maxsize=1)
def template_positions():
    montage = mne.channels.make_standard_montage("standard_1020")
    head = mne.channels.transform_to_head(montage)
    return head.get_positions()["ch_pos"]


def normalized_name(label):
    label = re.sub(r"^eeg[\s:_-]*", "", label.strip(), flags=re.I)
    name = REFERENCE_SUFFIX.sub("", label).strip().lower()
    return ALIASES.get(name, name).lower()


def _unit_vectors(points, origin):
    radii = np.linalg.norm(points - origin, axis=1)
    if np.any(radii < 0.025) or np.any(radii > 0.20):
        raise ValueError("Electrode positions must describe a scalp in head coordinates in metres.")
    return (points - origin) / radii[:, None]


def _reconstruct(donors, missing, positions, targets, sfreq, samples, report):
    points = np.array([positions[name] for name in donors])
    if len(points) < 4 or np.linalg.matrix_rank(points - points.mean(axis=0)) < 3:
        raise ValueError("Insufficient measured channel coverage to fit a three-dimensional scalp.")
    if points[:, 0].min() >= 0 or points[:, 0].max() <= 0:
        raise ValueError("Insufficient measured channel coverage across the left and right scalp.")
    # Least-squares sphere centre, common to source and destination.
    design = np.column_stack((2 * points, np.ones(len(points))))
    origin = np.linalg.lstsq(design, (points**2).sum(axis=1), rcond=None)[0][:3]
    u = _unit_vectors(points, origin)
    v = _unit_vectors(np.array([targets[n] for n in missing]), origin)
    if np.min(pdist(u)) < 1e-4:
        raise ValueError("Duplicate electrode positions make spline interpolation unstable.")
    distances = np.arccos(np.clip(v @ u.T, -1, 1))
    nearest = distances.argmin(axis=1)
    spacing = np.arccos(np.clip(u @ u.T, -1, 1))
    np.fill_diagonal(spacing, np.inf)
    report["spatial_coverage"] = {
        "max_nearest_angle_deg": round(float(np.rad2deg(distances.min(axis=1).max())), 2),
        "donor_count": len(donors),
    }
    # Guard against extrapolation across a large gap or an entirely absent region.
    # These are geometric QC checks for descriptive plots, never prediction thresholds.
    if (np.any(distances.min(axis=1) > spacing.min(axis=1)[nearest] * 1.5)
            or any(np.min(u[:, i]) >= 0 or np.max(u[:, i]) <= 0 for i in (0, 1))):
        raise ValueError("Insufficient measured channel coverage around missing electrodes.")
    basis = mne.io.RawArray(np.eye(len(donors)), mne.create_info(donors, sfreq, "eeg"), verbose=False)
    basis.set_montage(mne.channels.make_dig_montage(ch_pos={n: positions[n] for n in donors}, coord_frame="head"))
    dest = mne.channels.make_dig_montage(ch_pos={n: targets[n] for n in missing}, coord_frame="head")
    try:
        weights = basis.interpolate_to(dest, origin=origin, method="spline", reg=1e-5).get_data(picks=missing)
    except Exception as exc:
        raise ValueError("MNE could not construct a spherical spline for these positions.") from exc
    gain = np.linalg.norm(weights, axis=1).max()
    if not np.isfinite(weights).all() or not np.allclose(weights.sum(axis=1), 1, atol=1e-5) or gain > 3:
        raise ValueError("The interpolation weights failed numerical stability checks.")
    report["spatial_coverage"]["max_noise_gain"] = round(float(gain), 4)
    return weights @ samples


def _head_targets(positions, missing, template):
    # Fit a proper similarity transform from named template anchors to recorded head space.
    common = [n for n in positions if n in template]
    if len(common) < 4:
        raise ValueError("At least four named scalp anchors are needed to align recorded positions.")
    a, b = np.array([template[n] for n in common]), np.array([positions[n] for n in common])
    ac, bc = a - a.mean(0), b - b.mean(0)
    if np.linalg.matrix_rank(ac) < 3 or np.linalg.matrix_rank(bc) < 3:
        raise ValueError("Recorded electrode anchors are spatially degenerate.")
    rotation, singular_sum = orthogonal_procrustes(ac, bc)
    scale = singular_sum / np.sum(ac**2)
    error = np.linalg.norm(ac @ rotation * scale - bc, axis=1)
    spacing = cdist(b, b)
    np.fill_diagonal(spacing, np.inf)
    if np.linalg.det(rotation) <= 0 or not 0.5 <= scale <= 1.5 or error.max() > np.median(spacing.min(axis=1)):
        raise ValueError("Recorded positions cannot be aligned reliably to the target head montage.")
    return {n: (template[n] - a.mean(0)) @ rotation * scale + b.mean(0) for n in missing}


def harmonize_to_26_channels(raw):
    metadata = getattr(raw, "_attune_metadata", {})
    report = {
        "input_channel_count": len(raw.ch_names), "original_channels": list(raw.ch_names),
        "required_channels": list(EXPECTED_CHANNELS), "original_sfreq_hz": float(raw.info["sfreq"]),
        "duration_seconds": raw.n_times / raw.info["sfreq"], "measured_channels": [],
        "original_channel_types": raw.get_channel_types(),
        "interpolated_channels": [], "missing_channels": list(EXPECTED_CHANNELS),
        "excluded_channels": [], "unknown_channels": [], "bad_channels": [],
        "position_source": "unavailable", "interpolation_method": "none",
        "reference": metadata.get("reference") or "unspecified",
        "reference_compatibility": "Training reference unverified",
        "model_compatibility": "unverified", "warnings": [], "spatial_coverage": {},
        "format": metadata.get("format", "MNE Raw"), "voltage_unit_source": metadata.get("units", "Recording calibration (MNE volts)"),
    }
    if len(raw.ch_names) > 512 or any(len(n) > 64 for n in raw.ch_names):
        raise ValueError("Channel metadata exceeds the supported size.")
    try:
        return _harmonize(raw, report)
    except ValueError as exc:
        report["model_compatibility"] = "incompatible"
        raise MontageError(str(exc), report) from exc


def _harmonize(raw, report):
    names = raw.ch_names
    if not np.isfinite(raw.info["sfreq"]) or raw.info["sfreq"] <= 90:
        raise ValueError("The sampling rate must exceed 90 Hz for the 45 Hz analysis band.")
    if not isinstance(report["reference"], str) or len(report["reference"]) > 128:
        raise ValueError("Provide one common reference for the EEG channels.")
    if re.search("bipolar|laplacian|derivation|csd", report["reference"], re.I) or raw.info.get("custom_ref_applied") == 2:
        raise ValueError("This spatial reference is incompatible. Export common-reference scalp potentials.")
    template = template_positions()
    lookup = {n.lower(): n for n in template}
    montage = raw.get_montage()
    geometry = montage.get_positions() if montage is not None else {}
    recorded = geometry.get("ch_pos", {})
    indices, positions, refs, seen = {}, {}, set(), set()
    for i, (original, kind) in enumerate(zip(names, raw.get_channel_types(), strict=True)):
        key = normalized_name(original)
        name = lookup.get(key)
        if kind != "eeg" or AUX.match(key):
            report["excluded_channels"].append(original)
            continue
        if re.search(r"[-_]\d+$", key) and re.split("[-_]", key)[0] in lookup:
            raise ValueError("Ambiguous duplicate electrode labels in the recording.")
        if "-" in key:
            raise ValueError("Bipolar or ambiguous electrode derivation. Export common-reference scalp EEG.")
        if name is None and (original not in recorded or not re.fullmatch(r"(?:e|eeg|ch)?\d+", key)):
            report["unknown_channels"].append(original)
            report["excluded_channels"].append(original)
            continue
        name = name or original
        if name in seen:
            raise ValueError(f"Ambiguous duplicate electrode mapping for {name}.")
        seen.add(name)
        if original in raw.info["bads"]:
            report["bad_channels"].append(original)
            continue
        suffix = REFERENCE_SUFFIX.search(original)
        refs.add(suffix.group(1).lower().replace("average", "avg") if suffix else "")
        wave = raw.get_data(picks=[i])[0]
        if not len(wave) or not np.isfinite(wave).all() or np.ptp(wave) == 0:
            report["bad_channels"].append(original)
            continue
        indices[name] = i
        if original in recorded and np.isfinite(recorded[original]).all():
            positions[name] = recorded[original]
    if len(refs) > 1:
        raise ValueError("Incompatible mixed reference suffixes across EEG channels.")
    if refs - {""}:
        report["reference"] = next(iter(refs))
    measured = [n for n in EXPECTED_CHANNELS if n in indices]
    missing = [n for n in EXPECTED_CHANNELS if n not in indices]
    report.update(measured_channels=measured, missing_channels=missing,
                  excluded_channel_count=len(names) - len(measured))
    if not measured:
        raise ValueError("No usable target electrode identities or locations. Provide named electrodes and matching coordinates.")
    if positions and (geometry["coord_frame"] != "head" or len(positions) != len(indices)):
        raise ValueError("Partial or non-head electrode coordinates require a complete head-space montage.")
    if positions:
        xyz = np.asarray(list(positions.values()))
        if np.max(np.abs(xyz)) > .30 or (len(xyz) > 1 and np.min(pdist(xyz)) < 1e-5):
            raise ValueError("Invalid head coordinates. Check electrode positions, duplicate locations and metre units.")
    report["position_source"] = "Recording head coordinates (metres)" if positions else "MNE standard_1020 template by electrode name"
    report["donor_channels"] = []
    data = {n: raw.get_data(picks=[indices[n]])[0] for n in measured}
    if missing:
        if positions:
            targets = _head_targets(positions, missing, template)
        else:
            if any(n not in template for n in indices):
                raise ValueError("Missing electrode coordinates for the donor montage.")
            positions = {n: template[n] for n in indices}
            targets = template
        donors = list(indices)
        values = _reconstruct(donors, missing, positions, targets, raw.info["sfreq"],
                              raw.get_data(picks=list(indices.values())), report)
        if not np.isfinite(values).all():
            raise ValueError("The spline returned non-finite estimates.")
        data.update(zip(missing, values, strict=True))
        report.update(interpolated_channels=missing, missing_channels=[], donor_channels=donors,
                      interpolation_method="MNE regularized spherical splines")
        report["warnings"].append("Reconstructed electrodes share donor signals and may inflate PLV and alter band power.")
    if missing:
        standard19 = set(EXPECTED_CHANNELS) - {"FC3", "FCz", "FC4", "CP3", "CPz", "CP4", "Oz"}
        report["montage"] = ("Standard 19-electrode 10-20 layout" if set(indices) == standard19
                             else f"{len(indices)} usable scalp electrodes mapped to 26 targets")
    else:
        report["montage"] = ("26-electrode target montage" if len(names) == len(EXPECTED_CHANNELS)
                             else f"26 directly measured targets selected from {len(names)} channels")
        report["excluded_channels"].extend(names[i] for n, i in indices.items() if n not in EXPECTED_CHANNELS)
        report["spatial_coverage"] = {"direct_target_fraction": 1.0}
    result = mne.io.RawArray(np.stack([data[n] for n in EXPECTED_CHANNELS]),
                             mne.create_info(list(EXPECTED_CHANNELS), raw.info["sfreq"], "eeg"), verbose=False)
    if len(raw.annotations):
        annotations = raw.annotations.copy()
        annotations.onset -= raw.first_time
        result.set_annotations(mne.Annotations(annotations.onset, annotations.duration, annotations.description))
    result.info["description"] = json.dumps(report)
    return result
