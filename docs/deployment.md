# Deployment and operations runbook

Status: **a starting point, not a verified production setup.** The container and the
hardening below were checked locally (the API start command, headers, size and rate
limits, the production frontend build). GitHub Actions (run 42850582795 on `c75563c`)
also confirmed the container image builds and the backend tests pass against the Auth and
Firestore emulators. A real deployment and every item under "Before real participants"
have **not** been done.

## Shape of the system

- **Frontend**: Next.js (`frontend/`). Static assets plus server-rendered routes; deploy to
  any Node-capable host (for example Vercel or a container). Public `NEXT_PUBLIC_*` values
  are baked in at build time, so a different provider or API URL needs a new build.
- **API**: FastAPI (`backend/`, `Dockerfile`). Stateless; stores data in Cloud Firestore and
  verifies Firebase ID tokens. Run any number of instances.
- **Identity and data**: Firebase Authentication and Cloud Firestore (ADR-001).

## Containers

- API: `backend/Dockerfile` (CI builds it).
- Frontend: `frontend/Dockerfile` (multi-stage; public `NEXT_PUBLIC_*` values are build
  arguments, see the header of the file). CI builds it with the default demo provider; it has
  not been run on a real host.

## Backend configuration

All via environment variables (or `backend/.env` locally; never commit it).

| Variable | Default | Purpose |
|---|---|---|
| `FIREBASE_PROJECT_ID` | none | Project used to verify tokens and reach Firestore. Required. |
| `FIRESTORE_DATABASE_ID` | `(default)` | Firestore database. |
| `ENVIRONMENT` | `development` | Set to `production` to send HSTS. |
| `FRONTEND_URL` | `http://localhost:3000` | Primary browser origin allowed by CORS. Trailing slash is removed. |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Optional additional exact browser origins, comma-separated. Never `*`. |
| `LOG_LEVEL` | `INFO` | Logs never contain tokens, request bodies, trial events or message content. |
| `MAX_REQUEST_BYTES` | `262144` | Larger request bodies get 413. The biggest legitimate request is a 24-trial batch (a few KB). |
| `RATE_LIMIT_PER_MINUTE` | `240` | Per authenticated caller (hashed token). `0` disables. |
| `RATE_LIMIT_IP_PER_MINUTE` | `600` | Per client address. `0` disables. |
| `TRUST_PROXY_HEADERS` | `false` | Use `X-Forwarded-For` for the client address. Enable only behind a proxy that overwrites it. |
| `METRICS_TOKEN` | unset | Enables `GET /metrics` (Prometheus text) for callers sending this bearer token. See [observability](observability.md). |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | (uvicorn) proxies whose forwarded headers are honoured. |

**Credentials.** Use workload identity / Application Default Credentials. Do not bake
service-account key files into images or put them in the frontend. The Firebase Web
configuration in the frontend is public by design and is not a secret.

**Health.** `GET /health/live` (process only) and `GET /health/ready` (reads Firestore; 503
when unavailable). Both are exempt from rate limiting.

## Frontend configuration

| Variable | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_DATA_PROVIDER` | `firebase` | Only Firebase is supported. |
| `NEXT_PUBLIC_API_URL` | `http://127.0.0.1:8000` | FastAPI origin without `/api/v1`. |
| `NEXT_PUBLIC_API_BASE_URL` | unset | Legacy alias; used only when `NEXT_PUBLIC_API_URL` is empty. |
| `NEXT_PUBLIC_FIREBASE_*` | none | Public Firebase Web App values. Required. |

`NEXT_PUBLIC_*` values are inlined at build time. Change the API URL or Firebase
project, then rebuild/redeploy. Do not put service-account credentials or Admin
SDK secrets in any `NEXT_PUBLIC_*` variable.

## Render and Vercel

- **Vercel**: import the repository, set **Root Directory** to `frontend`, and add
  the `NEXT_PUBLIC_*` variables above for Production and Preview. Vercel detects
  Next.js; no custom build command is required.
- **Render**: the repository includes `render.yaml` for `backend/` as a Python
  web service and `frontend/` as a Node web service. After the first deploy, set
  the synced environment variables: `FRONTEND_URL` on the API to the frontend
  origin and `NEXT_PUBLIC_API_URL` on the frontend to the API origin. Both values
  are required for cross-origin browser requests.
- The included Dockerfiles remain valid for container hosts. For the frontend,
  pass `NEXT_PUBLIC_API_URL` (or the legacy `NEXT_PUBLIC_API_BASE_URL`) and the
  Firebase Web App values as build arguments.

## What the hardening does and does not do

- Security headers on every API and page response (`nosniff`, no framing, no referrer, no
  caching of API data, camera/microphone/geolocation denied, HSTS in production).
- Request size limit and rate limits, as above.
- The rate limiter is **in-process**: each instance counts separately, so N instances allow
  roughly N times the limit. It is a safety net against runaway clients, not a global
  control. Ready-to-review edge configurations are in `deploy/edge/` (`cloud-armor.sh` for
  Google Cloud, `nginx.conf` for self-hosting). **They have not been run or verified.**
  Put one in front before serious exposure, and set `TRUST_PROXY_HEADERS` accordingly.
- The frontend sets no script-restricting CSP (a nonce-based CSP needs fully dynamic
  rendering, which the app does not use) and no Cross-Origin-Opener-Policy (it would break
  Firebase popup sign-in). Revisit if the rendering model changes.
- Metrics and alert rule examples: [observability](observability.md) (implemented in the
  API; not connected to a monitoring service).
- **Not implemented:** Firebase App Check, bot protection, WAF rules, a connected alerting
  service, browser error reporting.

## Dependency audit

`npm audit --omit=dev` reports 0 vulnerabilities. `@grpc/grpc-js` (pulled in by the
Firebase web SDK, which pins an old range) is forced to a patched release with an npm
`overrides` entry in `frontend/package.json`; the browser Firestore client does not load it,
and build, tests and end-to-end checks pass with the override. Remove the override when
Firebase ships a patched dependency. `npm audit` still lists moderate **dev-only** issues in
the lint toolchain (`minimatch` in `typescript-eslint`), which only process trusted source.

## Firestore rules and indexes

Rules and index definitions live in `frontend/firestore.rules` and
`frontend/firestore.indexes.json`. Deploying them is a deliberate, separate step:

```powershell
npx firebase-tools@15.34.2 deploy --only firestore:rules,firestore:indexes --project <project-id>
```

All composite indexes the API queries need are defined in `frontend/firestore.indexes.json`
(see `docs/firestore_indexes.md`) but **not deployed**. The emulator does not enforce
indexes, so they are unproven against a real project until deployed and exercised.

## Assigning roles

Caregiver, clinician and researcher roles are Firebase custom claims, set only by a trusted
operator with `backend/scripts/set_role.py` (see its docstring). Users must sign in again
(or use `--revoke`) for a new role to take effect.

## Before real participants (nothing here is done)

1. **Consent**: replace the draft consent wording and version with approved text; decide the
   guardian/assent flow for children.
2. **Ethics and legal review** of what is stored (child behavioural data), retention, and
   cross-border hosting.
3. **Retention policy** and a decision about older Firebase-only records (they are not
   covered by the erasure tool).
4. Deploy and test the Firestore rules and indexes in a staging project; add automated
   rules tests.
5. Staging environment, backups/export schedule for Firestore, monitoring and alerting,
   log retention.
6. App Check and an edge rate limiter.
7. A live end-to-end test of the Firebase-mode screens against a staging project.
8. Verify the container image runs on the target platform (CI proves it builds).
