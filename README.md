# Store Manager Copilot

AI-assisted retail store operations copilot supporting **30 mandatory activities** (`ACT-01`–`ACT-30`) with deterministic analytics, strict store-boundary enforcement (`STORE-001`, secondary `WH-002`), and a mandatory **preview → approve/reject** execution gate.

## Architecture Overview

```mermaid
flowchart LR
    UI["React + Vite UI (5173)"] -->|"POST /api/chat/stream (SSE)"| API["FastAPI (8000)"]
    UI -->|"POST /api/actions/{id}/approve or /reject"| API
    API --> Coord["Coordinator"]
    Coord -->|"ACT-01..10 + follow-ups"| Insights["InsightsAgent (Read-Only)"]
    Coord -->|"ACT-11..30"| Exec["ExecutionAgent (Preview -> Approve Gate)"]
    Insights --> Calc["Deterministic Calculators + ReadOnlyStoreRepository"]
    Exec --> Pending["PendingActionRepository (BEGIN IMMEDIATE)"]
    Exec --> Tools["ExecutionToolkit + WriteStoreRepository"]
    Calc --> DB[("SQLite (store_copilot.db)")]
    Pending --> DB
    Tools --> DB
```

- **Backend (`backend/`)**: Python 3.12, FastAPI, Pydantic v2, SQLite (`backend/src/db/schema.sql` via `LockedConnection`/`LockedCursor` with `RLock` synchronization and `5000ms` busy timeout), `google-genai` (`GeminiLLMClient` with `system_instruction` separation and `DeterministicFallbackLLMClient` fallback on missing key or LLM outage), and HMAC-SHA256 bearer-token auth (`backend/src/auth.py`).
- **Frontend (`frontend/`)**: React 18, Vite, TypeScript (`frontend/src/App.tsx`, `frontend/src/api/client.ts` with automatic `/api/auth/login` token bootstrap).
- **Agents & Tools (`backend/src/agents/`, `backend/src/tools/`)**:
  - `Coordinator`: Enforces `session_owners` binding, routes between `InsightsAgent` and `ExecutionAgent`, and preserves `conversation_turns` for follow-up queries.
  - `InsightsAgent`: Read-only deterministic KPIs and operational insights (`ACT-01`–`ACT-10`) with deterministic summary fallback if the LLM fails or times out.
  - `ExecutionAgent`: Preview-first, approval-gated operational writes (`ACT-11`–`ACT-30`) with `BEGIN IMMEDIATE` atomic claim, actor ownership checks, idempotent terminal states, and append-only `audit_logs`.

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` if needed. No API key is required for local deterministic/offline mode (`GEMINI_API_KEY` and `AUTH_SECRET` are optional; a per-process random `AUTH_SECRET` is generated if unset). Per-actor rate limiting defaults to `120` requests/minute on chat/action routes (`429`), and SQLite lock contention returns `503`.

### 2. Backend (`uv`)
```bash
cd backend
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

### 3. Frontend (`npm`)
```bash
cd frontend
npm install
npx playwright install chromium
```

## Running Locally

Start the backend API (port `8000`):
```bash
cd backend
PYTHONPATH=src .venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Start the frontend dev server (port `5173`):
```bash
cd frontend
npm run dev
```

## Validation & Tests

Run backend lint and full `pytest` suite:
```bash
backend/.venv/bin/ruff check backend/src backend/tests
cd backend && .venv/bin/pytest
```

Run frontend TypeScript/Vite build and Playwright E2E tests:
```bash
cd frontend
npm run build
npm run test:e2e
```

## Documentation
- Specification & Clarifications: `specs/001-store-manager-copilot/spec.md`
- Plan & Contracts: `specs/001-store-manager-copilot/plan.md`, `specs/001-store-manager-copilot/contracts/api-and-tools.md`
- ADRs: `docs/decisions/README.md`
- Interview Prep: `docs/interview/architecture-and-qa.md`
- AI Usage Evidence: `docs/ai-usage.md`

## Demo Walkthrough & Known Limitations
- **Insights-to-Action Demo**:
  1. Ask `Which products are out of stock or below reorder level?` (`ACT-05`).
  2. Follow up with `Assign replenishment to Ravi` (`ACT-11` resolves `SKU-001` from context and `STF-001` from name, computes `60` units from `target_stock_level`, and renders an Action Preview).
  3. Click **Approve** to persist the task and receive its `TSK-...` Reference ID (verified via `GET /api/records/{ref_id}` with a bearer token from `POST /api/auth/login`, which the React UI acquires automatically).
- **Known Limitations**:
  - Local simulation only (SQLite, single store `STORE-001`, mock notifications/POS/ERP/HR; no live external integrations).
  - Single-manager (`MGR-001`) local bearer-token session (`POST /api/auth/login`, optional `AUTH_SECRET`) without multi-user/multi-store RBAC.
  - Natural-language routing (`_detect_insight_activity` in `coordinator.py`) and action parsing (`nl_action_parser.py`) use 100% deterministic Python rules/regexes so all 30 activities work offline; Gemini is used only in `InsightsAgent` to phrase explanations of already-computed numbers.
- Single-intent routing per turn (multi-turn follow-ups are supported via `conversation_turns`, while single-turn compound-query splitting/merging is unsupported in v1).

