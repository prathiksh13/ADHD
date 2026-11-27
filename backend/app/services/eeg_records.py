"""Persistence for EEG analyses, AI explanations, and downloadable PDF reports.

Only server-derived values are stored. Raw recordings and sample arrays remain
transient. Numeric results stay in the analysis document, with rendered scalp
and waveform images in private plot documents for reopening and PDF generation.
"""

from __future__ import annotations

import base64
import io
import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from app.core.config import Settings
from app.core.errors import ApiError
from app.repositories.firestore import Document, Repository, path
from app.services.llama_explanation import generate_explanation
from app.services.report_charts import (
    decode_topomap_images,
    render_ec_eo_comparison_chart,
    render_plv_chart,
    render_psd_chart,
    render_waveform_chart,
)
from app.services.report_pdf import render_structured_pdf

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 4
MAX_STORED_RESULT_BYTES = 700_000


def _plot_assets(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Persist rendered plots separately from numeric results and raw samples."""
    from PIL import Image

    assets = []
    for item in result.get("visualizations") or []:
        if not isinstance(item, dict):
            continue
        images = []
        topomap = item.get("topomap_png_base64")
        if isinstance(topomap, str) and topomap:
            images.append(("topomap_png_base64", base64.b64decode(topomap)))
        waveform = render_waveform_chart([item])
        if waveform:
            images.append(("waveform_png_base64", waveform["bytes"]))
        for kind, image in images:
            if len(image) > 900_000:
                with Image.open(io.BytesIO(image)) as source:
                    source.thumbnail((1400, 800))
                    output = io.BytesIO()
                    source.save(output, format="PNG", optimize=True)
                    image = output.getvalue()
            if len(image) > 900_000:
                raise ValueError("A rendered EEG plot exceeds the Firestore document limit.")
            assets.append({"condition": item.get("condition"), "kind": kind, "png_bytes": image})
    return assets


def _restore_plots(repository: Repository, subject_id: UUID, analysis_id: str, record: dict[str, Any]) -> dict[str, Any]:
    assets = repository.list(path("subjects", subject_id, "eegAnalyses", analysis_id, "plots"))
    if not assets:
        return record
    images: dict[str, dict[str, str]] = {}
    for asset in assets:
        images.setdefault(asset["condition"], {})[asset["kind"]] = base64.b64encode(asset["png_bytes"]).decode("ascii")
    result = dict(record.get("result") or {})
    result["visualizations"] = [
        {**item, **images.get(item.get("condition"), {})}
        for item in result.get("visualizations") or []
        if isinstance(item, dict)
    ]
    return {**record, "result": result}


def _as_datetime(value: Any) -> datetime:
    return value if isinstance(value, datetime) else datetime.now(UTC)


def _fmt_time(value: Any) -> str:
    return _as_datetime(value).strftime("%Y-%m-%d %H:%M UTC")


def _json_size(value: Any) -> int:
    return len(json.dumps(value, default=str).encode("utf-8"))


def _drop_images(result: dict[str, Any]) -> dict[str, Any]:
    visualizations = result.get("visualizations")
    if not isinstance(visualizations, list):
        return result
    compact: list[Any] = []
    for item in visualizations:
        if not isinstance(item, dict):
            continue
        compact.append({key: value for key, value in item.items() if key != "topomap_png_base64"})
    return {**result, "visualizations": compact}


def compact_result(result: dict[str, Any]) -> dict[str, Any]:
    """Copy the analysis result and keep it within a safe Firestore document size."""
    compact = {key: value for key, value in result.items() if key != "signal_preview"}
    visualizations = compact.get("visualizations")
    if isinstance(visualizations, list):
        compact["visualizations"] = [
            {
                key: value
                for key, value in item.items()
                if key not in {"signal_preview", "topomap_png_base64"}
            }
            for item in visualizations
            if isinstance(item, dict)
        ]
    if _json_size(compact) > MAX_STORED_RESULT_BYTES:
        compact = _drop_images(compact)
    if _json_size(compact) > MAX_STORED_RESULT_BYTES:
        compact.pop("visualizations", None)
        compact.pop("biomarker_breakdown", None)
    compact["storage_note"] = (
        "Numeric frequency data and aggregate metrics are stored. Rendered plots "
        "are saved separately. Raw EEG recordings and sample arrays are not stored."
        if compact.get("visualizations") is not None
        else "Only aggregate metrics are persisted for this analysis."
    )
    return compact


def _conditions(record: dict[str, Any]) -> list[dict[str, Any]]:
    result = record.get("result") or {}
    visualizations = result.get("visualizations")
    if isinstance(visualizations, list) and visualizations:
        return [item for item in visualizations if isinstance(item, dict)]
    analysis = result.get("analysis")
    recordings = analysis.get("recordings") if isinstance(analysis, dict) else None
    return [item for item in recordings if isinstance(item, dict)] if isinstance(recordings, list) else []


def _recording_metadata_summary(
    result: dict[str, Any],
    *,
    ec_filename: str | None = None,
    eo_filename: str | None = None,
) -> dict[str, Any]:
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    recordings = analysis.get("recordings") if isinstance(analysis.get("recordings"), list) else []
    files = [name for name in (ec_filename, eo_filename) if name]
    conditions_meta: list[dict[str, Any]] = []
    for rec in recordings:
        if not isinstance(rec, dict):
            continue
        conditions_meta.append(
            {
                "condition": rec.get("condition"),
                "input_channel_count": rec.get("input_channel_count"),
                "measured_channel_count": len(rec.get("measured_channels") or []),
                "interpolated_channel_count": len(rec.get("interpolated_channels") or []),
                "final_sfreq_hz": rec.get("final_sfreq_hz") or rec.get("input_sfreq_hz"),
                "windows_accepted": rec.get("windows_accepted"),
                "windows_rejected": rec.get("windows_rejected"),
                "signal_quality": rec.get("signal_quality"),
            }
        )
    return {
        "filenames": files,
        "ec_filename": ec_filename,
        "eo_filename": eo_filename,
        "conditions": conditions_meta,
    }


def _primary_signal_quality(result: dict[str, Any]) -> str:
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    recordings = analysis.get("recordings") if isinstance(analysis.get("recordings"), list) else []
    qualities = [str(r.get("signal_quality")) for r in recordings if isinstance(r, dict) and r.get("signal_quality")]
    if not qualities:
        return "Not reported"
    return " · ".join(dict.fromkeys(qualities))


def build_record(
    result: dict[str, Any],
    explanation: dict[str, Any] | None,
    *,
    analysis_id: str,
    report_id: str | None,
    created_at: datetime,
    subject_id: str | None = None,
    participant_ref: str | None = None,
    client_request_id: str | None = None,
    ec_filename: str | None = None,
    eo_filename: str | None = None,
) -> dict[str, Any]:
    compact = compact_result(result)
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    rec_meta = _recording_metadata_summary(result, ec_filename=ec_filename, eo_filename=eo_filename)
    return {
        "schema_version": SCHEMA_VERSION,
        "analysis_id": analysis_id,
        "subject_id": subject_id,
        "participant_ref": participant_ref or (f"Participant-{subject_id[:8]}" if subject_id else None),
        "client_request_id": client_request_id,
        "result": compact,
        "status": result.get("status") or "Unscored",
        "prediction": result.get("prediction") or "Unscored",
        "probability": result.get("probability"),
        "threshold": result.get("threshold"),
        "confidence_level": result.get("confidence_level"),
        "inference_mode": result.get("inference_mode")
        or ("Combined EC/EO" if result.get("ec_eo_recording_used") else "Single condition"),
        "validation_status": result.get("validation_status") or analysis.get("validation_status"),
        "model_version": analysis.get("artifact_version"),
        "reason": result.get("reason"),
        "recording_metadata": rec_meta,
        "signal_quality": _primary_signal_quality(result),
        "biomarkers": result.get("biomarker_breakdown") or {},
        "explanation": explanation,
        "explanation_source": explanation.get("provider") if isinstance(explanation, dict) else None,
        "explanation_status": "completed" if isinstance(explanation, dict) else "pending",
        "report_id": report_id,
        "report_storage_ref": None,
        "report_status": "pending" if report_id is None else "ready",
        "report_error": None,
        "session_status": "processing" if explanation is None or report_id is None else "completed",
        "created_at": created_at,
        "updated_at": created_at,
    }


def _bars(item: dict[str, Any]) -> dict[str, Any] | None:
    bands, powers = item.get("bands"), item.get("relative_band_power_percent")
    if not isinstance(bands, list) or not isinstance(powers, list) or len(bands) != len(powers):
        return None
    values = [float(value) for value in powers if isinstance(value, int | float)]
    if len(values) != len(bands):
        return None
    return {
        "title": f"{item.get('condition', 'Recording')}: Mean Relative Band Power (%)",
        "labels": [str(band).capitalize() for band in bands],
        "values": values,
        "unit": "%",
    }


def build_report_document(
    record: dict[str, Any],
    *,
    live_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = live_result if isinstance(live_result, dict) else (record.get("result") or {})
    explanation = record.get("explanation") or {}
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    recordings = analysis.get("recordings") if isinstance(analysis.get("recordings"), list) else []
    visualizations = result.get("visualizations") if isinstance(result.get("visualizations"), list) else []
    conditions = _conditions({"result": result})
    status = record.get("status") or result.get("status") or "Unscored"
    prediction = record.get("prediction") or result.get("prediction") or "Unscored"
    prob = record.get("probability", result.get("probability"))
    threshold = record.get("threshold", result.get("threshold"))
    confidence = record.get("confidence_level", result.get("confidence_level"))
    inference_mode = record.get("inference_mode") or result.get("inference_mode") or "EEG analysis"
    model_version = record.get("model_version") or analysis.get("artifact_version") or "not available"
    rec_meta = record.get("recording_metadata") if isinstance(record.get("recording_metadata"), dict) else {}
    filenames = rec_meta.get("filenames") or []

    subtitle = [
        f"Report ID: {record.get('report_id') or 'pending'}  |  Session ID: {record.get('analysis_id')}",
        f"Generated: {_fmt_time(record.get('created_at'))}  |  Participant: {record.get('participant_ref') or 'Authorized participant'}",
        f"Model: RG-AGTL + XGBoost ({model_version})  |  Harmonization: {analysis.get('harmonization_version') or 'attune-montage-v1'}",
    ]
    if filenames:
        subtitle.append(f"Uploaded Files: {', '.join(str(f) for f in filenames)}")

    if status != "Unscored" and isinstance(prob, int | float):
        thresh_val = float(threshold) if isinstance(threshold, int | float) else 0.5
        borderline_note = " (Borderline score near threshold)" if confidence == "Borderline" else f" ({confidence or 'Moderate'} margin)"
        summary_lines = [
            f"Model Estimate: {prediction}  |  Inference Mode: {inference_mode}",
            f"Classifier Output Score (ADHD class): {float(prob) * 100:.1f}% (Control: {(1.0 - float(prob)) * 100:.1f}%)",
            f"Decision Threshold: {thresh_val * 100:.0f}%{borderline_note}  |  Windows Analyzed: {result.get('windows_analyzed', 0)}",
        ]
    else:
        summary_lines = [
            f"Status: {status} (Classification Withheld)  |  Inference Mode: {inference_mode}",
            f"Windows Analyzed: {result.get('windows_analyzed', 0)}",
            f"Note: {record.get('reason') or result.get('reason') or 'Signal analysis only.'}",
        ]

    recording_bullets: list[str] = []
    band_paragraphs: list[str] = []
    charts: list[dict[str, Any]] = []
    for item in conditions:
        mapping = item.get("mapping") if isinstance(item.get("mapping"), dict) else {}
        condition = str(item.get("condition") or "Recording")
        measured = mapping.get("measured_channels") or item.get("measured_channels") or []
        reconstructed = mapping.get("interpolated_channels") or item.get("interpolated_channels") or []
        matching_rec = next((r for r in recordings if isinstance(r, dict) and r.get("condition") == condition), {})
        sfreq = matching_rec.get("final_sfreq_hz") or matching_rec.get("input_sfreq_hz") or "250"
        acc = matching_rec.get("windows_accepted", item.get("windows_accepted"))
        rej = matching_rec.get("windows_rejected", item.get("windows_rejected", 0))
        duration_est = f"~{int(acc) * 2 + 2}s" if isinstance(acc, int) and acc > 0 else "not reported"
        recording_bullets.append(
            f"{condition}: {mapping.get('input_channel_count', matching_rec.get('input_channel_count', '?'))} input -> 26 processed channels; "
            f"{len(measured)} measured, {len(reconstructed)} interpolated"
            + (f" ({', '.join(reconstructed[:8])})" if reconstructed else "")
            + f"; {sfreq} Hz; est. duration {duration_est}; quality: {matching_rec.get('signal_quality', 'reported')}; "
            f"windows: {acc if acc is not None else '?'} accepted / {rej} rejected."
        )
        bands = item.get("bands")
        powers = item.get("relative_band_power_percent")
        if isinstance(bands, list) and isinstance(powers, list) and len(bands) == len(powers):
            detail = ", ".join(
                f"{str(band).capitalize()} {float(power):.2f}%"
                for band, power in zip(bands, powers, strict=False)
                if isinstance(power, int | float)
            )
            if detail:
                band_paragraphs.append(f"{condition}: {detail}.")
        chart = _bars(item)
        if chart:
            charts.append(chart)

    chart_images: list[dict[str, Any]] = []
    for item in visualizations:
        waveform_img = render_waveform_chart([item])
        if waveform_img:
            chart_images.append(waveform_img)
        elif item.get("waveform_png_base64"):
            chart_images.append({
                "bytes": base64.b64decode(item["waveform_png_base64"]),
                "caption": str(item.get("condition", "Recording")) + ": EEG signal waveform.",
                "max_height": 180.0,
            })
    chart_images.extend(decode_topomap_images(visualizations))
    psd_img = render_psd_chart(visualizations)
    if psd_img:
        chart_images.append(psd_img)
    ec_eo_img = render_ec_eo_comparison_chart(visualizations)
    if ec_eo_img:
        chart_images.append(ec_eo_img)
    plv_img = render_plv_chart(recordings)
    if plv_img:
        chart_images.append(plv_img)

    biomarkers = result.get("biomarker_breakdown")
    biomarker_bullets: list[str] = []
    if isinstance(biomarkers, dict):
        for key, value in list(biomarkers.items())[:24]:
            if isinstance(value, int | float):
                biomarker_bullets.append(f"{key}: {float(value):.4f}")

    provider = str(explanation.get("provider") or "deterministic")
    exp_model = str(explanation.get("model") or "attune-deterministic-v1")
    shap_info = analysis.get("shap_contributions")

    sections: list[dict[str, Any]] = [
        {
            "heading": "1. AI-Generated Explanation",
            "paragraphs": [
                f"Explanation source: {provider.upper()} ({exp_model}).",
                f"Simple explanation: {explanation.get('simple') or 'No explanation was generated.'}",
                f"Technical interpretation: {explanation.get('technical') or 'No technical interpretation was generated.'}",
            ],
            "bullets": [f"Key finding: {k}" for k in (explanation.get("key_findings") or [])],
        },
        {
            "heading": "2. Recording & Channel Harmonization Information",
            "bullets": recording_bullets or ["No recording metadata was available."],
            "paragraphs": [
                "All recordings were harmonized by channel name to the 26-electrode 10-20 Attune target montage. "
                "Interpolated sensors are mathematically reconstructed and not direct physical measurements."
            ],
        },
        {
            "heading": "3. EEG Spectral, Connectivity & Topographic Analysis",
            "paragraphs": band_paragraphs or ["No frequency-band profile was available."],
            "bars": charts,
            "images": chart_images,
        },
        {
            "heading": "4. Neurophysiological Biomarker Analysis",
            "bullets": biomarker_bullets or ["No extracted biomarker values were available."],
        },
        {
            "heading": "5. Model Explainability",
            "paragraphs": [
                (
                    f"SHAP feature contributions: {json.dumps(shap_info)}"
                    if shap_info
                    else "SHAP feature attributions and electrode occlusion sensitivity maps were not computed by this pipeline artifact and are not fabricated."
                ),
                "Connectivity patterns reported in Section 3 reflect directly measured Phase Locking Value (PLV) pairs.",
            ],
        },
        {
            "heading": "6. Conclusion & Limitations",
            "bullets": list(explanation.get("limitations") or ["Research prototype only; not a medical diagnosis."]),
            "paragraphs": [
                "Research-Use & Non-Diagnostic Disclaimer: "
                + str(explanation.get("disclaimer") or "This report summarizes research EEG features and model output. It is not a medical diagnosis."),
            ],
        },
    ]

    report_title = (
        "Attune EEG Signal Analysis Report"
        if status == "Unscored"
        else "Attune EEG Research Analysis Report"
    )
    return {
        "title": report_title,
        "subtitle": subtitle,
        "summary_card": {"title": "Prediction Summary", "lines": summary_lines},
        "sections": sections,
    }


def render_record_pdf(record: dict[str, Any], *, live_result: dict[str, Any] | None = None) -> bytes:
    return render_structured_pdf(build_report_document(record, live_result=live_result))


def _storage_bucket(settings: Settings):
    bucket_name = (settings.firebase_storage_bucket or "").strip()
    if not bucket_name:
        return None
    try:
        from firebase_admin import storage as fb_storage
        from app.auth.firebase import _get_firebase_app
        app = _get_firebase_app(settings.firebase_project_id, settings.google_application_credentials)
        return fb_storage.bucket(bucket_name, app=app)
    except Exception as exc:
        logger.warning("firebase_storage_unavailable error_type=%s", type(exc).__name__)
        return None


def _store_report_payload(
    repository: Repository,
    subject_id: UUID,
    analysis_id: str,
    report_id: str,
    filename: str,
    pdf: bytes,
    now: datetime,
    settings: Settings,
) -> str:
    bucket = _storage_bucket(settings)
    if bucket is not None:
        object_path = f"subjects/{subject_id}/eeg-reports/{report_id}/{filename}"
        blob = bucket.blob(object_path)
        blob.upload_from_string(pdf, content_type="application/pdf")
        repository.set(
            path("subjects", subject_id, "eegReports", report_id),
            {
                "analysis_id": analysis_id,
                "subject_id": str(subject_id),
                "filename": filename,
                "media_type": "application/pdf",
                "storage_provider": "firebase_storage",
                "storage_path": object_path,
                "size": len(pdf),
                "created_at": now,
            },
        )
        return f"gs://{bucket.name}/{object_path}"

    if len(pdf) > settings.eeg_report_max_bytes:
        raise ApiError(500, "eeg_report_too_large", "The generated report exceeded the Firestore size limit.")
    repository.set(
        path("subjects", subject_id, "eegReports", report_id),
        {
            "analysis_id": analysis_id,
            "subject_id": str(subject_id),
            "filename": filename,
            "media_type": "application/pdf",
            "storage_provider": "firestore",
            "pdf_bytes": pdf,
            "size": len(pdf),
            "created_at": now,
        },
    )
    return f"subjects/{subject_id}/eegReports/{report_id}"


def create_initial_record(
    repository: Repository,
    subject_id: UUID,
    result: dict[str, Any],
    *,
    client_request_id: str | None = None,
    ec_filename: str | None = None,
    eo_filename: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Persist the EEG session immediately after model inference (idempotent on client_request_id)."""
    if client_request_id:
        existing = repository.list(
            path("subjects", subject_id, "eegAnalyses"),
            filters=(("client_request_id", "==", client_request_id),),
            limit=1,
        )
        if existing:
            rec = dict(existing[0])
            rec["analysis_id"] = existing[0].id
            return rec, True

    analysis_id = str(uuid4())
    now = datetime.now(UTC)
    record = build_record(
        result,
        None,
        analysis_id=analysis_id,
        report_id=None,
        created_at=now,
        subject_id=str(subject_id),
        client_request_id=client_request_id,
        ec_filename=ec_filename,
        eo_filename=eo_filename,
    )
    try:
        assets = _plot_assets(result)
        record["plot_status"] = "ready"
    except Exception as exc:
        logger.warning("eeg_plot_generation_failed error_type=%s", type(exc).__name__)
        assets = []
        record["plot_status"] = "failed"
        record["plot_error"] = "Some rendered plots could not be saved. Prediction measurements remain available."
    def persist(tx):
        tx.set(path("subjects", subject_id, "eegAnalyses", analysis_id), record)
        for index, asset in enumerate(assets):
            tx.set(path("subjects", subject_id, "eegAnalyses", analysis_id, "plots", str(index)), asset)
    repository.run_transaction(persist)
    return record, False


def update_record_explanation(
    repository: Repository,
    subject_id: UUID,
    analysis_id: str,
    explanation: dict[str, Any],
) -> None:
    repository.update(
        path("subjects", subject_id, "eegAnalyses", analysis_id),
        {
            "explanation": explanation,
            "explanation_source": explanation.get("provider"),
            "explanation_status": "completed",
            "updated_at": datetime.now(UTC),
        },
    )


def generate_and_store_report(
    repository: Repository,
    subject_id: UUID,
    analysis_id: str,
    settings: Settings,
    *,
    live_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    doc = repository.get(path("subjects", subject_id, "eegAnalyses", analysis_id))
    if doc is None:
        raise ApiError(404, "eeg_analysis_not_found", "The EEG analysis was not found.")
    record = dict(doc)
    record["analysis_id"] = doc.id
    if live_result is None:
        record = _restore_plots(repository, subject_id, analysis_id, record)
    report_id = str(record.get("report_id") or uuid5(NAMESPACE_URL, "attune-eeg-report:" + str(subject_id) + ":" + analysis_id))
    now = datetime.now(UTC)
    filename = f"attune-eeg-{analysis_id[:8]}.pdf"
    try:
        record["report_id"] = report_id
        pdf = render_record_pdf(record, live_result=live_result)
        storage_ref = _store_report_payload(
            repository, subject_id, analysis_id, report_id, filename, pdf, now, settings
        )
        repository.update(
            path("subjects", subject_id, "eegAnalyses", analysis_id),
            {
                "report_id": report_id,
                "report_storage_ref": storage_ref,
                "report_status": "ready",
                "report_size": len(pdf),
                "report_error": None,
                "session_status": "completed",
                "updated_at": now,
            },
        )
        return {
            "report_id": report_id,
            "report_storage_ref": storage_ref,
            "report_status": "ready",
            "report_size": len(pdf),
            "filename": filename,
        }
    except Exception as exc:
        logger.warning("eeg_report_generation_failed analysis_id=%s error_type=%s", analysis_id, type(exc).__name__)
        repository.update(
            path("subjects", subject_id, "eegAnalyses", analysis_id),
            {
                "report_status": "failed",
                "report_error": str(exc)[:300] or "Report generation failed.",
                "session_status": "completed_without_report",
                "updated_at": now,
            },
        )
        return {
            "report_id": None,
            "report_storage_ref": None,
            "report_status": "failed",
            "report_size": None,
            "report_error": str(exc)[:300] or "Report generation failed.",
        }


def save_analysis(
    repository: Repository,
    subject_id: UUID,
    result: dict[str, Any],
    settings: Settings,
    *,
    explanation: dict[str, Any] | None = None,
    client_request_id: str | None = None,
    ec_filename: str | None = None,
    eo_filename: str | None = None,
) -> dict[str, Any]:
    record, deduplicated = create_initial_record(
        repository,
        subject_id,
        result,
        client_request_id=client_request_id,
        ec_filename=ec_filename,
        eo_filename=eo_filename,
    )
    analysis_id = record["analysis_id"]
    if deduplicated:
        return {
            "analysis_id": analysis_id,
            "report_id": record.get("report_id"),
            "report_status": record.get("report_status", "ready"),
            "report_storage_ref": record.get("report_storage_ref"),
            "session_status": record.get("session_status", "completed"),
            "created_at": _as_datetime(record.get("created_at")).isoformat(),
            "report_size": record.get("report_size"),
            "explanation": record.get("explanation"),
            "deduplicated": True,
        }

    if explanation is None:
        explanation = generate_explanation(result, settings, allow_external=False)
    update_record_explanation(repository, subject_id, analysis_id, explanation)
    report_meta = generate_and_store_report(
        repository, subject_id, analysis_id, settings, live_result=result
    )
    return {
        "analysis_id": analysis_id,
        "report_id": report_meta.get("report_id"),
        "report_status": report_meta.get("report_status"),
        "report_storage_ref": report_meta.get("report_storage_ref"),
        "report_error": report_meta.get("report_error"),
        "session_status": "completed" if report_meta.get("report_status") == "ready" else "completed_without_report",
        "created_at": _as_datetime(record.get("created_at")).isoformat(),
        "report_size": report_meta.get("report_size"),
        "explanation": explanation,
    }


def _stored_record(document: Document | None, settings: Settings) -> dict[str, Any]:
    if document is None:
        raise ApiError(404, "eeg_analysis_not_found", "The EEG analysis was not found.")
    record = dict(document)
    record["analysis_id"] = document.id
    if not isinstance(record.get("explanation"), dict):
        result = record.get("result") if isinstance(record.get("result"), dict) else {}
        record["explanation"] = generate_explanation(result, settings, allow_external=False)
    return record


def get_record(
    repository: Repository, subject_id: UUID, analysis_id: str, settings: Settings
) -> dict[str, Any]:
    document = repository.get(path("subjects", subject_id, "eegAnalyses", analysis_id))
    record = _stored_record(document, settings)
    record = _restore_plots(repository, subject_id, analysis_id, record)
    record["createdAt"] = record.get("created_at")
    return record


def list_records(repository: Repository, subject_id: UUID, limit: int | None = None) -> dict[str, Any]:
    documents = repository.list(
        path("subjects", subject_id, "eegAnalyses"), order_by=("created_at", "desc"), limit=limit
    )
    items: list[dict[str, Any]] = []
    for document in documents:
        result = document.get("result") if isinstance(document.get("result"), dict) else {}
        analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
        rec_meta = document.get("recording_metadata") if isinstance(document.get("recording_metadata"), dict) else {}
        conditions = [
            str(item.get("condition"))
            for item in _conditions(dict(document))
            if item.get("condition")
        ]
        explanation = document.get("explanation")
        report_id = document.get("report_id")
        report_status = document.get("report_status") or ("ready" if report_id else "pending")
        items.append(
            {
                "id": document.id,
                "createdAt": document.get("created_at"),
                "updatedAt": document.get("updated_at") or document.get("created_at"),
                "recordingNames": rec_meta.get("filenames") or [],
                "status": document.get("status") or result.get("status") or "Unscored",
                "prediction": document.get("prediction") or result.get("prediction") or "Unscored",
                "probability": document.get("probability", result.get("probability")),
                "threshold": document.get("threshold", result.get("threshold")),
                "confidenceLevel": document.get("confidence_level", result.get("confidence_level")),
                "inferenceMode": document.get("inference_mode")
                or result.get("inference_mode")
                or ("Combined EC/EO" if result.get("ec_eo_recording_used") else "Single condition"),
                "validationStatus": document.get("validation_status")
                or result.get("validation_status")
                or analysis.get("validation_status"),
                "modelVersion": document.get("model_version") or analysis.get("artifact_version"),
                "signalQuality": document.get("signal_quality") or _primary_signal_quality(result),
                "reason": document.get("reason") or result.get("reason"),
                "conditionCount": len(conditions),
                "conditions": conditions,
                "windowsAnalyzed": result.get("windows_analyzed"),
                "ecEoRecordingUsed": bool(result.get("ec_eo_recording_used")),
                "modelCompatibility": analysis.get("model_compatibility"),
                "harmonizationVersion": analysis.get("harmonization_version"),
                "reportId": report_id,
                "reportStatus": report_status,
                "reportStorageRef": document.get("report_storage_ref"),
                "sessionStatus": document.get("session_status") or "completed",
                "hasReport": bool(report_id) and report_status == "ready",
                "hasExplanation": isinstance(explanation, dict),
                "provider": explanation.get("provider") if isinstance(explanation, dict) else None,
                "explanationSource": document.get("explanation_source")
                or (explanation.get("provider") if isinstance(explanation, dict) else None),
            }
        )
    return {"items": items}


def delete_record(
    repository: Repository,
    subject_id: UUID,
    analysis_id: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    document = repository.get(path("subjects", subject_id, "eegAnalyses", analysis_id))
    if document is None:
        raise ApiError(404, "eeg_analysis_not_found", "The EEG analysis was not found.")
    report_id = document.get("report_id")
    repository.delete_collection(path("subjects", subject_id, "eegAnalyses", analysis_id, "plots"))
    repository.delete(path("subjects", subject_id, "eegAnalyses", analysis_id))
    report_deleted = False
    if report_id:
        report = repository.get(path("subjects", subject_id, "eegReports", str(report_id)))
        if report is not None:
            if (
                settings is not None
                and report.get("storage_provider") == "firebase_storage"
                and report.get("storage_path")
            ):
                bucket = _storage_bucket(settings)
                if bucket is not None:
                    try:
                        bucket.blob(str(report["storage_path"])).delete()
                    except Exception:
                        logger.warning("firebase_storage_delete_failed report_id=%s", report_id)
            repository.delete(path("subjects", subject_id, "eegReports", str(report_id)))
            report_deleted = True
    return {"analysis_id": analysis_id, "report_id": report_id, "report_deleted": report_deleted}


def get_report(
    repository: Repository,
    subject_id: UUID,
    analysis_id: str,
    settings: Settings,
    *,
    force_regenerate: bool = False,
) -> tuple[str, bytes]:
    record = _stored_record(
        repository.get(path("subjects", subject_id, "eegAnalyses", analysis_id)), settings
    )
    report_id = record.get("report_id")
    if report_id and not force_regenerate:
        report = repository.get(path("subjects", subject_id, "eegReports", str(report_id)))
        if report is not None:
            if report.get("storage_provider") == "firebase_storage" and report.get("storage_path"):
                bucket = _storage_bucket(settings)
                if bucket is not None:
                    blob = bucket.blob(str(report["storage_path"]))
                    if blob.exists():
                        return (
                            str(report.get("filename") or f"attune-eeg-{analysis_id[:8]}.pdf"),
                            blob.download_as_bytes(),
                        )
            elif isinstance(report.get("pdf_bytes"), bytes | bytearray):
                return (
                    str(report.get("filename") or f"attune-eeg-{analysis_id[:8]}.pdf"),
                    bytes(report["pdf_bytes"]),
                )

    meta = generate_and_store_report(repository, subject_id, analysis_id, settings)
    if meta.get("report_status") != "ready":
        raise ApiError(500, "eeg_report_generation_failed", str(meta.get("report_error") or "Report generation failed."))
    new_report_id = str(meta["report_id"])
    stored = repository.get(path("subjects", subject_id, "eegReports", new_report_id))
    if stored is not None and isinstance(stored.get("pdf_bytes"), bytes | bytearray):
        return str(stored.get("filename") or f"attune-eeg-{analysis_id[:8]}.pdf"), bytes(stored["pdf_bytes"])
    pdf = render_record_pdf(record)
    return str(meta.get("filename") or f"attune-eeg-{analysis_id[:8]}.pdf"), pdf
