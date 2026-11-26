# Attune FastAPI Backend

FastAPI uses Firebase Authentication for verified identity and Cloud Firestore
through the Firebase Admin SDK for application persistence. PostgreSQL,
SQLAlchemy, Alembic and the former local PostgreSQL Compose service are archived
under `backend/archive/postgresql_legacy/`; none is an active runtime dependency.
The original PostgreSQL requirements remain historical in `../backend_plan.md`.

The backend keeps the frontend-compatible `users/{uid}` profile shape and uses
subject-scoped Firestore documents for API-owned sessions, event records,
consents, summaries, reports, and Twin history. Existing frontend records are
not migrated, deleted, copied, or dual-written. Current frontend auth/provider
behavior remains intact; API token injection and deliberate cutover remain
future work. See [`../docs/adr-001-firestore-first.md`](../docs/adr-001-firestore-first.md)
and [`../docs/api_integration.md`](../docs/api_integration.md).

## Local setup (PowerShell; no PostgreSQL or Docker)

1. From the backend directory, make a local environment file and keep it
   uncommitted:

   ```powershell
   Set-Location -LiteralPath "C:\Users\Vln Rao\OneDrive\Desktop\ADHD_NEW\backend"
   Copy-Item .env.example .env
   ```

   Set `FIREBASE_PROJECT_ID` to the project ID used by the approved Firebase
   environment. `FIRESTORE_DATABASE_ID` defaults to `(default)`. Never place a
   service-account key or private credential in frontend code or commit it.

2. Create the environment and install the pinned backend/test dependencies:

   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements-dev.txt
   ```

3. For a developer-owned Firebase project, configure Application Default
   Credentials. Google user sign-in for Firebase Authentication requires a
   **Desktop app OAuth client from your project**, rather than the Cloud CLI's
   default OAuth client. Keep the downloaded client file outside this repository:

   ```powershell
   gcloud auth application-default login --client-id-file="C:\secure-location\desktop-client.json" --project=YOUR_FIREBASE_PROJECT_ID
   ```

   The signed-in Google account must have access to the same project configured
   by the frontend and `backend/.env`. If the Console says "You need additional
   access", use the project owner's account or obtain access from the owner;
   changing browser sign-in alone does not grant project permissions. Never
   weaken token revocation checks or Firestore rules to bypass this requirement.
   Alternatively, use an approved workload identity or server credential as
   described above. No local database or migration step is required. See
   [Firebase's local user-credential guidance](https://firebase.google.com/docs/admin/setup#test_with_gcloud_end_user_credentials).

4. Start FastAPI from `backend/`:

   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   - Liveness: `http://127.0.0.1:8000/health/live`
   - Firestore readiness: `http://127.0.0.1:8000/health/ready`
   - OpenAPI: `http://127.0.0.1:8000/docs`

   If Firebase project configuration or credentials are unavailable, liveness
   remains usable and readiness/protected operations fail safely. Do not point
   this app at production child data for local testing.

5. Optional emulator development can set `FIRESTORE_EMULATOR_HOST` (and, if
   using Auth Emulator tokens, `FIREBASE_AUTH_EMULATOR_HOST`) to an already
   running Firebase Emulator Suite. Unit tests do not require Docker, emulator,
   network access, or developer credentials.

## EEG interoperability

`POST /predict` accepts one Eyes Closed recording and an optional, distinct Eyes Open recording.
It returns per-condition harmonization reports, power maps, spectra and waveforms from usable data.
The current artifact set produces `Unscored` and a null probability. Check `signal_analysis_available`
and `classification_available` separately in `GET /health`. File upload limits and owner/consent checks
apply to the existing endpoints. The local model files remain available for artifact inspection.

See [EEG montage harmonization](../docs/eeg-montage-harmonization.md) for supported inputs,
sidecars, reference and geometry checks, the training-artifact audit and the validation command.

## Cross-modal session analysis

`POST /api/sessions/analyze` requires a verified Firebase bearer token and accepts
derived session data only. The EEG object accepts the model probability, predicted
class, frontal/central theta-beta ratios, frontal alpha asymmetry, spectral
entropy and top SHAP features. The activity object accepts task type, accuracy,
mean reaction time, reaction-time variability, omission/commission errors and
block progression. The webcam object accepts focus percentage, off-screen
episodes with root cause/recovery latency, blink rate/timestamps, alert
timestamps and an emotion timeline. EEG epoch timestamps may be top-level or
nested under `eeg`; session IDs and timestamps are optional.

The response contains an executive summary, EEG artifact/cleanliness analysis, a
descriptive cross-modal phenotype and concordance matrix, minute-level overlay
data, distraction breakdown by root cause/recovery speed and non-diagnostic
recommendations. The route is stateless: it does not persist results, accept raw
video/audio, or establish a diagnosis. The body is capped at 2 MiB; the generic
limit still applies to other routes.

## Checks

Run from `backend/`:

```powershell
python -m pytest -q
python -m compileall -q app tests
ruff check app tests
ruff format --check app tests
```

### Hardening and deployment

The API refuses oversized request bodies (413), rate-limits callers (429 with `Retry-After`),
and sets security headers on every response; see `app/core/hardening.py`, the settings in
`.env.example`, and `../docs/deployment.md` for configuration, the container (`Dockerfile`)
and the pre-launch checklist. The rate limiter is per instance, so add an edge limiter when
running more than one.

### Firestore emulator tests

Every API and repository test also runs against the real Firestore Admin
adapter when `FIRESTORE_EMULATOR_HOST` is set (otherwise those parametrizations
are skipped and only the in-memory repository is used). This needs JDK 21+ and
Node. From `backend/`:

```powershell
powershell -File .\scripts\run-emulator-tests.ps1
```

The same script also starts the Firebase **Auth** emulator, which
`tests/test_auth_emulator.py` uses to verify real Firebase ID tokens (custom-claim
roles, revocation, cross-user isolation). To run only those tests without Java:

```powershell
npx firebase-tools@15.34.2 emulators:exec --config ../frontend/firebase.json --only auth --project demo-attune-tests "python -m pytest -q tests/test_auth_emulator.py"
```

CI runs the same thing with `firebase emulators:exec` (see
`../.github/workflows/ci.yml`). The emulator project ID is `demo-attune-tests`;
`demo-` IDs can never reach a real Firebase project. If a failed run leaves the
emulator holding port 8080, stop the leftover `java` process before retrying.

The in-memory repository enforces Firestore's path rules (documents have an even
number of path segments, collections an odd number) so path mistakes fail in
unit tests too.

The API contract and collection model are documented in
[`../docs/api_integration.md`](../docs/api_integration.md). Tests use synthetic
claims/data. **They still do not verify live Firebase Authentication or a real
Firestore project** (only the emulator). No Firestore rules or indexes are
deployed automatically; review
[`../docs/firestore_indexes.md`](../docs/firestore_indexes.md) before a deliberate
deployment. EEG inference is available when the model directory is configured
and the artifacts load; webcam processing and AI Buddy remain unavailable
without their approved artifacts/providers.
