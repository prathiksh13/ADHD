from types import SimpleNamespace

import pytest

from app.auth import firebase
from app.core.config import Settings
from app.core.errors import ApiError


@pytest.fixture(autouse=True)
def isolated_admin(monkeypatch):
    firebase._get_firebase_app.cache_clear()
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    def missing_app(_):
        raise ValueError("No app")
    monkeypatch.setattr(firebase.firebase_admin, "get_app", missing_app)
    yield
    firebase._get_firebase_app.cache_clear()


def test_backend_env_credential_path_is_loaded_and_used(tmp_path, monkeypatch):
    credential = tmp_path / "admin.json"
    credential.write_text("{}", encoding="utf-8")
    env = tmp_path / ".env"
    env.write_text(f"FIREBASE_PROJECT_ID=synthetic-project\nGOOGLE_APPLICATION_CREDENTIALS={credential.as_posix()}\n", encoding="utf-8")
    settings = Settings(_env_file=env)
    certificate = SimpleNamespace(project_id="synthetic-project")
    loaded = []
    monkeypatch.setattr(firebase.credentials, "Certificate", lambda filename: loaded.append(filename) or certificate)
    monkeypatch.setattr(firebase.firebase_admin, "initialize_app", lambda cert, options, name: SimpleNamespace(project_id=options["projectId"], credential=cert))
    app = firebase._get_firebase_app(settings.firebase_project_id, settings.google_application_credentials)
    assert loaded == [str(credential)]
    assert app.credential is certificate


def test_missing_credential_reports_actionable_error(tmp_path):
    with pytest.raises(ApiError) as error:
        firebase._get_firebase_app("synthetic-project", tmp_path / "missing.json")
    assert error.value.code == "firebase_credentials_unavailable"
    assert "GOOGLE_APPLICATION_CREDENTIALS" in error.value.message


def test_project_mismatch_is_rejected_before_sdk_initialization(tmp_path, monkeypatch):
    credential = tmp_path / "admin.json"
    credential.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(firebase.credentials, "Certificate", lambda _: SimpleNamespace(project_id="other-project"))
    with pytest.raises(ApiError) as error:
        firebase._get_firebase_app("synthetic-project", credential)
    assert error.value.code == "firebase_project_mismatch"


def test_production_project_rejects_emulator_environment(monkeypatch):
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    with pytest.raises(ApiError) as error:
        firebase._get_firebase_app("synthetic-project")
    assert error.value.code == "firebase_emulator_misconfigured"
