from __future__ import annotations

import json
import hashlib
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import CurrentUser, VerifiedIdentity
from app.core.config import Settings
from app.core.errors import ApiError
from app.eeg.artifacts import ArtifactError, EegModel
from app.eeg.inference import analyze_recording
from app.eeg.ingestion import inspect_mat_bytes
from app.eeg.preprocessing import EegFileError, EegValidationError
from app.eeg.schema import EXPECTED_CHANNELS, FEATURE_NAMES, FEATURE_SCHEMA_VERSION
from app.repositories.dependencies import get_repository
from app.repositories.firestore import Repository
from app.services.authorization import (
    audit_access,
    get_subject_for_user,
    has_active_consent,
    require_active_consent,
    require_participant_owner,
)
from app.services.eeg_records import (
    create_initial_record,
    delete_record,
    generate_and_store_report,
    get_record,
    get_report,
    list_records,
    update_record_explanation,
)
from app.services.llama_explanation import generate_explanation

logger = logging.getLogger(__name__)
router = APIRouter(tags=["eeg"])
saved_router = APIRouter(prefix="/subjects", tags=["eeg"])
batch_router = APIRouter(prefix="/eeg", tags=["eeg"])

_READ_CHUNK_BYTES = 1024 * 1024


def _model(request: Request) -> EegModel | None:
    return getattr(request.app.state, "eeg_model", None)


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    model = _model(request)
    model_status = (
        model.status()
        if model is not None
        else {
            "available": False,
            "reason": "model_not_loaded",
            "artifact_version": "unavailable",
            "classifier": "xgboost",
            "classifier_file": None,
            "threshold": settings.eeg_threshold,
            "threshold_source": "configured_default",
            "expected_channels": list(EXPECTED_CHANNELS),
            "feature_count": len(FEATURE_NAMES),
            "feature_schema": FEATURE_SCHEMA_VERSION,
            "scaler_loaded": False,
            "positive_class": "ADHD",
            "negative_class": "Control",
            "graph_encoder_status": "not_loaded",
            "metadata": {},
        }
    )
    return {
        "status": "ok" if model_status["available"] else "degraded",
        "model_loaded": model_status["available"],
        "signal_analysis_available": True,
        "classification_available": bool(model_status["available"]),
        "classification_status": "ready" if model_status["available"] else "unavailable",
        "encoder_loaded": bool(model_status.get("encoder_loaded", False)),
        "artifact_version": model_status["artifact_version"],
        "expected_channels": model_status["expected_channels"],
        "threshold": model_status["threshold"],
        "threshold_source": model_status["threshold_source"],
        "feature_count": model_status["feature_count"],
        "feature_schema": model_status["feature_schema"],
        "scaler_loaded": model_status["scaler_loaded"],
        "classifier": model_status["classifier"],
        "classifier_file": model_status["classifier_file"],
        "positive_class": model_status["positive_class"],
        "negative_class": model_status["negative_class"],
        "graph_encoder_status": model_status["graph_encoder_status"],
        "reason": model_status["reason"],
        "preprocessing": {
            "target_sample_rate_hz": settings.eeg_target_sfreq,
            "bandpass_hz": [1.0, 45.0],
            "notch_hz": 50.0,
            "window_seconds": settings.eeg_window_seconds,
            "window_overlap": settings.eeg_window_overlap,
            "amplitude_rejection_uv": settings.eeg_reject_amplitude_uv,
        },
    }


async def _read_upload(upload: UploadFile, *, field: str, limit: int) -> bytes:
    if not upload.filename:
        raise ApiError(422, "missing_file_name", f"{field} must include a filename.")
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = await upload.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ApiError(
                    413,
                    "eeg_file_too_large",
                    f"{field} exceeds the {limit}-byte upload limit.",
                )
            chunks.append(chunk)
    finally:
        await upload.close()
    if not chunks:
        raise ApiError(400, "empty_file", f"{field} is empty.")
    return b"".join(chunks)


def _parse_metadata_json(raw: str | None, field: str) -> dict[str, Any] | None:
    if not raw or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise ApiError(422, "invalid_metadata", f"{field} must be valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ApiError(422, "invalid_metadata", f"{field} must be a JSON object.")
    return parsed


@router.post("/inspect-mat")
async def inspect_mat(
    request: Request,
    file: UploadFile = File(..., description="MAT file to inspect for variables and metadata"),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    payload = await _read_upload(file, field="file", limit=settings.eeg_max_upload_bytes)
    try:
        return await run_in_threadpool(inspect_mat_bytes, payload)
    except ValueError as exc:
        raise ApiError(422, "invalid_mat_file", str(exc) or "Could not inspect MAT file.") from exc


@router.post("/predict")
async def predict(
    request: Request,
    restEC_file: UploadFile | None = File(None, description="Optional Eyes Closed EEG recording"),
    restEO_file: UploadFile | None = File(None, description="Optional Eyes Open EEG recording"),
    ec_metadata: str | None = Form(None),
    eo_metadata: str | None = Form(None),
) -> dict[str, Any]:
    return await _predict(request, restEC_file, restEO_file, ec_metadata, eo_metadata)


async def _predict(request, restEC_file, restEO_file, ec_metadata, eo_metadata, *, explain=True):
    if restEC_file is None and restEO_file is None:
        raise ApiError(
            422,
            "missing_eeg_file",
            "Upload at least one EEG recording (Eyes Closed or Eyes Open).",
        )
    model = _model(request)
    settings: Settings = request.app.state.settings
    parsed_ec_meta = _parse_metadata_json(ec_metadata, "ec_metadata")
    parsed_eo_meta = _parse_metadata_json(eo_metadata, "eo_metadata")
    ec_bytes: bytes | None = None
    if restEC_file is not None:
        ec_bytes = await _read_upload(
            restEC_file,
            field="restEC_file",
            limit=settings.eeg_max_upload_bytes,
        )
    eo_bytes: bytes | None = None
    if restEO_file is not None:
        eo_bytes = await _read_upload(
            restEO_file,
            field="restEO_file",
            limit=settings.eeg_max_upload_bytes,
        )

    try:
        result = await run_in_threadpool(
            analyze_recording,
            ec_bytes,
            restEC_file.filename if restEC_file is not None else None,
            eo_bytes,
            restEO_file.filename if restEO_file is not None else None,
            model,
            settings,
            ec_metadata=parsed_ec_meta,
            eo_metadata=parsed_eo_meta,
        )
        if explain:
            result["explanation"] = generate_explanation(result, settings, allow_external=False)
        return result
    except (EegFileError, EegValidationError, ValueError) as exc:
        reason = str(exc) or "The file could not be interpreted as an EEG recording."
        logger.info("eeg_unscored error_type=%s", type(exc).__name__)
        return {
            "status": "Unscored",
            "prediction": "Unscored",
            "probability": None,
            "reason": reason,
        }
    except ArtifactError as exc:
        raise ApiError(503, "eeg_model_unavailable", str(exc)) from exc
    except Exception as exc:
        logger.error("eeg_inference_failed error_type=%s", type(exc).__name__)
        raise ApiError(
            500,
            "eeg_inference_failed",
            "The EEG recording could not be analyzed.",
        ) from exc


@batch_router.get("/batch-status")
def batch_status(request: Request, identity: VerifiedIdentity):
    result = health(request)
    from pathlib import Path
    settings = request.app.state.settings
    digest = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode())
    for filename in ("best_graph_encoder.pt", "best_xgboost.json", "eeg_model_bundle.json"):
        artifact = settings.eeg_model_dir / filename
        if artifact.is_file():
            digest.update(artifact.read_bytes())
    for module in ("inference.py", "ingestion.py", "preprocessing.py", "harmonization.py", "features.py", "encoder.py", "artifacts.py", "formats.py", "schema.py"):
        digest.update((Path(__file__).resolve().parents[2] / "eeg" / module).read_bytes())
    return {**result, "pipeline_signature": digest.hexdigest()}


@batch_router.post("/batch-predict")
async def batch_predict(
    request: Request,
    identity: VerifiedIdentity,
    restEC_file: UploadFile = File(...),
    restEO_file: UploadFile = File(...),
):
    result = await _predict(request, restEC_file, restEO_file, None, None, explain=False)
    return {key: result.get(key) for key in (
        "status", "prediction", "probability", "threshold", "reason", "windows_analyzed",
        "ec_eo_recording_used", "inference_mode", "validation_status",
    )} | {"artifact_version": result.get("analysis", {}).get("artifact_version")}


@saved_router.post("/{subject_id}/eeg-analyses")
async def save_prediction(
    subject_id: UUID,
    request: Request,
    current_user: CurrentUser,
    restEC_file: UploadFile | None = File(None),
    restEO_file: UploadFile | None = File(None),
    ec_metadata: str | None = Form(None),
    eo_metadata: str | None = Form(None),
    client_request_id: str | None = Form(None),
    repository: Repository = Depends(get_repository),
) -> dict[str, Any]:
    subject = get_subject_for_user(repository, current_user, subject_id, write=True)
    require_participant_owner(current_user, subject)
    require_active_consent(repository, subject_id, "research")
    idempotency_key = client_request_id or request.headers.get("idempotency-key")
    result = await predict(request, restEC_file, restEO_file, ec_metadata, eo_metadata)
    settings: Settings = request.app.state.settings

    # 1. Save EEG session immediately after successful analysis (with duplicate prevention).
    initial_record, deduplicated = await run_in_threadpool(
        create_initial_record,
        repository,
        subject_id,
        result,
        client_request_id=idempotency_key,
        ec_filename=restEC_file.filename if restEC_file is not None else None,
        eo_filename=restEO_file.filename if restEO_file is not None else None,
    )
    analysis_id = initial_record["analysis_id"]
    if deduplicated:
        return {
            **result,
            "analysis_id": analysis_id,
            "report_id": initial_record.get("report_id"),
            "report_status": initial_record.get("report_status", "ready"),
            "report_storage_ref": initial_record.get("report_storage_ref"),
            "session_status": initial_record.get("session_status", "completed"),
            "explanation": initial_record.get("explanation") or result.get("explanation"),
            "deduplicated": True,
        }

    # 2. Generate Llama explanation (consent-gated, deterministic fallback on failure) and update session.
    use_llama = has_active_consent(repository, subject_id, "ai_explanation")
    explanation = await run_in_threadpool(
        generate_explanation, result, settings, allow_external=use_llama
    )
    update_record_explanation(repository, subject_id, analysis_id, explanation)

    # 3. Generate PDF report, store privately, and update report reference on the same session.
    report_meta = await run_in_threadpool(
        generate_and_store_report,
        repository,
        subject_id,
        analysis_id,
        settings,
        live_result=result,
    )
    session_status = (
        "completed"
        if report_meta.get("report_status") == "ready"
        else "completed_without_report"
    )
    audit_access(
        repository,
        current_user,
        "eeg_analysis_saved",
        "eeg_analysis",
        subject_id=subject_id,
        resource_id=analysis_id,
        details={
            "report_id": report_meta.get("report_id"),
            "report_status": report_meta.get("report_status"),
            "provider": explanation.get("provider"),
        },
    )
    return {
        **result,
        "analysis_id": analysis_id,
        "report_id": report_meta.get("report_id"),
        "report_status": report_meta.get("report_status"),
        "report_storage_ref": report_meta.get("report_storage_ref"),
        "report_size": report_meta.get("report_size"),
        "report_error": report_meta.get("report_error"),
        "session_status": session_status,
        "created_at": initial_record["created_at"].isoformat()
        if hasattr(initial_record.get("created_at"), "isoformat")
        else initial_record.get("created_at"),
        "explanation": explanation,
    }


@saved_router.get("/{subject_id}/eeg-analyses")
def list_predictions(
    subject_id: UUID, current_user: CurrentUser, repository: Repository = Depends(get_repository)
) -> dict:
    subject = get_subject_for_user(repository, current_user, subject_id, write=True)
    require_participant_owner(current_user, subject)
    items = list_records(repository, subject_id)
    audit_access(repository, current_user, "eeg_analyses_read", "eeg_analysis", subject_id=subject_id)
    return items


@saved_router.get("/{subject_id}/eeg-analyses/{analysis_id}")
def read_prediction(
    subject_id: UUID,
    analysis_id: str,
    request: Request,
    current_user: CurrentUser,
    repository: Repository = Depends(get_repository),
) -> dict:
    subject = get_subject_for_user(repository, current_user, subject_id, write=True)
    require_participant_owner(current_user, subject)
    settings: Settings = request.app.state.settings
    record = get_record(repository, subject_id, analysis_id, settings)
    audit_access(
        repository,
        current_user,
        "eeg_analysis_read",
        "eeg_analysis",
        subject_id=subject_id,
        resource_id=analysis_id,
    )
    return record


@saved_router.delete("/{subject_id}/eeg-analyses/{analysis_id}")
def remove_prediction(
    subject_id: UUID,
    analysis_id: str,
    request: Request,
    current_user: CurrentUser,
    repository: Repository = Depends(get_repository),
) -> dict:
    subject = get_subject_for_user(repository, current_user, subject_id, write=True)
    require_participant_owner(current_user, subject)
    settings: Settings = request.app.state.settings
    deleted = delete_record(repository, subject_id, analysis_id, settings=settings)
    audit_access(
        repository,
        current_user,
        "eeg_analysis_deleted",
        "eeg_analysis",
        subject_id=subject_id,
        resource_id=analysis_id,
        details=deleted,
    )
    return deleted


@saved_router.post("/{subject_id}/eeg-analyses/{analysis_id}/report")
def regenerate_prediction_report(
    subject_id: UUID,
    analysis_id: str,
    request: Request,
    current_user: CurrentUser,
    repository: Repository = Depends(get_repository),
) -> dict[str, Any]:
    subject = get_subject_for_user(repository, current_user, subject_id, write=True)
    require_participant_owner(current_user, subject)
    settings: Settings = request.app.state.settings
    filename, pdf = get_report(repository, subject_id, analysis_id, settings, force_regenerate=True)
    record = get_record(repository, subject_id, analysis_id, settings)
    audit_access(
        repository,
        current_user,
        "eeg_report_regenerated",
        "eeg_report",
        subject_id=subject_id,
        resource_id=analysis_id,
    )
    return {
        "analysis_id": analysis_id,
        "report_id": record.get("report_id"),
        "report_status": record.get("report_status", "ready"),
        "filename": filename,
        "report_size": len(pdf),
    }


@saved_router.get("/{subject_id}/eeg-analyses/{analysis_id}/report.pdf")
def download_prediction_report(
    subject_id: UUID,
    analysis_id: str,
    request: Request,
    current_user: CurrentUser,
    repository: Repository = Depends(get_repository),
) -> Response:
    subject = get_subject_for_user(repository, current_user, subject_id, write=True)
    require_participant_owner(current_user, subject)
    settings: Settings = request.app.state.settings
    filename, pdf = get_report(repository, subject_id, analysis_id, settings)
    audit_access(
        repository,
        current_user,
        "eeg_report_downloaded",
        "eeg_report",
        subject_id=subject_id,
        resource_id=analysis_id,
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
