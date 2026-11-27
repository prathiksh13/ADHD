"""Consent-gated, identifier-minimized participant context for Attune AI.

Only derived summaries leave this module. Raw EEG, video, free text, names and
contact details are never included. Progress comparisons are deterministic
backend calculations rather than model guesses.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.errors import ApiError
from app.repositories.firestore import Repository, path
from app.services.authorization import get_subject_for_user, has_active_consent
from app.services.eeg_records import list_records


def _as_text(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value or "")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _eeg_items(repository: Repository, subject_id: UUID, limit: int) -> list[dict[str, Any]]:
    rows = list_records(repository, subject_id, limit=limit).get("items", [])
    items: list[dict[str, Any]] = []
    for row in rows:
        items.append(
            {
                "id": row.get("id"),
                "createdAt": _as_text(row.get("createdAt")),
                "status": row.get("status"),
                "prediction": row.get("prediction"),
                "probability": row.get("probability"),
                "threshold": row.get("threshold"),
                "confidenceLevel": row.get("confidenceLevel"),
                "inferenceMode": row.get("inferenceMode"),
                "validationStatus": row.get("validationStatus"),
                "signalQuality": row.get("signalQuality"),
                "conditions": row.get("conditions") or [],
                "windowsAnalyzed": row.get("windowsAnalyzed"),
                "reason": row.get("reason"),
                "keyFindings": (row.get("explanation") or {}).get("key_findings")
                if isinstance(row.get("explanation"), dict)
                else [],
            }
        )
    return items


def _activity_items(repository: Repository, subject_id: UUID, limit: int) -> list[dict[str, Any]]:
    rows = repository.list(
        path("subjects", subject_id, "activitySummaries"),
        order_by=("created_at", "desc"),
        limit=limit,
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        items.append(
            {
                "id": row.id,
                "activityCode": row.get("activity_code") or "unknown",
                "mode": row.get("mode") or "",
                "createdAt": _as_text(row.get("created_at")),
                "metrics": {
                    str(key): value
                    for key, value in metrics.items()
                    if isinstance(value, str | int | float | bool) or value is None
                },
            }
        )
    return items


def compare_progress(activities: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in activities:
        grouped.setdefault(str(item.get("activityCode") or "unknown"), []).append(item)
    result: dict[str, Any] = {}
    for code, rows in grouped.items():
        if len(rows) < 2:
            result[code] = {"status": "insufficient_history", "samples": len(rows)}
            continue
        rows = sorted(rows, key=lambda item: str(item.get("createdAt") or ""))
        latest, previous = rows[-1], rows[-2]
        latest_metrics = latest.get("metrics") if isinstance(latest.get("metrics"), dict) else {}
        previous_metrics = previous.get("metrics") if isinstance(previous.get("metrics"), dict) else {}
        changes: list[dict[str, Any]] = []
        for key, value in latest_metrics.items():
            current = _number(value)
            prior = _number(previous_metrics.get(key))
            if current is None or prior is None:
                continue
            change = round(current - prior, 4)
            percent = round((change / abs(prior)) * 100, 2) if prior else None
            changes.append(
                {
                    "metric": key,
                    "latest": current,
                    "previous": prior,
                    "change": change,
                    "percent_change": percent,
                    "direction": "higher" if change > 0 else "lower" if change < 0 else "unchanged",
                }
            )
        changes.sort(key=lambda item: item["metric"])
        result[code] = {
            "status": "available",
            "samples": len(rows),
            "latest_at": latest.get("createdAt"),
            "previous_at": previous.get("createdAt"),
            "changes": changes[:24],
        }
    return result


def build_personal(
    repository: Repository,
    user: Any,
    subject_id: UUID,
    *,
    eeg_limit: int = 5,
    activity_limit: int = 20,
) -> dict[str, Any]:
    get_subject_for_user(repository, user, subject_id)
    if not has_active_consent(repository, subject_id, "ai_explanation"):
        raise ApiError(
            403,
            "consent_required",
            "An active 'ai_explanation' consent is required before using Attune AI with your records.",
        )
    eeg = _eeg_items(repository, subject_id, eeg_limit)
    activities = _activity_items(repository, subject_id, activity_limit)
    progress = compare_progress(activities)
    return {
        "subject_id": str(subject_id),
        "generated_at": datetime.now(UTC).isoformat(),
        "has_records": bool(eeg or activities),
        "eeg": eeg,
        "activities": activities,
        "progress": progress,
    }
