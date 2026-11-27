from app.repositories.firestore import path
from tests.test_eeg import fake_bdf, fake_eeg_model, synthetic_raw
from tests.test_sessions_and_analytics import _create_subject
from uuid import uuid4
from app.services.eeg_records import create_initial_record


def test_plot_failure_preserves_prediction(repository, monkeypatch):
    def fail_plots(_):
        raise ValueError("Synthetic rendering failure")
    monkeypatch.setattr("app.services.eeg_records._plot_assets", fail_plots)
    sid = uuid4()
    record, _ = create_initial_record(repository, sid, {
        "status": "Scored", "prediction": "ADHD", "probability": 0.7,
        "threshold": 0.5, "analysis": {"recordings": []},
    })
    saved = repository.get(path("subjects", sid, "eegAnalyses", record["analysis_id"]))
    assert saved["probability"] == 0.7
    assert saved["plot_status"] == "failed"


def test_saved_eeg_is_owner_scoped_and_excludes_signal_samples(test_app, participant_headers, monkeypatch):
    app, client = test_app
    monkeypatch.setattr("app.eeg.ingestion.mne.io.read_raw", lambda *args, **kwargs: synthetic_raw())
    app.state.eeg_model = fake_eeg_model()
    client.get("/api/v1/users/me", headers=participant_headers)
    subject = _create_subject(client, participant_headers)
    sid = subject["id"]
    url = f"/api/v1/subjects/{sid}/eeg-analyses"
    response = client.post(
        url,
        headers=participant_headers,
        files={"restEC_file": ("synthetic.bdf", fake_bdf() + b"\0" * 300_000)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["visualizations"][0]["signal_preview"]["sample_rate_hz"] == 250
    stored = app.state.repository.get(path("subjects", sid, "eegAnalyses", body["analysis_id"]))
    assert "signal_preview" not in stored.result
    assert len(stored.result["visualizations"]) == len(body["visualizations"])
    assert all(
        "signal_preview" not in item and "topomap_png_base64" not in item
        for item in stored.result["visualizations"]
    )
    assert "samples" not in str(stored.result)
    assert "topomap_png_base64" not in str(stored.result)
    assert stored.result["visualizations"][0]["bands"] == body["visualizations"][0]["bands"]
    assert (
        stored.result["visualizations"][0]["relative_band_power_percent"]
        == body["visualizations"][0]["relative_band_power_percent"]
    )
    assert stored.result["visualizations"][0]["spectrum_hz"] == body["visualizations"][0]["spectrum_hz"]
    assert stored.result["analysis"]["recordings"][0]["required_channels"] == body["analysis"]["recordings"][0]["measured_channels"]
    listed = client.get(url, headers=participant_headers).json()["items"]
    assert listed[0]["id"] == body["analysis_id"]
    detail = client.get(f"{url}/{body['analysis_id']}", headers=participant_headers)
    assert detail.status_code == 200
    assert detail.json()["analysis_id"] == body["analysis_id"]
    assert detail.json()["explanation"]["provider"] == "deterministic"
    saved_plots = detail.json()["result"]["visualizations"]
    assert saved_plots[0]["topomap_png_base64"].startswith("iVBOR")
    assert saved_plots[0]["waveform_png_base64"].startswith("iVBOR")
    assert all("signal_preview" not in plot for plot in saved_plots)
    pdf_resp = client.get(f"{url}/{body['analysis_id']}/report.pdf", headers=participant_headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-")
    regen_resp = client.post(f"{url}/{body['analysis_id']}/report", headers=participant_headers)
    assert regen_resp.status_code == 200
    assert regen_resp.json()["report_size"] > 100
    for token in ("other-participant-token", "caregiver-token"):
        other = {"Authorization": f"Bearer {token}"}
        assert client.get(url, headers=other).status_code == 404
        assert (
            client.post(url, headers=other, files={"restEC_file": ("s.bdf", fake_bdf())}).status_code == 404
        )
    exported = client.get(f"/api/v1/subjects/{sid}/export", headers=participant_headers).json()
    assert len(exported["eegAnalyses"]) == 1
    assert len(exported["eegReports"]) == 1
    assert "pdf_bytes" not in exported["eegReports"][0]
    eeg_export = client.get(f"/api/v1/subjects/{sid}/export?scope=eeg", headers=participant_headers).json()
    assert len(eeg_export["eegAnalyses"]) == 1
    assert len(eeg_export["eegReports"]) == 1
    assert "sessions" not in eeg_export

    # Deleting an individual EEG analysis also removes its stored PDF report document.
    report_id = body["report_id"]
    deleted = client.delete(f"{url}/{body['analysis_id']}", headers=participant_headers)
    assert deleted.status_code == 200
    assert deleted.json()["report_deleted"] is True
    assert client.get(f"{url}/{body['analysis_id']}", headers=participant_headers).status_code == 404
    assert app.state.repository.get(path("subjects", sid, "eegReports", report_id)) is None
    assert app.state.repository.list(path("subjects", sid, "eegAnalyses", body["analysis_id"], "plots")) == []
    assert client.get(url, headers=participant_headers).json()["items"] == []

    # Re-create an analysis so erasure can be verified too.
    recreated = client.post(
        url,
        headers=participant_headers,
        files={"restEC_file": ("synthetic.bdf", fake_bdf())},
    )
    assert recreated.status_code == 200
    consent = client.get(f"/api/v1/subjects/{sid}/consents", headers=participant_headers).json()["items"][0]
    client.post(f"/api/v1/subjects/{sid}/consents/{consent['id']}/withdraw", headers=participant_headers)
    assert (
        client.post(
            url, headers=participant_headers, files={"restEC_file": ("s.bdf", fake_bdf())}
        ).status_code
        == 403
    )
    erased = client.post(
        f"/api/v1/subjects/{sid}/data-erasure",
        headers=participant_headers,
        json={"confirmation": "ERASE MY DATA"},
    )
    assert erased.status_code == 200
    assert client.get(url, headers=participant_headers).json()["items"] == []


def test_mat_inspect_and_manual_metadata_override(test_app):
    import io
    import json

    import numpy as np
    from scipy.io import savemat

    from app.eeg.schema import EXPECTED_CHANNELS

    _, client = test_app
    rng = np.random.default_rng(7)
    t = np.arange(12 * 250) / 250
    channels = [
        name
        for name in EXPECTED_CHANNELS
        if name not in {"FC3", "FCz", "FC4", "CP3", "CPz", "CP4", "Oz"}
    ]
    data = np.asarray(
        [10.0 * np.sin(2 * np.pi * 10 * t + i * 0.1) + rng.normal(0, 1.0, len(t)) for i in range(19)]
    )
    mat_buf = io.BytesIO()
    savemat(mat_buf, {"v44p": data.T})  # samples x channels, no embedded metadata

    inspect_resp = client.post(
        "/inspect-mat",
        files={"file": ("v44p.mat", mat_buf.getvalue())},
    )
    assert inspect_resp.status_code == 200
    inspected = inspect_resp.json()
    assert inspected["variables"][0]["name"] == "v44p"
    assert inspected["variables"][0]["shape"] == [3000, 19]
    assert set(inspected["missing"]) >= {"labels", "sfreq", "units"}

    # Without metadata override, predict returns Unscored with missing metadata reason
    unscored = client.post(
        "/predict",
        files={"restEC_file": ("v44p.mat", mat_buf.getvalue())},
    )
    assert unscored.status_code == 200
    assert unscored.json()["status"] == "Unscored"

    # With confirmed manual metadata override, MAT is harmonized & analyzed
    override = {
        "data_variable": "v44p",
        "orientation": "samples_by_channels",
        "channels": channels,
        "sfreq": 250,
        "units": "uV",
        "condition": "Eyes Closed",
    }
    analyzed = client.post(
        "/predict",
        files={"restEC_file": ("v44p.mat", mat_buf.getvalue())},
        data={"ec_metadata": json.dumps(override)},
    )
    assert analyzed.status_code == 200
    body = analyzed.json()
    assert body["windows_analyzed"] > 0
    assert body["visualizations"][0]["condition"] == "Eyes Closed"
    assert body["explanation"]["provider"] == "deterministic"



def test_llama_api_explanation_deterministic_fallback_and_deduplication(
    test_app, participant_headers, monkeypatch
):
    import json

    app, client = test_app
    monkeypatch.setattr("app.eeg.ingestion.mne.io.read_raw", lambda *args, **kwargs: synthetic_raw())
    app.state.eeg_model = fake_eeg_model()
    app.state.settings.llama_enabled = True
    app.state.settings.llama_api_url = "https://api.groq.com/openai/v1/chat/completions"
    app.state.settings.llama_api_key = "test-secret-key"

    client.get("/api/v1/users/me", headers=participant_headers)
    subject = _create_subject(client, participant_headers)
    sid = subject["id"]

    # Grant ai_explanation consent in addition to research consent.
    consent_resp = client.post(
        f"/api/v1/subjects/{sid}/consents",
        headers=participant_headers,
        json={"scope": "ai_explanation", "version": "v1", "idempotency_key": "test-ai-consent-1"},
    )
    assert consent_resp.status_code == 201

    captured_prompts: list[str] = []

    def fake_chat_completion(settings, messages, *, max_tokens=900):
        captured_prompts.append(messages[-1]["content"])
        return (
            json.dumps(
                {
                    "simple": "Your resting EEG was analyzed across quality-checked windows and produced a research pattern estimate.",
                    "what_eeg_showed": "Alpha and theta relative band power and PLV connectivity were measured across 26 channels.",
                    "understanding_prediction": "The classifier score is compared against the 50% threshold; this is a research estimate.",
                    "technical": "Alpha, theta, and beta relative band power plus PLV connectivity were evaluated across 26 harmonized electrodes.",
                    "key_findings": [
                        "Measured band power profile was extracted cleanly.",
                        "Classifier output is a research estimate, not a diagnosis.",
                        "Quality-checked windows were pooled for inference.",
                    ],
                    "limitations": [
                        "Not a medical diagnosis.",
                        "Short resting recording only.",
                        "Interpolated channels are reconstructed estimates.",
                    ],
                }
            ),
            "ok",
        )

    monkeypatch.setattr("app.services.llama_explanation._chat_completion_with_reason", fake_chat_completion)

    url = f"/api/v1/subjects/{sid}/eeg-analyses"
    first = client.post(
        url,
        headers=participant_headers,
        files={"restEC_file": ("ec_sample.bdf", fake_bdf())},
        data={"client_request_id": "req-dedup-1"},
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["explanation"]["provider"] == "llama"
    assert first_body["report_status"] == "ready"
    assert first_body["session_status"] == "completed"
    assert captured_prompts and "ec_sample.bdf" not in captured_prompts[0]
    assert sid not in captured_prompts[0]

    # Duplicate request with same client_request_id returns the same session without creating a new one.
    dup = client.post(
        url,
        headers=participant_headers,
        files={"restEC_file": ("ec_sample.bdf", fake_bdf())},
        data={"client_request_id": "req-dedup-1"},
    )
    assert dup.status_code == 200
    assert dup.json()["analysis_id"] == first_body["analysis_id"]
    assert dup.json()["deduplicated"] is True
    assert len(client.get(url, headers=participant_headers).json()["items"]) == 1

    # When Llama fails, deterministic fallback is used with explicit provider_detail and never outputs "not available%" for present bands.
    monkeypatch.setattr(
        "app.services.llama_explanation._chat_completion_with_reason",
        lambda *a, **kw: (None, "timeout"),
    )
    fallback_resp = client.post(
        url,
        headers=participant_headers,
        files={"restEC_file": ("ec_sample_2.bdf", fake_bdf())},
        data={"client_request_id": "req-fallback-2"},
    )
    assert fallback_resp.status_code == 200
    fb_exp = fallback_resp.json()["explanation"]
    assert fb_exp["provider"] == "deterministic"
    assert fb_exp["provider_detail"] == "timeout"
    assert "not available%" not in fb_exp["technical"]


def test_pdf_failure_preserves_session_and_supports_retry(test_app, participant_headers, monkeypatch):
    app, client = test_app
    monkeypatch.setattr("app.eeg.ingestion.mne.io.read_raw", lambda *args, **kwargs: synthetic_raw())
    app.state.eeg_model = fake_eeg_model()
    client.get("/api/v1/users/me", headers=participant_headers)
    subject = _create_subject(client, participant_headers)
    sid = subject["id"]
    url = f"/api/v1/subjects/{sid}/eeg-analyses"

    def fail_pdf(*args, **kwargs):
        raise RuntimeError("simulated pdf failure")

    monkeypatch.setattr("app.services.eeg_records.render_record_pdf", fail_pdf)
    resp = client.post(
        url,
        headers=participant_headers,
        files={"restEC_file": ("retry.bdf", fake_bdf())},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["report_status"] == "failed"
    assert body["session_status"] == "completed_without_report"
    aid = body["analysis_id"]

    # Session is still saved in Session History.
    listed = client.get(url, headers=participant_headers).json()["items"]
    assert len(listed) == 1
    assert listed[0]["id"] == aid
    assert listed[0]["reportStatus"] == "failed"

    # Restore PDF rendering and retry without re-uploading EEG files.
    monkeypatch.undo()
    monkeypatch.setattr("app.eeg.ingestion.mne.io.read_raw", lambda *args, **kwargs: synthetic_raw())
    retry = client.post(f"{url}/{aid}/report", headers=participant_headers)
    assert retry.status_code == 200
    assert retry.json()["report_status"] == "ready"
    assert retry.json()["report_size"] > 100

    pdf = client.get(f"{url}/{aid}/report.pdf", headers=participant_headers)
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-")
    assert b"Page 1 of" in pdf.content
