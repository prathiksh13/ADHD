"""Authenticated public-knowledge chat and opt-in, account-owned conversation history."""
import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import VerifiedIdentity
from app.core.errors import ApiError
from app.rag.chat import Previous, Question, generate
from app.rag.personal import build_personal
from app.repositories.firestore import path

router = APIRouter(prefix="/chat", tags=["chat"])


def chats(uid):
    return path("backendUsers",uid,"conversations")


def preference(uid):
    return path("backendUsers",uid,"preferences","attuneAI")


def store(request):
    repo = request.app.state.repository
    if repo is None:
        raise ApiError(503,"history_unavailable","Account history storage is unavailable.")
    return repo


def get_chat(repo, uid, cid):
    item = repo.get(path(chats(uid),str(cid)))
    if not item:
        raise ApiError(404,"chat_missing","Conversation unavailable.")
    return item


class Preference(BaseModel):
    enabled: bool


class Rename(BaseModel):
    title: str = Field(min_length=1,max_length=100)


@router.get("/health")
def health(request:Request, identity:VerifiedIdentity):
    s = request.app.state.settings
    root = s.rag_directory
    pointer = root/"active.json"
    active = json.loads(pointer.read_text("utf-8")) if pointer.is_file() else {}
    attempt = {}
    attempt_path = root/"attempt.json"
    if attempt_path.is_file():
        try:
            attempt = json.loads(attempt_path.read_text("utf-8"))
        except ValueError:
            attempt = {}
    statuses = active.get("sources") or attempt.get("sources") or {}
    failed = {key: value for key, value in statuses.items() if value not in {"fetched", "permission_required"}}
    return {
        "index_available": bool(active),
        "documents": active.get("documents", 0),
        "chunks": active.get("chunks", 0),
        "organizations": active.get("organizations", []),
        "sources": len(statuses),
        "failed_sources": failed,
        "last_ingestion": active.get("at"),
        "last_attempt": attempt.get("at"),
        "embedding_model": s.rag_embedding_model,
        "reranker": s.rag_reranker,
        "chat_model": s.rag_chat_model,
        "fallback_model": s.rag_chat_fallback_model,
        "provider_configured": bool(s.llama_enabled and s.llama_api_key),
        "retrieval": {
            "candidates": s.rag_candidates,
            "evidence_limit": s.rag_evidence_limit,
            "chunk_tokens": s.rag_chunk_tokens,
            "overlap_tokens": s.rag_overlap_tokens,
            "max_iterations": s.rag_agent_max_iterations,
        },
    }


@router.get("/preferences")
def prefs(request:Request, identity:VerifiedIdentity):
    try:
        doc = store(request).get(preference(identity.uid)) or {}
        return {"enabled":bool(doc.get("enabled")), "available":True}
    except ApiError as exc:
        if exc.status_code != 503:
            raise
        return {"enabled":False, "available":False}


@router.patch("/preferences")
def set_prefs(choice:Preference, request:Request, identity:VerifiedIdentity):
    from uuid import uuid4
    store(request).set(preference(identity.uid),{"enabled":choice.enabled,"revision":str(uuid4()),"updated_at":datetime.now(UTC)})
    return choice


@router.get("/conversations")
def list_chats(request:Request, identity:VerifiedIdentity, q:str="", after:str=""):
    # The owner path is always derived from a verified token, including during search.
    try:
        records = store(request).list(chats(identity.uid),order_by=("updated_at","desc"))
    except ApiError as exc:
        if exc.status_code != 503:
            raise
        return {"items":[], "next":None, "available":False}
    matches = [r for r in records if q.casefold() in r["title"].casefold()]
    if after:
        pos = next((i+1 for i,r in enumerate(matches) if r.id==after),len(matches))
        matches = matches[pos:]
    return {"items":[{k:r[k] for k in ("id","title","updated_at","version")} for r in matches[:50]],
            "next":matches[49].id if len(matches)>50 else None}


@router.get("/conversations/{cid}")
def detail(cid:UUID, request:Request, identity:VerifiedIdentity):
    return get_chat(store(request),identity.uid,cid)


@router.patch("/conversations/{cid}")
def rename(cid:UUID, value:Rename, request:Request, identity:VerifiedIdentity):
    repo = store(request)
    key = path(chats(identity.uid),str(cid))
    def write(tx):
        if not tx.get(key):
            raise ApiError(404,"chat_missing","Conversation unavailable.")
        title = value.title.strip()
        if not title:
            raise ApiError(422,"empty_title","Enter a title.")
        tx.update(key,{"title":title,"updated_at":datetime.now(UTC)})
    repo.run_transaction(write)
    return {"id":str(cid),"title":value.title.strip()}


@router.delete("/conversations/{cid}")
def delete(cid:UUID, request:Request, identity:VerifiedIdentity):
    store(request).delete(path(chats(identity.uid),str(cid)))
    return {"deleted":True}


def prepare(repo,uid,body):
    prefs = repo.get(preference(uid)) or {}
    if not prefs.get("enabled"):
        raise ApiError(403,"history_consent_required","Enable chat history before saving.")
    item = repo.get(path(chats(uid),str(body.conversation_id)))
    turns = item["turns"] if item else []
    prior = next((t for t in turns if t["message_id"]==str(body.message_id)),None)
    if prior and prior["question"] == body.question:
        return [],prefs["revision"],prior
    if prior or (item["version"] if item else 0)!=body.version:
        raise ApiError(409,"chat_changed","Reload the conversation before continuing.")
    if body.regenerate:
        if not turns or turns[-1]["question"] != body.question:
            raise ApiError(409,"chat_changed","Only the latest question can be regenerated.")
        turns = turns[:-1]
    matching_turns = [turn for turn in turns if turn.get("mode", "general") == body.mode]
    return [Previous(question=t["question"],answer=t["answer"]) for t in matching_turns[-5:]],prefs["revision"],None


def persist(repo,uid,body,revision,result):
    key = path(chats(uid),str(body.conversation_id))
    def write(tx):
        choice = tx.get(preference(uid))
        item = tx.get(key)
        if not choice or not choice["enabled"] or choice["revision"]!=revision:
            raise ApiError(403,"history_consent_changed","Chat saving was turned off or changed.")
        if (item["version"] if item else 0)!=body.version:
            raise ApiError(409,"chat_changed","Conversation changed while the answer was generating.")
        turns = list(item["turns"] if item else [])
        if body.regenerate:
            turns.pop()
        turns.append(result)
        if len(turns)>60 or len(json.dumps(turns,ensure_ascii=False).encode("utf8"))>700_000:
            raise ApiError(422,"chat_full","Start a new chat to save more messages.")
        timestamp = datetime.now(UTC)
        tx.set(key,{"title":item["title"] if item else body.question[:85],"turns":turns,
                    "created_at":item["created_at"] if item else timestamp,"updated_at":timestamp,
                    "version":body.version+1})
    repo.run_transaction(write)


async def response_events(body,request,identity):
    history = body.history
    repo = None
    revision = None
    if body.save:
        repo = store(request)
        history,revision,replay = await run_in_threadpool(prepare,repo,identity.uid,body)
        if replay:
            yield "done",replay
            return
    personal = None
    if body.mode != "general":
        if body.subject_id is None:
            raise ApiError(422,"subject_required","Choose a participant record before asking a personal question.")
        repo = repo or store(request)
        user = SimpleNamespace(id=identity.uid, role=identity.role)
        personal = await run_in_threadpool(build_personal,repo,user,body.subject_id)
    try:
        async with asyncio.timeout(60):
            async for kind,data in generate(request.app.state.settings,body,history,personal):
                if await request.is_disconnected():
                    return
                if kind=="done" and body.save:
                    data["version"] = body.version+1
                    await run_in_threadpool(persist,repo,identity.uid,body,revision,data)
                yield kind,data
    except TimeoutError as exc:
        raise ApiError(504,"chat_timeout","The answer took too long. Please retry your question.") from exc


@router.post("/message")
async def message(body:Question, request:Request, identity:VerifiedIdentity):
    async for kind,data in response_events(body,request,identity):
        if kind=="done":
            return data
    raise ApiError(408,"chat_interrupted","The request was interrupted.")


@router.post("/stream")
async def stream(body:Question, request:Request, identity:VerifiedIdentity):
    async def events():
        try:
            async for kind,data in response_events(body,request,identity):
                yield f"event: {kind}\ndata: {json.dumps(data,ensure_ascii=False)}\n\n"
        except ApiError as exc:
            yield f"event: error\ndata: {json.dumps(exc.message)}\n\n"
        except Exception:
            yield 'event: error\ndata: "Chat service unavailable. Please retry."\n\n'
    return StreamingResponse(events(),media_type="text/event-stream",
                             headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})
