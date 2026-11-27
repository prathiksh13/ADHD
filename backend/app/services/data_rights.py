"""Participant data rights: export, erasure and a readable access log.

All three are owner-only (enforced by the routes). Design decisions, recorded here
because they are policy-relevant:

* **Export** returns the subject's stored records as they are held (including trial
  events), so the participant can see exactly what the system keeps.
* **Erasure** deletes research *data* (sessions, trial events, check-ins, summaries,
  Digital Twin and its history, reports, retry records) and withdraws active
  consent first so nothing new is collected meanwhile. It deliberately keeps the
  subject record, the consent history (a record that consent was given/withdrawn)
  and the audit log (minimal metadata, no content). It is not account deletion.
* Erasure is idempotent and safe to repeat after a partial failure.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from app.core.errors import ApiError
from app.repositories.firestore import Document, Repository, path
from app.services.authorization import audit_access
from app.services.consent import withdraw_consent_record

logger = logging.getLogger(__name__)

ExportScope = Literal["all", "activities", "eeg", "reports"]

# Subcollections of subjects/{id} that hold research data and are removed by erasure.
ERASED_SUBJECT_COLLECTIONS = (
    "sessions",  # includes nested activities, trial events and feeling check-ins
    "activitySummaries",
    "eegAnalyses",
    "eegReports",
    "digitalTwin",
    "digitalTwinHistory",
    "reports",
    "reportIdempotency",
)

EXPORT_NOTES = [
    "Contains the records this system stores for this subject, including trial-by-trial CPT events.",
    "Raw EEG recordings and webcam video are not retained. Consented EEG summary records are included in this export.",
    "The access log lists actions recorded about this subject; it does not include other people's identifiers.",
    "Values are descriptive research measurements, not a diagnosis or clinical assessment.",
]

# Keys that are internal bookkeeping rather than the participant's data.
_INTERNAL_KEYS = {"request_fingerprint"}


def _record(document: Document) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key not in _INTERNAL_KEYS}


def _scalar_details(details: Any) -> dict[str, Any]:
    """Keep only simple values from audit details so nothing structured/sensitive leaks."""
    if not isinstance(details, dict):
        return {}
    return {
        key: value
        for key, value in details.items()
        if isinstance(value, str | int | float | bool) or value is None
    }


def list_subject_audit_events(repository: Repository, subject_id: str, user_id: str, limit: int = 200):
    events = repository.list(
        "auditEvents",
        filters=(("subject_id", "==", str(subject_id)),),
        order_by=("created_at", "desc"),
        limit=limit,
    )
    return [
        {
            "id": event.id,
            "action": event.get("action", ""),
            "resource_type": event.get("resource_type", ""),
            "created_at": event.get("created_at"),
            "actor_is_you": event.get("actor_user_id") == str(user_id),
            "details": _scalar_details(event.get("details")),
        }
        for event in events
    ]


def export_subject_data(
    repository: Repository, subject: Document, user, scope: ExportScope = "all"
) -> dict[str, Any]:
    sid = str(subject.id)
    include_activities = scope in {"all", "activities"}
    include_eeg = scope in {"all", "eeg"}
    include_reports = scope in {"all", "reports", "eeg"}

    sessions = []
    if include_activities:
        for session in repository.list(
            path("subjects", sid, "sessions"), order_by=("created_at", "asc")
        ):
            activities = []
            for activity in repository.list(
                path("subjects", sid, "sessions", session.id, "activities"),
                order_by=("position", "asc"),
            ):
                events = repository.list(
                    path("subjects", sid, "sessions", session.id, "activities", activity.id, "events"),
                    order_by=("trial_index", "asc"),
                )
                activities.append({**_record(activity), "events": [_record(event) for event in events]})
            check_ins = repository.list(path("subjects", sid, "sessions", session.id, "feelingCheckIns"))
            sessions.append(
                {
                    **_record(session),
                    "activities": activities,
                    "feelingCheckIns": [_record(item) for item in check_ins],
                }
            )

    activity_summaries = (
        [
            _record(item)
            for item in repository.list(
                path("subjects", sid, "activitySummaries"), order_by=("created_at", "asc")
            )
        ]
        if include_activities
        else []
    )
    eeg_analyses = (
        [
            _record(item)
            for item in repository.list(
                path("subjects", sid, "eegAnalyses"), order_by=("created_at", "asc")
            )
        ]
        if include_eeg
        else []
    )
    eeg_reports = (
        [
            {
                key: value
                for key, value in _record(item).items()
                if key != "pdf_bytes"  # exported metadata, not a binary blob
            }
            for item in repository.list(
                path("subjects", sid, "eegReports"), order_by=("created_at", "asc")
            )
        ]
        if include_reports
        else []
    )
    reports = (
        [
            _record(item)
            for item in repository.list(path("subjects", sid, "reports"), order_by=("created_at", "asc"))
        ]
        if include_reports
        else []
    )

    bundle: dict[str, Any] = {
        "exportedAt": datetime.now(UTC),
        "scope": scope,
        "subject": {
            key: subject.get(key)
            for key in ("id", "display_label", "created_at", "is_active", "data_erased_at")
        },
        "consents": [
            _record(item)
            for item in repository.list(path("subjects", sid, "consents"), order_by=("created_at", "asc"))
        ],
        "caregiverRelationships": [
            _record(item) for item in repository.list(path("subjects", sid, "caregiverRelationships"))
        ],
        "accessLog": list_subject_audit_events(repository, sid, str(user.id), limit=1000),
    }
    if include_activities:
        bundle["sessions"] = sessions
        bundle["activitySummaries"] = activity_summaries
    if include_eeg:
        bundle["eegAnalyses"] = eeg_analyses
    if include_reports:
        bundle["eegReports"] = eeg_reports
        bundle["reports"] = reports
    if scope == "all":
        bundle["chatConversations"] = [_record(item) for item in repository.list(path("backendUsers", user.id, "conversations"))]
        twin_current = repository.get(path("subjects", sid, "digitalTwin", "current"))
        bundle["digitalTwin"] = {
            "current": _record(twin_current) if twin_current else None,
            "journal": _record(journal)
            if (journal := repository.get(path("subjects", sid, "digitalTwin", "journal")))
            else None,
            "history": [
                _record(item)
                for item in repository.list(
                    path("subjects", sid, "digitalTwinHistory"), order_by=("version", "asc")
                )
            ],
        }
    bundle["notes"] = [
        *EXPORT_NOTES,
        f"Export scope: {scope}.",
    ]

    audit_access(
        repository,
        user,
        "subject_data_exported",
        "subject_export",
        resource_id=sid,
        subject_id=sid,
        details={
            "scope": scope,
            "session_count": len(sessions),
            "summary_count": len(activity_summaries),
            "eeg_analysis_count": len(eeg_analyses),
            "report_count": len(reports),
        },
    )
    return bundle


def erase_subject_data(repository: Repository, subject: Document, user) -> dict[str, Any]:
    sid = str(subject.id)

    # 1. Stop collection first: withdraw every active consent (transactional, audited).
    withdrawn = 0
    for consent in repository.list(path("subjects", sid, "consents"), filters=(("status", "==", "granted"),)):
        withdraw_consent_record(repository, user, sid, consent.id)
        withdrawn += 1

    # 2. Delete research data, including nested subcollections.
    deleted = {
        name: repository.delete_collection(path("subjects", sid, name)) for name in ERASED_SUBJECT_COLLECTIONS
    }

    # Revoke the chat grant first so an in-flight generation cannot recreate erased history.
    repository.delete(path("backendUsers", user.id, "preferences", "attuneAI"))
    deleted["chatConversations"] = repository.delete_collection(path("backendUsers", user.id, "conversations"))

    # 3. Session retry records live in a top-level collection keyed by a hash.
    retry_records = repository.list("sessionIdempotency", filters=(("subject_id", "==", sid),))
    for record in retry_records:
        repository.delete(path("sessionIdempotency", record.id))
    deleted["sessionIdempotency"] = len(retry_records)

    # 4. Record that erasure happened (the subject, consent history and audit log are kept).
    now = datetime.now(UTC)
    repository.update(path("subjects", sid), {"data_erased_at": now})
    repository.set(
        path("auditEvents", str(uuid4())),
        {
            "actor_user_id": str(user.id),
            "subject_id": sid,
            "action": "subject_data_erased",
            "resource_type": "subject_data",
            "resource_id": sid,
            "details": {
                "withdrawn_consents": withdrawn,
                **{f"deleted_{key}": value for key, value in deleted.items()},
            },
            "created_at": now,
        },
    )

    return {
        "subject_id": sid,
        "erased_at": now,
        "withdrawn_consent_count": withdrawn,
        "deleted_document_counts": deleted,
    }


def delete_activity_summary(
    repository: Repository, subject: Document, summary_id: str, user
) -> dict[str, Any]:
    """Delete one activity history record and the stored trial events behind it.

    The parent session record is kept because other assigned activities may still
    reference it; the removed activity is simply no longer part of the history.
    """
    sid = str(subject.id)
    summary = repository.get(path("subjects", sid, "activitySummaries", summary_id))
    if summary is None:
        raise ApiError(404, "activity_summary_not_found", "The activity record was not found.")
    session_id = summary.get("session_id")
    session_activity_id = summary.get("session_activity_id")
    events_deleted = 0
    if session_id and session_activity_id:
        events_path = path(
            "subjects", sid, "sessions", session_id, "activities", session_activity_id, "events"
        )
        events_deleted = repository.delete_collection(events_path)
        repository.delete(
            path("subjects", sid, "sessions", session_id, "activities", session_activity_id)
        )
    repository.delete(path("subjects", sid, "activitySummaries", summary_id))
    now = datetime.now(UTC)
    audit_access(
        repository,
        user,
        "activity_record_deleted",
        "activity_summary",
        resource_id=summary_id,
        subject_id=sid,
        details={
            "session_id": session_id,
            "session_activity_id": session_activity_id,
            "events_deleted": events_deleted,
        },
    )
    return {
        "summary_id": summary_id,
        "session_id": session_id,
        "session_activity_id": session_activity_id,
        "events_deleted": events_deleted,
        "deleted_at": now,
    }


def delete_account(repository: Repository, subject: Document, user) -> dict[str, Any]:
    """Erase research data, remove the subject and delete the Firebase account.

    This is intentionally separate from data erasure: it removes the login as well.
    The audit event is kept (it contains no research content).
    """
    sid = str(subject.id)
    data = erase_subject_data(repository, subject, user)

    for relationship in repository.list(path("subjects", sid, "caregiverRelationships")):
        caregiver_id = relationship.get("caregiver_user_id")
        if caregiver_id:
            repository.delete(
                path("caregiverSubjectIndex", str(caregiver_id), "subjects", sid)
            )
        repository.delete(
            path("subjects", sid, "caregiverRelationships", relationship.id)
        )
    repository.delete(path("subjects", sid))

    auth_deleted, detail = _delete_firebase_user(str(user.firebase_uid))
    now = datetime.now(UTC)
    repository.set(
        path("auditEvents", str(uuid4())),
        {
            "actor_user_id": str(user.id),
            "subject_id": sid,
            "action": "account_deleted",
            "resource_type": "account",
            "resource_id": sid,
            "details": {"auth_deleted": auth_deleted, "auth_detail": detail},
            "created_at": now,
        },
    )
    return {
        "subject_id": sid,
        "deleted_at": now,
        "data": data,
        "auth_deleted": auth_deleted,
        "auth_deletion_detail": detail,
    }


def _delete_firebase_user(firebase_uid: str) -> tuple[bool, str]:
    try:
        from firebase_admin import auth as firebase_auth
    except Exception as exc:  # pragma: no cover - dependency is present in production
        logger.warning("firebase_admin_unavailable error_type=%s", type(exc).__name__)
        return False, "firebase_admin_unavailable"
    try:
        firebase_auth.delete_user(firebase_uid)
        return True, "deleted"
    except Exception as exc:
        logger.warning("firebase_user_delete_failed error_type=%s", type(exc).__name__)
        return False, type(exc).__name__
