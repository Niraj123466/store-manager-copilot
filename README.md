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
  - `Coordinator` (`coordinator.py`): Enforces `session_owners` binding, runs a unified sync/streaming pre-routing pipeline (`security_guard.py`, two-layer `HybridMemoryStore` in `memory.py`, read-only `GeminiLLMClient.classify_intent()` with `5s` total / `3s` attempt budget and deterministic fallback, and `DeterministicEntityResolver` in `entity_resolver.py`), and routes between `InsightsAgent` and `ExecutionAgent`.
  - `InsightsAgent` (`insights_agent.py`): Read-only deterministic KPIs and operational insights (`ACT-01`–`ACT-10`) supporting validated `en`/`hi`/`mr`/`en-hi`/`en-mr` response languages with `[[NUM_k]]` numeric placeholder verification and deterministic summary fallback.
  - `ExecutionAgent` (`execution_agent.py`): Preview-first, approval-gated operational writes (`ACT-11`–`ACT-30`) with `BEGIN IMMEDIATE` atomic claim, actor ownership checks, idempotent terminal states, and append-only `audit_logs`.

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` if needed. No API key is required for local deterministic/offline mode (`GEMINI_API_KEY` and `AUTH_SECRET` are optional; a per-process random `AUTH_SECRET` is generated if unset). Per-actor rate limiting defaults to `120` requests/minute on chat/action routes (`429`), and SQLite lock contention returns `503`. Optional observability env vars: `LOG_LEVEL` (`INFO`), `LOG_FILE` (`logs/store_copilot.jsonl`, or `none` to disable), `LOG_FILE_LEVEL` (`DEBUG`), and `LOG_INCLUDE_TEXT` (`false`).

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
- Feature 001 Specification & Contracts: `specs/001-store-manager-copilot/spec.md`, `specs/001-store-manager-copilot/plan.md`, `specs/001-store-manager-copilot/contracts/api-and-tools.md`
- Feature 002 Specification, Plan & Tasks (Hybrid Routing, Memory & Security Upgrade): `specs/002-intelligent-routing-memory-security/spec.md`, `specs/002-intelligent-routing-memory-security/plan.md`, `specs/002-intelligent-routing-memory-security/tasks.md`
- ADRs (`DEC-01`–`DEC-12`): `docs/decisions/README.md`
- Request Tracing & Logs: Terminal prints concise single-line summaries with `X-Request-ID`; detailed stage timings, SSE `ttft_ms`, Gemini `usage_metadata`, and stack traces are written to `backend/logs/store_copilot.jsonl` (`jq 'select(.request_id=="req-...")' backend/logs/store_copilot.jsonl`).
- Interview Prep: `docs/interview/architecture-and-qa.md`
- AI Usage Evidence: `docs/ai-usage.md`

## Demo Walkthrough & Known Limitations
- **Insights-to-Action Demo (Explicit Lowest-Stock Step per `CL-16`)**:
  1. Ask `Which products are out of stock or below reorder level?` (`ACT-05`).
  2. Ask `Which of those has the lowest stock?` (`SKU-001` uniquely resolved; ambiguous multi-item `"that product"` or tied lowest stock asks for clarification).
  3. Follow up with `Assign replenishment to Ravi` (`ACT-11` resolves `SKU-001` and `STF-001`, computes `60` units from `target_stock_level`, and renders an Action Preview).
  4. Click **Approve** to persist the task and receive its `TSK-...` Reference ID (verified via `GET /api/records/{ref_id}` with a bearer token from `POST /api/auth/login`, which the React UI acquires automatically).
- **Opt-In Live Gemini Evaluation (`TS-048`)**:
  - Offline CI tests (`pytest`) run with mocked LLM clients and zero network credentials.
  - To run live Gemini classification evaluation against `backend/tests/eval/routing_eval_dataset.json`:
    `GEMINI_API_KEY=<key> PYTHONPATH=backend/src backend/.venv/bin/python backend/tests/eval/run_live_eval.py --live`
- **Known Limitations**:
  - Local simulation only (SQLite, single store `STORE-001`, mock notifications/POS/ERP/HR; no live external integrations).
  - Single-manager (`MGR-001`) local bearer-token session (`POST /api/auth/login`, optional `AUTH_SECRET`) without multi-user/multi-store RBAC.
  - **Reduced offline multilingual capability (`CL-19`, `FR-057`)**: When `GEMINI_API_KEY` is unset or Gemini fails/times out, the deterministic offline fallback supports English routing and follow-ups (`ACT-01`–`ACT-30`) and asks managers to rephrase unrecognized Hindi/Marathi/mixed queries in English rather than guessing.
  - Numeric placeholder verification protects numeric values in translated insights (`FR-056`), while semantic translation fidelity still depends on constrained templates and live Gemini quality (`SC-009b`).
  - Single-intent routing per turn (`FR-031`, `FR-043`: compound multi-activity requests ask the manager to select one activity at a time).

