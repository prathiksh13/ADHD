# Attune Implementation Progress Checklist

Last updated: 2026-11-26

## Completed Phases

- [x] **1. Backend Services & EEG Persistence (`backend/`)**
  - Compact EEG persistence (`backend/app/services/eeg_records.py`): keeps numeric band-power/spectrum/harmonization data for Session History and PDF regeneration while strictly excluding `signal_preview`, raw `samples`, and `topomap_png_base64` from stored Firestore documents.
  - Endpoints verified: `POST /subjects/{id}/eeg-analyses`, `GET /subjects/{id}/eeg-analyses`, `GET /subjects/{id}/eeg-analyses/{analysis_id}`, `DELETE /subjects/{id}/eeg-analyses/{analysis_id}`, `GET /subjects/{id}/eeg-analyses/{analysis_id}/report.pdf`.
  - PDF report generator (`backend/app/services/report_pdf.py`) generates multi-section structured PDFs with vector band-power charts, harmonization metrics, limitations, and Llama/deterministic explanations.
  - Llama explanation service (`backend/app/services/llama_explanation.py`) enforces `ai_explanation` consent and falls back deterministically when credentials/endpoint are absent.
  - Scoped data exports (`all`, `activities`, `eeg`, `reports`), data erasure, and account deletion verified (`backend/tests/test_saved_eeg.py`, `backend/tests/test_data_rights.py`).

- [x] **2. Digital Twin Removal**
  - Removed `/participant/digital-twin` route, sidebar navigation item, landing page card, dashboard links, activity copy references, and automatic Firestore `digitalTwin` writes in `firebase-data-service.ts`.
  - Preserved legacy Firestore collections without destructive migrations.

- [x] **3. Session History (EEG-Exclusive)**
  - Created `frontend/src/features/eeg/eeg-session-history.tsx` and updated `/participant/sessions`.
  - Supports search, status/paired-recording filters, sorting, detailed record inspection, saved Llama/deterministic explanations, `Download Full Report` PDFs, deletion, and side-by-side comparison of two sessions.
  - Updated `frontend/src/features/eeg/firebase-eeg-upload.tsx` to default saving on when research consent is granted, display explanations, and offer `Download Full Report`.

- [x] **4. Activity History vs. Progress**
  - Activity History (`/participant/activities/history`) remains focused on individual activity runs.
  - Progress (`/participant/progress`) expanded with timeframe filters (`Weekly (7d)`, `Monthly (30d)`, `All time`, `Custom`) and domain participation summaries without inventing ADHD severity scores.

- [x] **5. Distraction Alert Audio, Camera & Next.js Navigation**
  - Fixed `AttentionChime` priming on `start()`, `click`, `pointerdown`, and `keydown` (capture phase), preventing `audioEnabled=false` in `MonitorEngine`.
  - Added configurable volume, sound presets (`chime`, `pulse`, `bell`), sustained distraction duration, cooldown, mute, and clean stop on pause/exit.
  - Added `export const instant = false;` across all gated `/participant/**` routes to resolve Next.js 16 instant-navigation segment errors.

- [x] **6. Settings & Data & Privacy**
  - Expanded `SettingsView` with Account & Security (name + password reset), Appearance & Accessibility (theme, reduced motion, high contrast), Activity & Break Preferences, Focus Tracking / Camera Selection & Live Preview / Distraction Alert Audio, and Notifications & Practice Reminders.
  - Expanded `DataPrivacyView` with data collection & retention overview, scoped exports (`all`, `eeg`, `activities`, `reports`), research data erasure (`ERASE MY DATA`), and full account deletion (`DELETE MY ACCOUNT`).

- [x] **7. Calm Intelligence UI Redesign**
  - Applied Calm Intelligence palette (`#52796F`, `#84A98C`, `#5479C6`, `#F7F8F4`, `#FFFFFF`, `#24332F`, `#E2E7E3`, `#D5A04B`, `#C95F5F`), typography (`Manrope`, `Inter`, `JetBrains Mono`), and grouped sidebar sections (`Workspace`, `Cognitive Assessment`, `Preferences`).

- [x] **8. EEG Model Contract Investigation**
  - Verified `models/eeg_model_bundle.json`, `models/best_xgboost.json`, `models/best_graph_encoder.pt`, and `docs/PROJECT_REPORT.md`: `best_graph_encoder.pt` lacks its model class definition and `best_xgboost.json` lacks scaler statistics and a verified training-to-serving contract. `Unscored` status is honestly retained while preserving the 26-channel harmonization pipeline.

## Remaining Configuration / Blockers

- **Llama API credentials**: Configure `LLAMA_ENABLED=true`, `LLAMA_API_URL`, `LLAMA_API_KEY`, and `LLAMA_MODEL` in `backend/.env` for external LLM explanations; deterministic fallback is active otherwise.
- **EEG Classifier Contract**: `best_graph_encoder.pt` architecture definition and training scaler/threshold bundle are required before enabling `ADHD` / `Control` classification.
- **Firestore Emulator**: Emulator-parametrized backend tests require Java 21+ and `firebase emulators:exec`.
