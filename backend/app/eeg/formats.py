"""One recording per upload. Companion files travel together in a bounded ZIP."""
from __future__ import annotations

import csv
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

import mne
import numpy as np
from scipy.io import loadmat

_FORMATS = {".edf", ".bdf", ".gdf", ".fif", ".set", ".vhdr", ".csv", ".npy", ".mat"}
_MAX_BYTES = 50 * 1024 * 1024
_UNITS = {"v": 1., "mv": 1e-3, "uv": 1e-6, "nv": 1e-9,
          "volts": 1., "millivolts": 1e-3, "microvolts": 1e-6, "nanovolts": 1e-9}


def voltage_scale(unit):
    key = str(unit).strip().lower().replace("µ", "u").replace("μ", "u")
    if key not in _UNITS:
        raise ValueError("Declare calibrated voltage units (V, mV, uV or nV).")
    return _UNITS[key]


def array_recording(data, names, sfreq, units, types=None):
    if (not isinstance(names, list) or not 1 <= len(names) <= 512
            or any(not isinstance(n, str) or not n.strip() or len(n) > 64 for n in names)
            or len(set(n.strip().casefold() for n in names)) != len(names)):
        raise ValueError("Provide explicit, unique electrode names (up to 512 channels).")
    if not isinstance(sfreq, (float, int)) or not np.isfinite(sfreq) or not 1 <= sfreq <= 100_000:
        raise ValueError("Provide explicit sampling-rate metadata in Hz.")
    if data.ndim != 2 or data.shape[0] != len(names) or not data.shape[1] or data.dtype.kind not in "fiu":
        raise ValueError("Continuous data must be a real channels-by-time array matching its labels.")
    if types is not None and (not isinstance(types, list) or len(types) != len(names)):
        raise ValueError("Channel types must match the recording channel order.")
    return mne.io.RawArray(data.astype(float) * voltage_scale(units),
                           mne.create_info(names, sfreq, types or "eeg"), verbose=False)


def _json(data):
    value = json.loads(data.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Recording metadata must be a JSON object.")
    return value


def _tsv(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig")), delimiter="\t"))


def _array_file(path, metadata):
    names = metadata.get("channels")
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            header = next(csv.reader(f), [])
            if names is not None and names != header:
                raise ValueError("CSV header and metadata channel order disagree.")
            data = np.loadtxt(f, delimiter=",", ndmin=2).T
        names = header
    else:
        data = np.load(path, allow_pickle=False, mmap_mode="r")
    return array_recording(data, names, metadata.get("sfreq"), metadata.get("units"), metadata.get("types"))


def read_native(path):
    ext = path.suffix.lower()
    if ext == ".set":
        # Only classic self-contained SET or a sibling FDT. Inspect the actual data pointer first.
        mat = loadmat(path, simplify_cells=True)
        eeg = mat.get("EEG", mat)
        if isinstance(eeg, dict):
            eeg = eeg.get("EEG", eeg)
        if not isinstance(eeg, dict) or "data" not in eeg:
            raise ValueError("Export a continuous EEGLAB SET (MAT v5).")
        pointer = eeg["data"]
        if isinstance(pointer, str) and (not re.fullmatch(r"[\w .-]+\.fdt", pointer, re.I)
                                         or not (path.parent / pointer).is_file()):
            raise ValueError("Package the SET with its named sibling FDT in a ZIP.")
    if ext == ".vhdr":
        siblings = {}
        for suffix in (".eeg", ".vmrk"):
            matches = [f for f in path.parent.iterdir() if f.suffix.lower() == suffix]
            if len(matches) != 1:
                raise ValueError("Include one VHDR, EEG and VMRK triplet in the same ZIP.")
            siblings[suffix] = str(matches[0])
        for header, field, suffix in [(path, "DataFile", ".eeg"), (path, "MarkerFile", ".vmrk"),
                                      (Path(siblings[".vmrk"]), "DataFile", ".eeg")]:
            refs = re.findall(rf"^\s*{field}\s*=\s*([^\r\n]+)", header.read_bytes().decode("latin1"), re.I | re.M)
            if len(refs) != 1 or refs[0].strip().casefold() != Path(siblings[suffix]).name.casefold():
                raise ValueError("BrainVision headers must reference the uploaded sibling data and marker files.")
        return mne.io.read_raw_brainvision(path, overrides={"data_fname": siblings[".eeg"],
                                               "marker_fname": siblings[".vmrk"]}, preload=True, verbose=False)
    if ext == ".fif":
        with path.open("rb") as stream:
            return mne.io.read_raw_fif(stream, preload=True, on_split_missing="raise", verbose=False)
    kwargs = {"infer_types": True} if ext in {".edf", ".bdf"} else {}
    raw = mne.io.read_raw(path, preload=True, verbose=False, **kwargs)
    if ext in {".edf", ".bdf"}:
        original_units = getattr(raw, "_orig_units", {}) or {}
        units = {str(original_units.get(name, "")) for name, typ in zip(raw.ch_names, raw.get_channel_types(), strict=True)
                 if typ == "eeg" and not re.match(r"^(ecg|eog|emg|aux|status|trig|resp)", name, re.I)}
        for unit in units:
            voltage_scale(unit)
        if units:
            raw._attune_metadata = {"units": "Recording voltage units: " + ", ".join(sorted(units))}
    return raw


def _bids_metadata(raw, members, stem, metadata):
    prefix = stem.removesuffix("_eeg")
    events = members.get(prefix + "_events.tsv")
    if events:
        events = _tsv(events)
        raw.annotations.append([float(r["onset"]) for r in events], [float(r["duration"]) for r in events],
                               [r.get("trial_type", "") for r in events])
    channel_file = members.get(prefix + "_channels.tsv")
    if channel_file:
        rows = _tsv(channel_file)
        if [r["name"] for r in rows] != raw.ch_names:
            raise ValueError("BIDS channels.tsv does not match the signal channel order.")
        kinds = {"EEG": "eeg", "EOG": "eog", "ECG": "ecg", "EMG": "emg", "TRIG": "stim"}
        raw.set_channel_types({r["name"]: kinds.get(r["type"].upper(), "misc") for r in rows}, verbose=False)
        raw.info["bads"] = sorted(set(raw.info["bads"]) | {r["name"] for r in rows if r.get("status") == "bad"})
        references = {r.get("reference", "").casefold() for r in rows if r["type"].upper() == "EEG"} - {"", "n/a"}
        if len(references) > 1:
            raise ValueError("BIDS metadata declares mixed EEG references.")
        if references:
            metadata.setdefault("EEGReference", references.pop())
    if "SamplingFrequency" in metadata and not np.isclose(float(metadata["SamplingFrequency"]), raw.info["sfreq"]):
        raise ValueError("BIDS sampling frequency conflicts with the recording header.")
    electrodes = [v for n, v in members.items() if n.endswith("_electrodes.tsv")]
    systems = [v for n, v in members.items() if n.endswith("_coordsystem.json")]
    if electrodes or systems:
        if len(electrodes) != 1 or len(systems) != 1:
            raise ValueError("Include one matching electrodes.tsv and coordsystem.json pair.")
        system = _json(systems[0])
        scale = {"m": 1, "cm": .01, "mm": .001}.get(system.get("EEGCoordinateUnits"))
        if system.get("EEGCoordinateSystem") != "CapTrak" or not scale:
            raise ValueError("Export CapTrak head coordinates with explicit m, cm or mm units.")
        rows = _tsv(electrodes[0])
        positions = {r["name"]: np.asarray([r["x"], r["y"], r["z"]], float) * scale for r in rows}
        if len(positions) != len(rows):
            raise ValueError("Duplicate positions in electrodes.tsv.")
        raw.set_montage(mne.channels.make_dig_montage(ch_pos=positions, coord_frame="head"), on_missing="raise")


def load_package(payload, read_mat):
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = [f for f in archive.infolist() if not f.is_dir()]
            if len(entries) > 24 or sum(f.file_size for f in entries) > _MAX_BYTES:
                raise ValueError("Package one recording and its sidecars within 50 MiB uncompressed.")
            allowed = _FORMATS | {".json", ".tsv", ".vmrk", ".eeg", ".fdt"}
            members, directories = {}, {}
            for f in entries:
                p = PurePosixPath(f.filename)
                if (p.is_absolute() or ".." in p.parts or not re.fullmatch(r"[\w .-]+", p.name)
                        or p.suffix.lower() not in allowed or p.name.casefold() in {n.casefold() for n in members}):
                    raise ValueError("Use a ZIP containing only one recording and its uniquely named sidecars.")
                members[p.name] = archive.read(f)
                directories[p.name] = p.parent
        primary = [n for n in members if Path(n).suffix.lower() in _FORMATS]
        if len(primary) != 1:
            raise ValueError("Select one condition and include exactly one primary recording in each ZIP.")
        name = primary[0]
        p = Path(name)
        if any(parent != directories[name] for n, parent in directories.items() if n != "dataset_description.json"):
            raise ValueError("Include sidecars from the same recording directory.")
        stem = p.stem
        metadata = _json(members.get(stem + ".json", b"{}"))
        companions = {name, stem + ".json", "dataset_description.json"}
        base = stem.removesuffix("_eeg")
        companions.update({base + "_channels.tsv", base + "_events.tsv"})
        for n in members:
            if n.endswith(("_electrodes.tsv", "_coordsystem.json")):
                companions.add(n)
            if p.suffix.lower() == ".vhdr" and Path(n).suffix.lower() in {".eeg", ".vmrk"}:
                companions.add(n)
            if p.suffix.lower() == ".set" and Path(n).suffix.lower() == ".fdt":
                companions.add(n)
        if members.keys() - companions:
            raise ValueError("Include recording-specific sidecars only. Resolve inherited BIDS metadata before upload.")
        with tempfile.TemporaryDirectory(prefix="attune-eeg-") as folder:
            path = Path(folder) / name
            for n, content in members.items():
                if Path(n).suffix.lower() not in {".json", ".tsv"}:
                    (Path(folder) / n).write_bytes(content)
            if p.suffix.lower() in {".csv", ".npy"}:
                raw = _array_file(path, metadata)
            elif p.suffix.lower() == ".mat":
                raw = read_mat(members[name])
            else:
                raw = read_native(path)
        _bids_metadata(raw, members, stem, metadata)
        if stem.endswith("_eeg") and "condition" not in metadata:
            task = str(metadata.get("TaskName", "")).strip().lower()
            if task in {"restec", "resteo", "eyes open", "eyes closed", "eo", "ec"}:
                metadata["condition"] = task
        info = getattr(raw, "_attune_metadata", {})
        info.update(format=("BIDS " if stem.endswith("_eeg") and p.suffix.lower() in {".bdf", ".edf", ".vhdr", ".set"} else "") + p.suffix[1:].upper(),
                    reference=metadata.get("EEGReference", metadata.get("reference", info.get("reference"))),
                    condition=metadata.get("condition", info.get("condition")))
        if p.suffix.lower() in {".csv", ".npy"}:
            info["units"] = "Declared " + str(metadata["units"])
        raw._attune_metadata = info
        return raw
    except (ValueError, KeyError, IndexError, OSError, RuntimeError, TypeError, zipfile.BadZipFile) as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError("Invalid EEG package. Check the recording and matching sidecars.") from exc
