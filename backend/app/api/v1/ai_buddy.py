from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import CurrentUser
from app.core.config import Settings
from app.core.errors import ApiError
from app.repositories.dependencies import get_repository
from app.repositories.firestore import Repository, path
from app.schemas import AiBuddyMessageRequest
from app.services.authorization import get_subject_for_user, has_active_consent
from app.services.llama_explanation import chat_completion
from app.services.sessions import get_session

router = APIRouter(prefix="/ai-buddy", tags=["ai-buddy"])

SYSTEM_PROMPT = (
    "You are Attune's research assistant. You help a participant understand their own "
    "activity and EEG summaries in plain language. Use only the supplied context. "
    "Never diagnose ADHD, assign a risk or severity, invent scores, or recommend "
    "treatment or medication. If the context does not contain the answer, say what is "
    "missing. Describe values as research measurements, not clinical findings. "
    "Never ask for or repeat names, emails, raw EEG, video, or other identifiers."
)


def _context(repository: Repository, subject_id: UUID, session_id: UUID | None) -> dict[str, Any]:
    summaries = repository.list(
        path("subjects", subject_id, "activitySummaries"),
        order_by=("created_at", "desc"),
        limit=10,
    )
    analyses = repository.list(
        path("subjects", subject_id, "eegAnalyses"),
        order_by=("created_at", "desc"),
        limit=3,
    )
    context: dict[str, Any] = {
        "recentActivitySummaries": [
            {
                "activityCode": item.get("activity_code"),
                "mode": item.get("mode"),
                "createdAt": str(item.get("created_at")),
                "metrics": item.get("metrics"),
            }
            for item in summaries
        ],
        "recentEegAnalyses": [
            {
                "status": item.get("status"),
                "prediction": item.get("prediction"),
                "reason": item.get("reason"),
                "createdAt": str(item.get("created_at")),
                "explanation": item.get("explanation"),
            }
            for item in analyses
        ],
    }
    if session_id is not None:
        context["sessionId"] = str(session_id)
    return context


@router.post("/messages")
async def send_ai_buddy_message(
    payload: AiBuddyMessageRequest,
    request: Request,
    current_user: CurrentUser,
    repository: Repository = Depends(get_repository),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    if not settings.llama_enabled or not (settings.llama_api_url or "").strip():
        raise ApiError(
            503,
            "ai_buddy_unavailable",
            "The AI Buddy provider is not configured; no message was sent.",
        )

    if payload.subject_id is None and payload.session_id is None:
        from app.rag.chat import Question, generate
        async for event, data in generate(settings, Question(question=payload.message), []):
            if event == "done":
                return {**data, "reply": data["answer"], "provider": "groq" if data["model"] else None}
    subject_id: UUID | None = payload.subject_id
    if payload.session_id is not None:
        session = get_session(repository, current_user, payload.session_id)
        session_subject = session.subject_id
        if subject_id is not None and str(subject_id) != str(session_subject):
            raise ApiError(404, "session_not_found", "The requested session was not found.")
        subject_id = session_subject
    if subject_id is not None:
        get_subject_for_user(repository, current_user, subject_id)
        if not has_active_consent(repository, subject_id, "ai_explanation"):
            raise ApiError(
                403,
                "consent_required",
                "An active 'ai_explanation' consent is required before using AI Buddy with your records.",
            )
        context = _context(repository, subject_id, payload.session_id)
    else:
        context = {"note": "No participant records were supplied for this question."}

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": "Participant context:\n"
            + str(context)
            + "\n\nQuestion:\n"
            + payload.message,
        },
    ]
    reply = await run_in_threadpool(chat_completion, settings, messages, max_tokens=700)
    if reply is None:
        raise ApiError(
            502,
            "ai_buddy_failed",
            "The AI Buddy provider did not return a usable answer; nothing was stored.",
        )
    return {
        "reply": reply.strip(),
        "provider": "llama",
        "model": settings.llama_model,
    }
