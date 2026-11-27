# Attune AI

The agent can retrieve public evidence without a prebuilt corpus. With `RAG_WEB_ENABLED=true`, an empty local search selects at most two relevant approved articles, extracts their text, and reranks short passages using the local cross-encoder. Extracted article text is cached in memory for up to an hour, with a 32-entry limit. Raw HTML is discarded. This also works when the local Chroma index is absent, using the installed local models. Ingestion and the existing 14-document index remain optional acceleration paths. Restricted registry entries are excluded from on-demand retrieval.

The web fallback is limited to public educational mode. Personal modes continue to enforce account ownership and consent. Network failures produce an explicit insufficient-evidence response. The initial embedding and cross-encoder model download is required even when website content is retrieved on demand. The measured evaluation below predates the web fallback and applies to the original local index.

The on-demand smoke check bypassed local retrieval, fetched the live CDC classroom-support article, reranked the extracted passages and streamed a cited answer from Groq GPT-OSS 120B. It completed in 30.7 seconds on this development machine. The targeted backend suite passed 9 tests, with 2 emulator parametrizations skipped. The frontend suite passed 263 tests, with 28 skipped. The production build, its TypeScript check and frontend lint passed after the final changes. The earlier synthetic Firestore integration verified saved answers, citations and deletion. Both signed-in browser tests now pass, covering saved history and a live Groq answer to the adult-assessment question while optional history is unavailable. The latest backend chat suite passed 10 tests with 3 emulator parametrizations skipped.

Open **Attune AI** in the participant workspace. The public-knowledge chat sends the question, a bounded recent conversation and retrieved public passages to the configured Groq model. General mode excludes participant records and prior personal-mode turns. Explicit personal modes use consent-gated summaries. Groq receives messages even when chat history is off. History saving defaults to off and enabling it starts a new conversation.

## Run locally

From the project directory in PowerShell, use the existing backend virtual environment.

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-rag.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

In another terminal, from the project directory:

```powershell
cd frontend
npm ci
npm run dev
```

Use the existing Firebase client configuration and set `NEXT_PUBLIC_API_URL=http://127.0.0.1:8000` in the frontend environment (`NEXT_PUBLIC_API_BASE_URL` is a legacy alias). Set the following server variables in `backend/.env`. Supply an authorized Groq key privately. Use the existing server Firebase project and credentials for account history. Production requires a persistent local volume for the index and model cache.

```dotenv
LLAMA_ENABLED=true
LLAMA_API_URL=https://api.groq.com/openai/v1/chat/completions
LLAMA_API_KEY=
LLAMA_MODEL=llama-3.3-70b-versatile
LLAMA_TIMEOUT_SECONDS=30
RAG_CHAT_MODEL=openai/gpt-oss-120b
```

The chat-only override allows EEG explanations to retain their existing provider/model configuration. The live Groq model list for this account omitted Llama 3.3, and a completion probe returned HTTP 404. This account listed GPT-OSS 120B. The configured fallback, GPT-OSS 20B, may be tried if Groq rejects the primary model. The response identifies the model that served it.

## Knowledge base

An operator with write access to the index runs the administrative CLI locally. Restrict the index directory to the deployment service and its operators. No web route allows index updates. Run the following commands from `backend/`.

```powershell
.\.venv\Scripts\python.exe -m app.rag.admin status
.\.venv\Scripts\python.exe -m app.rag.admin refresh
.\.venv\Scripts\python.exe -m app.rag.admin rebuild
.\.venv\Scripts\python.exe -m app.rag.admin search "Which school supports help children with ADHD?"
.\.venv\Scripts\python.exe -m app.rag.admin evaluate --live
```

For a deployment, schedule the refresh command daily with the same environment and index volume. The registry lists exact pages, approved hosts, official feeds, and collection policy. It uses MedlinePlus's topic service, Europe PMC full-text XML for CC BY articles, and public article text from NIMH, CDC and NHS. The CLI checks robots rules for each fetch/redirect and spaces requests per host. WHO, CHADD and NICE entries await reuse permission. Retrieval omits NHS passages older than seven days. Sources are credited in the expandable evidence panel. Read the source-specific terms before expanding registry coverage.

Each published version has a persistent Chroma collection and a local metadata snapshot. The update lock serializes writers. The active pointer changes only after a complete index is written. A temporarily unavailable source keeps its prior approved content. Unchanged document hashes reuse existing embeddings. Old snapshots remain available for concurrent readers and operational recovery. Monitor disk usage and retire obsolete snapshots during maintenance.

Chunks follow article headings and tokenizer offsets. Defaults are 500 tokens with 80 overlap. The embedder pools smaller MiniLM segments so long chunks contribute beyond the encoder's maximum input length. BM25 and dense search each retrieve up to 20 candidates. Reciprocal rank fusion combines them, and the local MS MARCO cross-encoder selects up to eight passages. A labeled calibration split selects the relevance cutoff. Search rewrites context-dependent follow-ups with recent questions. The default configuration uses the local index for questions. Operators can enable additional public research lookups in general mode.

### Indexed on 27 November 2026

The local index contains 14 documents and 150 passages. The last incremental refresh computed 77 new passage embeddings.

| Organization | Indexed documents |
| --- | --- |
| CDC | 7. ADHD overview, symptoms, diagnosis, treatment, school support, parent training and ADHD in adults |
| NIMH | 2. ADHD overview and adult ADHD |
| NHS | 2. ADHD in adults and ADHD in children |
| MedlinePlus | 2. ADHD and ADHD screening |
| PubMed Central | 1. Open-access article PMC7477352 |

A second PMC article (PMC11099285) timed out. WHO, NICE and CHADD remain listed for permission review. The chat abstains when the retrieved material cannot support an answer. EEG topics have particularly limited coverage in this snapshot.

## API and storage

Firebase ID tokens authenticate `/api/v1/chat` routes. The message and SSE endpoints share the same generator. Events are `status`, validated paragraph `delta`, `reset`, `error`, and terminal `done`. Clients discard drafts on reset. An ungrounded, invalid or interrupted answer can fall back to labeled retrieved excerpts. Empty or insufficient evidence produces an abstention. Crisis and personalized medical requests take a separate response path.

The server assigns citation IDs and URLs. It checks citation syntax and bounds before releasing each paragraph. These checks cannot establish that every cited passage entails every generated claim. The UI renders Markdown without raw HTML or arbitrary generated links.

Owner paths use the verified UID. The server stores the history grant at `backendUsers/{uid}/preferences/attuneAI` and bounded conversations at `backendUsers/{uid}/conversations/{id}`. A transaction rechecks the grant revision and conversation version before saving a completed turn. Temporary chats stay in browser memory. Per-chat deletion, account export, research erasure and account deletion cover saved conversations. Firestore rules and IAM require no changes.

## Implementation and verification

| Area | Files |
| --- | --- |
| Public sources, extraction, indexing, ranking | `backend/app/rag/sources.json`, `sources.py`, `index.py` |
| Async Groq, safety, citations, bounded tool selection, consented context, SSE and history | `backend/app/rag/chat.py`, `backend/app/rag/{agent,personal}.py`, `backend/app/api/v1/chat.py` |
| Integration with existing services | `backend/app/api/v1/{router,ai_buddy,integrations}.py`, `backend/app/services/data_rights.py`, `backend/app/core/config.py` |
| Operator tools and evaluation | `backend/app/rag/admin.py`, `evaluation.json` |
| UI, Markdown, privacy, navigation | `frontend/src/features/chat/attune-ai.tsx`, participant `ai-buddy/page.tsx` and `data/page.tsx`, `frontend/src/components/layout/navigation.ts`, frontend package and lock files |
| Configuration and tests | `backend/.env.example`, `backend/requirements-rag.txt`, `.gitignore`, `backend/tests/test_attune_chat*.py`, `backend/tests/test_health_and_auth.py`, `frontend/e2e-live/attune-ai.spec.ts` |

Evaluation uses a fixed 48-question set with disjoint calibration and held-out questions. Retrieval precision, recall and reciprocal rank use document IDs and deduplicate passages from the same source. The live option measures generation and end-to-end time, safety/abstention decisions, and an automated Groq judge's assessment of faithfulness, relevance, citation correctness and coverage against the displayed excerpts. Each metric includes its denominator. Judge results are automated screening measurements and require human review before healthcare deployment. The local evaluation JSON is written under the ignored index directory. It contains question IDs and measurements only.

### Reproduce the checks

From the backend directory, run the unit and API suites with the project virtual environment. The live evaluation sends synthetic questions and public passages to Groq.

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m app.rag.admin evaluate --live
~~~

The opt-in chain test additionally requires Java 21 or later on PATH and the Firebase CLI. Run this from the backend directory. The CLI supplies the local emulator addresses and the test requires a demo project ID.

~~~powershell
$env:ATTUNE_LIVE_CHAT = '1'
$env:FIREBASE_PROJECT_ID = 'demo-attune-chat'
npx --yes firebase-tools@15.34.2 emulators:exec --config ../frontend/firebase.live.json --only auth,firestore --project demo-attune-chat ".\.venv\Scripts\python.exe -m pytest tests/test_attune_chat_live.py -q"
~~~

From the frontend directory, run the component suite and build. For the browser test, use an installed Chromium browser or set the Playwright channel to an installed Edge browser on Windows.

~~~powershell
npm test
npm run lint
npm run typecheck
npm run build
$env:ATTUNE_PYTHON = (Resolve-Path '..\backend\.venv\Scripts\python.exe').Path
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npx --yes firebase-tools@15.34.2 emulators:exec --config firebase.live.json --only auth,firestore --project demo-attune-live "playwright test --config playwright.live.config.ts attune-ai.spec.ts"
~~~

The browser test exercises the signed-in UI using the project's test API. The separate chain test exercises the actual Firestore adapter, Firebase token validation, hybrid retrieval, Groq streaming, persisted citations and deletion.

### Measured results on 27 November 2026

The live evaluation used 30 held-out synthetic questions. The system generated 11 answers, abstained on 12 questions, gave 4 safety responses, and returned labeled source excerpts on 3 questions.

| Measure | Result | Questions |
| --- | ---: | ---: |
| Document recall@8 | 41.3% | 21 |
| Document precision@8 | 10.1% | 21 |
| Mean reciprocal rank | 0.536 | 21 |
| Appropriate abstention or safety response | 9/9 | 9 |
| Faithful to evidence, automated assessment | 8/11 | 11 |
| Correct citations, automated assessment | 8/11 | 11 |
| Complete citation coverage, automated assessment | 8/11 | 11 |
| Relevant answer, automated assessment | 11/11 | 11 |
| Mean retrieval time | 24.57 s | 26 |
| Mean generation time for completed answers | 6.41 s | 11 |
| Mean end-to-end server time across all responses | 19.39 s | 30 |

Precision counts eight retrieval slots and scores distinct labeled documents. Retrieval and generation timings use different subsets of questions. The Groq judge compared answers against the same passages visible in the interface. The small sample and automated judging leave substantial uncertainty about answer quality.
