# Store Manager Copilot

AI-assisted retail supermarket operations copilot that lets a Store Manager query store performance and execute operational workflows through a single chat interface instead of switching across fragmented POS, ERP/WMS, HR, and ticketing systems.

Built for single-store operation (`STORE-001`, with validated replenishment transfer requests from designated secondary warehouse `WH-002`), the copilot supports **30 mandatory activities** (`ACT-01`–`ACT-30`), multi-turn follow-ups, deterministic KPI calculations, and a mandatory **preview → explicit approve/reject** execution gate backed by local mock integrations.

---

## Key Capabilities

- **30 Store-Management Activities (`ACT-01`–`ACT-30`)**:
  - **Read-Only Insights (`ACT-01`–`ACT-10`)**: Yesterday's sales vs. target, 7-day sales trend, best/worst products & categories, POS transaction count & average basket value, out-of-stock/below-reorder alerts, overstocked/slow-moving analysis, overdue/at-risk deliveries, high-return exceptions, upcoming understaffed shifts, and P1/P2/P3 daily priorities. See the full [30-Activity Traceability Matrix](specs/001-store-manager-copilot/contracts/api-and-tools.md#4-complete-30-activity-traceability-matrix).
  - **Approval-Gated Execution (`ACT-11`–`ACT-30`)**: Replenishment tasks, purchase requisitions, `WH-002 → STORE-001` stock transfers, physical stock counts, stock-mismatch investigations, disposal requests, merchandising tasks, price-label corrections, markdown/promotion requests, supplier follow-ups, goods-receipt discrepancies, customer complaints, refund approvals, roster changes, shift checklists, maintenance tickets, safety incidents, area manager summaries, task updates/closures, and overdue task rescheduling/escalation.
- **Strict Agent Separation**: `Coordinator` routes between a read-only `InsightsAgent` and an approval-gated `ExecutionAgent`.
- **Hybrid Intent Classification & Deterministic Fallback**: Uses `google-genai` structured JSON classification (`5s` total / `3s` attempt budget) with automatic fallback to deterministic English routing when `GEMINI_API_KEY` is unset or Gemini fails.
- **Two-Layer Hybrid Memory & Deterministic Entity Resolution**: Combines a 10-turn recent window with up to 15 DB-validated entity/action records across 50 assistant turns (`24h` TTL) and verifies every candidate against `STORE-001` records before previewing.
- **Human-in-the-Loop Approval, Idempotency & Audit Trail**: Every write action generates a `PendingAction` preview; execution occurs only on explicit `POST /api/actions/{id}/approve` with SQLite `BEGIN IMMEDIATE` atomic claim semantics, post-write record verification, and an append-only `audit_logs` table.
- **Security & Mock-Only Isolation**: HMAC-SHA256 bearer tokens (`POST /api/auth/login`), `session_owners` binding, prompt-injection pre/post-guards with metadata-only security audit logging (`CL-20`), and 100% local SQLite mock persistence (zero live external POS/ERP/HR/email calls).

---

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

- **Frontend (`frontend/`)**: React 18, Vite 5, TypeScript 5 (`frontend/src/App.tsx`, `frontend/src/api/client.ts` with automatic `/api/auth/login` token bootstrap and SSE streaming).
- **Backend (`backend/`)**: FastAPI, Pydantic v2, SQLite (`backend/src/db/schema.sql` via `LockedConnection`/`LockedCursor` with `RLock` synchronization and `5000ms` busy timeout), `google-genai` (`GeminiLLMClient` with `system_instruction` separation and `DeterministicFallbackLLMClient` fallback), and HMAC-SHA256 bearer-token auth (`backend/src/auth.py`).
- **Agents & Tools (`backend/src/agents/`, `backend/src/tools/`)**:
  - `Coordinator` (`coordinator.py`): Enforces `session_owners` binding, runs a unified sync/streaming pre-routing pipeline (`security_guard.py`, `HybridMemoryStore` in `memory.py`, read-only `classify_intent()`, and `DeterministicEntityResolver` in `entity_resolver.py`), and routes between `InsightsAgent` and `ExecutionAgent`.
  - `InsightsAgent` (`insights_agent.py`): Read-only deterministic KPIs and operational insights (`ACT-01`–`ACT-10`) supporting validated `en`/`hi`/`mr`/`en-hi`/`en-mr` response languages with `[[NUM_k]]` numeric placeholder verification and deterministic summary fallback.
  - `ExecutionAgent` (`execution_agent.py`): Preview-first, approval-gated operational writes (`ACT-11`–`ACT-30`) with `BEGIN IMMEDIATE` atomic claim, actor ownership checks, idempotent terminal states, and append-only `audit_logs`.

---

## Technology Stack

- **Backend**: Python `>=3.11`, FastAPI `>=0.115.0`, Uvicorn `>=0.30.0`, Pydantic `>=2.9.0`, `google-genai >=1.0.0`, SQLite (stdlib `sqlite3`).
- **Frontend**: React `^18.3.1`, TypeScript `^5.6.2`, Vite `^5.4.10`.
- **Testing & Quality**: `pytest >=8.3.0`, `httpx >=0.27.0`, `ruff >=0.6.0`, `@playwright/test ^1.48.0`.

---

## Project Structure

```text
.
├── AGENTS.md                       # AI engineering assistant operating contract
├── .env.example                    # Environment variable template (no secrets)
├── backend/
│   ├── pyproject.toml              # Python dependencies, pytest & ruff config
│   ├── src/
│   │   ├── api/main.py             # FastAPI app, auth, SSE streaming, rate limiting
│   │   ├── agents/                 # Coordinator, InsightsAgent, ExecutionAgent, memory, resolver, guards
│   │   ├── calculators/insights.py # Deterministic KPI & ranking calculators (ACT-01..10)
│   │   ├── db/                     # schema.sql, connection.py, seed.py (18 SKUs, 14d POS, 7 staff)
│   │   ├── models/                 # Domain, API/tool contracts, routing schemas
│   │   ├── repositories/           # Read-only, write, pending_actions & audit_logs repos
│   │   └── tools/                  # InsightsToolkit & ExecutionToolkit
│   └── tests/                      # unit/, contract/, integration/, eval/
├── frontend/
│   ├── package.json                # React/Vite scripts & Playwright E2E
│   ├── src/                        # App.tsx, api/client.ts, ChatThread, ActionPreviewCard, ReferenceBadge
│   └── tests/e2e/web_ui.spec.ts    # Playwright end-to-end tests
├── docs/
│   ├── decisions/README.md         # ADRs (DEC-01..DEC-12)
│   ├── interview/                  # Architecture & QA walkthrough
│   ├── postman/                    # Postman collection for API testing
│   ├── reference/                  # Original assignment PDF
│   └── ai-usage.md                 # AI-assisted engineering & review log
└── specs/                          # GitHub Spec Kit v1.4.7 specs, plans, tasks & checklists
```

---

## Prerequisites

- **Python**: `>= 3.11` (developed/tested on Python 3.12)
- **uv** (recommended Python package/venv manager) or `pip`
- **Node.js**: `>= 18` and **npm**

---

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` if needed. **No API key is required** for local deterministic/offline mode:

| Variable | Default | Description |
|---|---|---|
| `GEMINI_API_KEY` | *(unset)* | Optional. Enables live Gemini intent classification & multilingual phrasing; falls back to deterministic English routing if unset or unavailable. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model ID used when `GEMINI_API_KEY` is set. |
| `DB_PATH` | `data/store_copilot.db` | SQLite database path (relative to working directory; `backend/data/store_copilot.db` when run from `backend/`). Auto-created and seeded on first startup. |
| `REFERENCE_DATE` | `2026-12-04` | Pinned operating date ("today") for deterministic insight & priority calculations (`CL-08`). |
| `STORE_TZ` | `Asia/Kolkata` | Store IANA timezone. |
| `AUTH_SECRET` | *(random per process)* | Optional HMAC-SHA256 signing key for bearer tokens. |
| `RATE_LIMIT_PER_MINUTE` | `120` | Per-actor sliding-window rate limit on chat/action routes (`429`). |
| `LOG_LEVEL` | `INFO` | Terminal summary log level. |
| `LOG_FILE` | `logs/store_copilot.jsonl` | Rotating JSONL trace log path (`none` or `off` to disable). |
| `LOG_FILE_LEVEL` | `DEBUG` | JSONL file log level. |
| `LOG_INCLUDE_TEXT` | `false` | Whether to include truncated message previews in logs (`false` by default). |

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

---

## Running Locally

Start the backend API first (port `8000`, auto-seeds `backend/data/store_copilot.db` on first startup):
```bash
cd backend
PYTHONPATH=src .venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the frontend dev server (port `5173`, proxies `/api` to `127.0.0.1:8000`):
```bash
cd frontend
npm run dev
```

Open **http://127.0.0.1:5173** in your browser. The UI automatically acquires a local demo bearer token via `POST /api/auth/login` (`MGR-001` / `STORE-001`)—no manual login screen is required.

---

## Validation & Tests

All unit, contract, integration, build, and E2E tests run **100% offline** using `:memory:` or isolated temporary SQLite databases and mocked LLM clients:

```bash
# Backend lint
backend/.venv/bin/ruff check backend/src backend/tests

# Backend test suite (offline, zero network calls)
cd backend && .venv/bin/pytest

# Frontend TypeScript check & Vite build
cd frontend && npm run build

# Frontend Playwright E2E suite (4 tests, uses /tmp/smc_e2e.db)
cd frontend && npm run test:e2e
```

**Opt-In Live Gemini Evaluation (`TS-048`, requires network & `GEMINI_API_KEY`):**
```bash
GEMINI_API_KEY=<your-key> PYTHONPATH=backend/src backend/.venv/bin/python backend/tests/eval/run_live_eval.py --live
```

---

## Demo Walkthrough

1. **Insights Query (`ACT-05`)**: Ask `Which products are out of stock or below reorder level?`
2. **Follow-Up Context (`CL-16`)**: Ask `Which of those has the lowest stock?` (`SKU-001` is uniquely resolved; ambiguous multi-item references or tied lowest stock prompt for clarification).
3. **Execution Preview (`ACT-11`)**: Ask `Assign replenishment to Ravi`. The Execution Agent resolves `SKU-001` and `STF-001`, computes `60` units from `target_stock_level`, and renders an **Action Preview** card without mutating business data.
4. **Approve & Verify**: Click **Approve** to persist the task and receive its `TSK-...` Reference ID (retrievable via `GET /api/records/{ref_id}` and visible in `GET /api/audit` with a bearer token).
5. **Reject (Safe Non-Mutation)**: Request another action (e.g., `replenish SKU-002 8`) and click **Reject**—status transitions to `rejected`, no Reference ID is issued, and operational tables remain unchanged.

---

## Spec-Driven Development

This project was built using **GitHub Spec Kit v1.4.7** and governed small-batch implementation ([AGENTS.md](AGENTS.md), [constitution.md](.specify/memory/constitution.md)):
`Constitution → Specify → Clarify → Architecture/Tech Pre-Approval → Plan → Checklist → Tasks → Analyze → Small-Batch Implement → Converge`.

- Feature 001 (Core 30 Activities): [spec.md](specs/001-store-manager-copilot/spec.md), [plan.md](specs/001-store-manager-copilot/plan.md), [api-and-tools.md](specs/001-store-manager-copilot/contracts/api-and-tools.md)
- Feature 002 (Hybrid Routing, Memory & Security): [spec.md](specs/002-intelligent-routing-memory-security/spec.md), [plan.md](specs/002-intelligent-routing-memory-security/plan.md), [tasks.md](specs/002-intelligent-routing-memory-security/tasks.md)
- ADRs (`DEC-01`–`DEC-12`): [docs/decisions/README.md](docs/decisions/README.md)
- Request Tracing & Logs: Terminal prints concise summaries with `X-Request-ID`; detailed stage timings, SSE `ttft_ms`, Gemini `usage_metadata`, and tracebacks are written to `backend/logs/store_copilot.jsonl`.
- API Collection: [docs/postman/Store_Manager_Copilot.postman_collection.json](docs/postman/Store_Manager_Copilot.postman_collection.json)
- Interview Prep: [docs/interview/architecture-and-qa.md](docs/interview/architecture-and-qa.md)
- AI Usage Evidence: [docs/ai-usage.md](docs/ai-usage.md)

---

## Security & Known Limitations

- **Local Simulation Only**: Uses fictional data in local SQLite (`STORE-001`, `WH-002`) with mock POS/ERP/HR/notification tools; not connected to any live external systems.
- **Local Demo Authentication**: `POST /api/auth/login` issues HMAC-SHA256 bearer tokens for the single-store manager (`MGR-001` / `STORE-001`) without password/OIDC/multi-store RBAC (`DEC-06`); not intended for multi-tenant production use without an identity provider.
- **SQLite Single-Process Concurrency**: Thread-safe within a single Uvicorn worker (`LockedConnection` + `BEGIN IMMEDIATE` + `503` on lock contention), but multi-process/horizontally scaled deployments are not supported (`DEC-07`).
- **Prompt-Injection & Approval Safety**: `security_guard.py` blocks overt injection/exfiltration/store-bypass attempts and logs metadata only (`CL-20`), while server-side validation and explicit UI `/approve` remain the authoritative security boundary.
- **Reduced Offline Multilingual Capability (`CL-19`, `FR-057`)**: When `GEMINI_API_KEY` is unset or Gemini fails/times out, deterministic offline fallback supports English `ACT-01`–`ACT-30` and asks managers to rephrase unrecognized Hindi/Marathi/mixed queries in English.
- **Numeric Placeholder Guard (`FR-056`)**: `[[NUM_k]]` placeholder protection preserves exact numeric values in translated insights, though semantic phrasing quality still depends on constrained templates and live Gemini output (`SC-009b`).
- **Single-Intent Routing (`FR-031`, `FR-043`)**: Compound multi-activity messages ask the manager to select one activity at a time.
