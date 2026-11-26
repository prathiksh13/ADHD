import io
import json
import zipfile

import mne
import numpy as np
import pytest
from scipy.io import savemat

from app.core.config import Settings
from app.eeg.harmonization import harmonize_to_26_channels, template_positions
from app.eeg.inference import analyze_recording
from app.eeg.ingestion import load_any_eeg_bytes
from app.eeg.preprocessing import preprocess_raw
from app.eeg.schema import EXPECTED_CHANNELS
from scripts.evaluate_montages import BASE19, evaluate
from tests.test_eeg_visualizations import recording


def archive(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, value in files.items():
            z.writestr(name, value)
    return output.getvalue()


def package(names, *, sfreq=128, reference="Cz", condition="EC", bids=False, csv=False):
    names = list(names)
    data = np.random.default_rng(4).normal(0, 8, (len(names), sfreq * 6))
    stem = "sub-test_task-rest_eeg" if bids else "signal"
    metadata = {"sfreq": sfreq, "units": "uV", "channels": names, "reference": reference, "condition": condition}
    if csv:
        stream = io.StringIO()
        np.savetxt(stream, data.T, delimiter=",", header=",".join(names), comments="")
        files = {stem + ".csv": stream.getvalue()}
    else:
        stream = io.BytesIO()
        np.save(stream, data)
        files = {stem + ".npy": stream.getvalue()}
    files[stem + ".json"] = json.dumps(metadata)
    if bids:
        files["sub-test_task-rest_channels.tsv"] = "name\ttype\tstatus\n" + "\n".join(
            f"{n}\tEEG\t{'bad' if n == 'FCz' else 'good'}" for n in names
        )
    return archive(files)


@pytest.mark.parametrize("count", [26, 32, 64, 128])
def test_dense_selection_reorders_and_preserves_measured_samples(count):
    names = list(reversed(EXPECTED_CHANNELS)) + [f"AUX{i}" for i in range(count - 26)]
    raw = recording(names)
    out = harmonize_to_26_channels(raw)
    assert out.ch_names == list(EXPECTED_CHANNELS)
    np.testing.assert_array_equal(out.get_data(), raw.get_data(picks=list(EXPECTED_CHANNELS)))
    assert json.loads(out.info["description"])["interpolated_channels"] == []


def test_higher_density_non_target_donors_used_for_missing_targets():
    names = BASE19 + [n for n in ("F1", "F2", "C1", "C2", "P1", "P2", "AF3", "AF4", "PO3", "PO4", "FC1", "FC2", "CP1")]
    raw = recording(names)
    raw.set_montage(mne.channels.make_dig_montage(ch_pos={n: template_positions()[n] for n in names}, coord_frame="head"))
    out = harmonize_to_26_channels(raw)
    report = json.loads(out.info["description"])
    assert len(report["donor_channels"]) == 32
    assert "Recording head" in report["position_source"]
    assert len(report["interpolated_channels"]) == 7
    np.testing.assert_array_equal(out.get_data(picks=BASE19), raw.get_data(picks=BASE19))


def test_21_good_channels_excludes_bad_auxiliary_and_unknown():
    raw = recording([*BASE19, "CPz", "Oz", "FCz", "EKG1", "unknown"])
    raw.info["bads"] = ["FCz"]
    raw.set_channel_types({"EKG1": "ecg"})
    report = json.loads(harmonize_to_26_channels(raw).info["description"])
    assert len(report["measured_channels"]) == 21
    assert report["bad_channels"] == ["FCz"] and "FCz" in report["interpolated_channels"]
    assert report["unknown_channels"] == ["unknown"] and "EKG1" in report["excluded_channels"]


def test_missing_or_partial_geometry_ambiguous_reference_and_numerical_failure(monkeypatch):
    with pytest.raises(ValueError, match="locations"):
        harmonize_to_26_channels(recording([f"E{i}" for i in range(32)]))
    raw = recording(BASE19)
    raw.set_montage(mne.channels.make_dig_montage(ch_pos={"Fz": template_positions()["Fz"]}, coord_frame="head"), on_missing="ignore")
    with pytest.raises(ValueError, match="Partial"):
        harmonize_to_26_channels(raw)
    with pytest.raises(ValueError, match="mixed reference"):
        harmonize_to_26_channels(recording([n + ("-A1" if i else "-A2") for i, n in enumerate(BASE19)]))
    def fail(*args, **kwargs):
        raise np.linalg.LinAlgError("singular")
    monkeypatch.setattr(mne.io.RawArray, "interpolate_to", fail)
    with pytest.raises(ValueError, match="spherical spline"):
        harmonize_to_26_channels(recording(BASE19))


@pytest.mark.parametrize("csv", [True, False])
def test_csv_and_numpy_sidecars_convert_calibrated_units(csv):
    raw = load_any_eeg_bytes(package(BASE19, csv=csv), "recording.zip")
    rec = preprocess_raw(harmonize_to_26_channels(raw))
    assert rec.sfreq == 250 and rec.windows[0].shape == (26, 1000)
    assert raw.info["sfreq"] == 128
    assert 1e-6 < raw.get_data().std() < 20e-6


def test_bids_package_and_condition_safeguards():
    settings = Settings(_env_file=None)
    data = package(EXPECTED_CHANNELS, bids=True)
    result = analyze_recording(data, "recording.zip", data, "eo.zip", None, settings)
    assert result["prediction"] == "Unscored" and result["probability"] is None
    ec, eo = result["analysis"]["recordings"]
    assert ec["format"] == "NPY" and ec["interpolated_channels"] == ["FCz"]
    assert "conflicts" in eo["reason"]
    assert len(result["visualizations"]) == 1
    duplicate = package(EXPECTED_CHANNELS, condition="EO", bids=True)
    result = analyze_recording(data, "ec.zip", duplicate, "eo.zip", None, settings)
    assert "same signal" in result["reason"] and not result["ec_eo_recording_used"]


def test_incompatible_reference_and_low_sfreq_are_reported():
    for options, reason in [({"reference": "bipolar"}, "reference"), ({"sfreq": 80}, "sampling rate")]:
        result = analyze_recording(package(EXPECTED_CHANNELS, **options), "ec.zip", None, None, None, Settings(_env_file=None))
        assert not result["visualizations"] and reason in result["reason"]
        assert result["analysis"]["recordings"][0]["original_channels"] == list(EXPECTED_CHANNELS)


def test_annotated_bad_spans_rejected():
    raw = recording(list(EXPECTED_CHANNELS), seconds=12)
    raw.set_annotations(mne.Annotations([0], [4], ["BAD_motion"]))
    rec = preprocess_raw(harmonize_to_26_channels(raw))
    assert rec.windows_rejected == 2 and rec.starts == (1000, 1500, 2000)


def test_companion_brainvision_and_eeglab_files():
    names = ["Fz", "Cz"]
    arr = np.array([[1, -1], [2, -2], [3, -3]], dtype="<i2")
    hdr = ("Brain Vision Data Exchange Header File Version 1.0\n[Common Infos]\nDataFile=recording.eeg\n"
           "MarkerFile=recording.vmrk\nDataFormat=BINARY\nDataOrientation=MULTIPLEXED\nNumberOfChannels=2\n"
           "SamplingInterval=4000\n[Binary Infos]\nBinaryFormat=INT_16\n[Channel Infos]\nCh1=Fz,,1,uV\nCh2=Cz,,1,uV\n")
    mrk = ("Brain Vision Data Exchange Marker File, Version 1.0\n[Common Infos]\n"
           "DataFile=recording.eeg\n[Marker Infos]\n")
    bv = archive({"sub-test_task-rest_eeg.vhdr": hdr, "recording.eeg": arr.tobytes(), "recording.vmrk": mrk,
                  "sub-test_task-rest_eeg.json": json.dumps({"EEGReference": "Cz", "TaskName": "restEC"})})
    loaded = load_any_eeg_bytes(bv, "files.zip")
    assert loaded._attune_metadata["format"] == "BIDS VHDR" and loaded._attune_metadata["condition"] == "restec"
    np.testing.assert_allclose(loaded.get_data(), arr.T * 1e-6)
    mat = io.BytesIO()
    locs = np.array([{"labels": n} for n in names], dtype=object)
    savemat(mat, {"EEG": {"nbchan": 2, "pnts": 3, "trials": 1, "srate": 250,
                           "xmin": 0, "xmax": .008, "data": "recording.fdt", "chanlocs": locs}})
    eeglab = archive({"recording.set": mat.getvalue(), "recording.fdt": arr.astype("<f4").tobytes()})
    np.testing.assert_allclose(load_any_eeg_bytes(eeglab, "files.zip").get_data(), arr.T * 1e-6)


def test_corrupt_or_ambiguous_packages_fail():
    for payload in (b"not a zip", archive({"one.npy": b"", "two.npy": b""}), archive({"recording.csv": "Fz,Cz\n1,2"})):
        with pytest.raises(ValueError):
            load_any_eeg_bytes(payload, "ec.zip")


def test_validator_refuses_subject_reuse_across_splits():
    manifest = {"montages": {}, "participants": [{"id": "one", "split": "development"}, {"id": "one", "split": "test"}]}
    with pytest.raises(ValueError, match="one preassigned split"):
        evaluate(manifest, None, synthetic_data=True)
