import base64
import io
import json

import mne
import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io import savemat

from app.core.config import Settings
from app.eeg.artifacts import load_eeg_model
from app.eeg.ingestion import harmonize_to_26_channels
from app.eeg.preprocessing import preprocess_raw
from app.eeg.schema import EXPECTED_CHANNELS
from app.eeg.visualizations import recording_visualizations
from app.main import create_app
from app.repositories.firestore import InMemoryRepository

BASE_19 = [name for name in EXPECTED_CHANNELS if name not in {"FC3", "FCz", "FC4", "CP3", "CPz", "CP4", "Oz"}]

def recording(names, seconds=16):
    rng = np.random.default_rng(81)
    t = np.arange(int(seconds * 250)) / 250
    data = np.asarray([(10e-6 + i * 1e-7) * np.sin(2 * np.pi * 6 * t + i * .12) + rng.normal(0, 1e-6, len(t)) for i in range(len(names))])
    return mne.io.RawArray(data, mne.create_info(names, 250, ch_types="eeg"), verbose=False)

def test_standard_19_channels_have_explicit_interpolation_and_real_power_plot():
    raw = harmonize_to_26_channels(recording(BASE_19))
    mapping = json.loads(raw.info["description"])
    assert len(mapping["measured_channels"]) == 19
    assert len(mapping["interpolated_channels"]) == 7
    preprocessed = preprocess_raw(raw)
    result = recording_visualizations(preprocessed, mapping, "Eyes Closed")
    assert base64.b64decode(result["topomap_png_base64"]).startswith(b"\x89PNG\r\n\x1a\n")
    assert len(result["signal_preview"]["channels"]) == 19
    assert result["signal_preview"]["channels"] == BASE_19
    peak = result["spectrum_hz"][int(np.argmax(result["spectrum_db_uv2_hz"]))]
    assert abs(peak - 6) < 1
    assert sum(result["relative_band_power_percent"]) == pytest.approx(100, abs=.01)

def test_larger_named_montage_selects_model_channels_and_excludes_extras():
    raw = harmonize_to_26_channels(recording(list(EXPECTED_CHANNELS) + [f"AUX{i}" for i in range(38)]))
    mapping = json.loads(raw.info["description"])
    assert mapping["input_channel_count"] == 64
    assert len(mapping["measured_channels"]) == 26
    assert mapping["excluded_channel_count"] == 38
    assert mapping["interpolated_channels"] == []

def test_sparse_montage_and_duplicate_aliases_are_not_forced_into_a_prediction():
    with pytest.raises(ValueError, match="Insufficient measured channel coverage"):
        harmonize_to_26_channels(recording(["Fp1", "F3", "P3", "O1"]))
    with pytest.raises(ValueError, match="Ambiguous duplicate"):
        harmonize_to_26_channels(recording([*EXPECTED_CHANNELS, "T3"]))

def test_actual_local_model_ec_eo_upload_returns_both_conditions_and_accepts_large_body():
    settings = Settings(_env_file=None, firebase_project_id=None)
    model = load_eeg_model(settings)
    assert model.available, model.reason
    raw = recording(list(EXPECTED_CHANNELS))
    payload, eo = io.BytesIO(), io.BytesIO()
    for dest, scale in ((payload, 1), (eo, .8)):
        savemat(dest, {"data": raw.get_data() * scale, "sfreq": 250, "units": "V", "labels": np.asarray(raw.ch_names, dtype=object)})
    assert len(payload.getvalue()) > 262144
    app = create_app(settings, repository=InMemoryRepository())
    with TestClient(app) as client:
        app.state.eeg_model = model
        response = client.post("/predict", files={"restEC_file": ("synthetic-ec.mat", payload.getvalue()), "restEO_file": ("synthetic-eo.mat", eo.getvalue())})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "Scored"
    assert body["prediction"] in {"ADHD", "Control"}
    assert 0.0 <= body["probability"] <= 1.0
    assert body["threshold"] == 0.5
    assert body["analysis"]["graph_encoder_used"] is True
    assert body["analysis"]["encoder_embedding_dim"] == 24
    assert body["ec_eo_recording_used"] is True
    assert [item["condition"] for item in body["visualizations"]] == ["Eyes Closed", "Eyes Open"]


def test_actual_local_model_single_ec_file_predicts_adhd_or_control():
    settings = Settings(_env_file=None, firebase_project_id=None)
    model = load_eeg_model(settings)
    assert model.available and model.encoder is not None
    raw = recording(list(EXPECTED_CHANNELS))
    payload = io.BytesIO()
    savemat(
        payload,
        {
            "data": raw.get_data(),
            "sfreq": 250,
            "units": "V",
            "labels": np.asarray(raw.ch_names, dtype=object),
        },
    )
    app = create_app(settings, repository=InMemoryRepository())
    with TestClient(app) as client:
        app.state.eeg_model = model
        response = client.post(
            "/predict",
            files={"restEC_file": ("single-ec.mat", payload.getvalue())},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "Scored"
    assert body["prediction"] in {"ADHD", "Control"}
    assert 0.0 <= body["probability"] <= 1.0
    assert body["threshold"] == 0.5
    assert body["ec_eo_recording_used"] is False
    assert body["inference_mode"] == "Eyes Closed only"
    assert body["analysis"]["graph_encoder_used"] is True
    assert body["analysis"]["encoder_embedding_dim"] == 24


def test_actual_local_model_single_eo_file_and_missing_files():
    settings = Settings(_env_file=None, firebase_project_id=None)
    model = load_eeg_model(settings)
    assert model.available and model.encoder is not None
    raw = recording(list(EXPECTED_CHANNELS))
    payload = io.BytesIO()
    savemat(
        payload,
        {
            "data": raw.get_data(),
            "sfreq": 250,
            "units": "V",
            "labels": np.asarray(raw.ch_names, dtype=object),
        },
    )
    app = create_app(settings, repository=InMemoryRepository())
    with TestClient(app) as client:
        app.state.eeg_model = model
        eo_response = client.post(
            "/predict",
            files={"restEO_file": ("single-eo.mat", payload.getvalue())},
        )
        missing_response = client.post("/predict")
    assert eo_response.status_code == 200
    eo_body = eo_response.json()
    assert eo_body["status"] == "Scored"
    assert eo_body["prediction"] in {"ADHD", "Control"}
    assert 0.0 <= eo_body["probability"] <= 1.0
    assert eo_body["threshold"] == 0.5
    assert eo_body["ec_eo_recording_used"] is False
    assert eo_body["inference_mode"] == "Eyes Open only"
    assert eo_body["analysis"]["graph_encoder_used"] is True
    assert eo_body["analysis"]["encoder_embedding_dim"] == 24
    assert missing_response.status_code == 422


def test_missing_recording_metadata_is_not_guessed_for_a_prediction():
    from app.eeg.inference import analyze_recording
    from tests.test_eeg import fake_eeg_model
    payload = io.BytesIO()
    savemat(payload, {"data": recording(list(EXPECTED_CHANNELS)).get_data()})
    result = analyze_recording(payload.getvalue(), "unlabelled.mat", None, None, fake_eeg_model(), Settings(_env_file=None))
    assert "explicit electrode names and sampling-rate" in result["reason"]


def test_explicit_nanovolt_units_are_honoured_instead_of_inventing_adc_calibration():
    from app.eeg.ingestion import load_any_eeg_bytes
    raw = recording(list(EXPECTED_CHANNELS))
    payload = io.BytesIO()
    savemat(payload, {"data": raw.get_data() * 1e9, "sfreq": 250, "labels": np.asarray(raw.ch_names, dtype=object), "units": "nV"})
    loaded = load_any_eeg_bytes(payload.getvalue(), "calibrated.mat")
    np.testing.assert_allclose(loaded.get_data(), raw.get_data(), rtol=1e-10)
