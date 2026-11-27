"""Explicit opt-in integration: public KB + Groq + Firebase Auth and Firestore emulators."""
import json
import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

pytestmark = pytest.mark.skipif(os.getenv("ATTUNE_LIVE_CHAT")!="1", reason="requires local emulators and Groq")


def test_live_grounded_stream_and_firestore_history():
    auth=os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
    assert auth.startswith(("127.0.0.1:","localhost:"))
    assert os.environ["FIRESTORE_EMULATOR_HOST"].startswith(("127.0.0.1:","localhost:"))
    project=os.environ["FIREBASE_PROJECT_ID"]
    assert project.startswith("demo-")
    # Auth emulator encrypted transport is local loopback; credentials and token stay in-process.
    response=httpx.post(f"http://{auth}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=fake-api-key",
                        json={"email":f"{uuid4()}@example.test","password":"synthetic-test-password","returnSecureToken":True})
    response.raise_for_status()
    headers={"Authorization":"Bearer "+response.json()["idToken"]}
    settings=Settings(firebase_project_id=project)
    with TestClient(create_app(settings)) as client:
        client.patch("/api/v1/chat/preferences",json={"enabled":True},headers=headers).raise_for_status()
        payload={"question":"How can classroom accommodations support students with ADHD?","save":True}
        response=client.post("/api/v1/chat/stream",json=payload,headers=headers)
        response.raise_for_status()
        events=[(lines[0],json.loads(lines[1][6:])) for block in response.text.strip().split("\n\n") if (lines:=block.splitlines())]
        assert events[-1][0]=="event: done"
        final=events[-1][1]
        assert final["generation_status"]=="completed", final.get("provider_status")
        assert final["sources"] and any(kind=="event: delta" for kind,_ in events)
        route="/api/v1/chat/conversations/"+final["conversation_id"]
        saved=client.get(route,headers=headers).json()
        assert saved["turns"][0]["sources"]==final["sources"]
        assert saved["turns"][0]["answer"]==final["answer"]
        client.delete(route,headers=headers).raise_for_status()
        assert client.get(route,headers=headers).status_code==404
