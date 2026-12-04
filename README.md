# Store Manager Copilot

AI-assisted retail store operations copilot supporting **30 mandatory activities** (`ACT-01`–`ACT-30`) with deterministic analytics, strict store-boundary enforcement (`STORE-001`, secondary `WH-002`), and a mandatory **preview → approve/reject** execution gate.

## Architecture Overview

- **Backend (`backend/`)**: Python 3.12, FastAPI, Pydantic v2, SQLite (`backend/src/db/schema.sql`), `google-genai` (`GeminiLLMClient` with `DeterministicFallbackLLMClient` when `GEMINI_API_KEY` is unset).
- **Frontend (`frontend/`)**: React 18, Vite, TypeScript (`frontend/src/App.tsx`).
- **Agents & Tools (`backend/src/agents/`, `backend/src/tools/`)**:
  - `Coordinator`: Routes between `InsightsAgent` and `ExecutionAgent` and preserves `conversation_turns` for follow-up queries.
  - `InsightsAgent`: Read-only deterministic KPIs and operational insights (`ACT-01`–`ACT-10`).
  - `ExecutionAgent`: Preview-first, approval-gated operational writes (`ACT-11`–`ACT-30`) with `BEGIN IMMEDIATE` atomic claim, idempotent terminal states, and append-only `audit_logs`.

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` if needed. No API key is required for local deterministic/offline mode (`GEMINI_API_KEY` is optional).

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

