from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import firebase_admin
from firebase_admin import auth, credentials
from firebase_admin.exceptions import FirebaseError, PermissionDeniedError, UnauthenticatedError, UnavailableError, DeadlineExceededError
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError

from app.core.errors import ApiError
from app.core.config import BACKEND_ROOT

APP_NAME = "attune-fastapi"


@lru_cache(maxsize=4)
def _get_firebase_app(project_id: str, credential_path: Path | None = None) -> firebase_admin.App:
    app_name = APP_NAME + "-" + project_id
    for name in ("FIREBASE_AUTH_EMULATOR_HOST", "FIRESTORE_EMULATOR_HOST"):
        host = os.environ.get(name)
        if host and (not project_id.startswith("demo-") or urlsplit("//" + host).hostname not in {"localhost", "127.0.0.1", "::1"}):
            raise ApiError(503, "firebase_emulator_misconfigured",
                           "Firebase emulator settings require a local demo project. Remove emulator settings for this Firebase project.")
    try:
        app = firebase_admin.get_app(app_name)
    except ValueError:
        app = None
    if app is not None:
        if app.project_id != project_id:
            raise ApiError(503, "firebase_project_mismatch", "Firebase Admin targets a different project. Check FIREBASE_PROJECT_ID and restart the backend.")
        return app
    certificate = None
    if credential_path is not None and not project_id.startswith("demo-"):
        target = credential_path.expanduser()
        if not target.is_absolute():
            target = BACKEND_ROOT / target
        if not target.is_file():
            raise ApiError(503, "firebase_credentials_unavailable",
                           "The backend Firebase credential file is missing. Set GOOGLE_APPLICATION_CREDENTIALS in backend/.env to an existing Admin credential file.")
        try:
            certificate = credentials.Certificate(str(target))
        except (ValueError, OSError) as exc:
            raise ApiError(503, "firebase_credentials_unavailable", "The backend Firebase credential file is invalid or unreadable.") from exc
        if certificate.project_id != project_id:
            raise ApiError(503, "firebase_project_mismatch", "The Firebase Admin credential belongs to a different project.")
    try:
        return firebase_admin.initialize_app(certificate, options={"projectId": project_id, "httpTimeout": 15}, name=app_name)
    except (DefaultCredentialsError, GoogleAuthError, ValueError) as exc:
        raise ApiError(503, "firebase_credentials_unavailable",
                       "Configure Firebase Admin credentials on the backend using GOOGLE_APPLICATION_CREDENTIALS or Application Default Credentials.") from exc


def verify_firebase_id_token(token: str, project_id: str | None, *, credential_path: Path | None = None) -> dict[str, Any]:
    if not project_id:
        raise ApiError(
            503,
            "firebase_project_not_configured",
            "Firebase token verification is not configured on this server.",
        )
    try:
        app = _get_firebase_app(project_id, credential_path)
        claims = auth.verify_id_token(token, app=app, check_revoked=True)
    except ApiError:
        raise
    except (auth.InvalidIdTokenError, auth.ExpiredIdTokenError, auth.RevokedIdTokenError) as exc:
        raise ApiError(401, "invalid_bearer_token", "The Firebase ID token is invalid or expired.") from exc
    except (DefaultCredentialsError, GoogleAuthError) as exc:
        raise ApiError(
            503,
            "firebase_credentials_unavailable",
            "Firebase token verification is not configured on this server.",
        ) from exc
    except (PermissionDeniedError, UnauthenticatedError, UnavailableError, DeadlineExceededError) as exc:
        raise ApiError(503, "firebase_verifier_unavailable",
                       "Firebase Admin could not verify the account. Check server credentials, Firebase permissions and connectivity.") from exc
    except Exception as exc:
        # Firebase SDK error text may contain request details; return safe text only.
        if isinstance(exc, FirebaseError):
            raise ApiError(
                401, "invalid_bearer_token", "The Firebase ID token could not be verified."
            ) from exc
        raise ApiError(
            503, "firebase_verifier_unavailable", "Firebase token verification is temporarily unavailable."
        ) from exc
    return claims
