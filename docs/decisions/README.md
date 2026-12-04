# Architecture Decision Records (ADRs)

**Project:** Store Manager Copilot  
**Status:** Approved & Implemented

---

## DEC-01: Backend Language & Web Framework — Python 3.11+ & FastAPI + Pydantic v2

- **Date:** 2026-12-04
- **Context & Requirements:** Need a typed REST API (`FR-039`), deterministic business calculators (`FR-001`–`FR-010`), and strict Pydantic contract validation (`FR-035`, `FR-036`) for all 30 activities.
- **Alternatives Considered:** (A) Python 3.11+ + FastAPI + Pydantic v2; (B) Node.js + Express/Fastify + Zod.
- **Advantages / Disadvantages:** FastAPI + Pydantic v2 gives native JSON Schema validation, clean OpenAPI generation, and seamless `pytest` integration. Node/TS shares types with React but would duplicate Python's data/test ergonomics.
- **Selected Approach & Rationale:** Python 3.12 + FastAPI + Pydantic v2 (`backend/pyproject.toml`).
- **Reversibility:** Moderate (API contract is decoupled via REST).
- **Verification:** `backend/tests/contract/test_contracts_and_auth.py` and `backend/tests/unit/test_foundation.py`.
- **Status:** APPROVED

---

## DEC-02: Agent Orchestration & Model Provider — Explicit Coordinator/Insights/Execution + Gemini API (with Deterministic Fallback)

- **Date:** 2026-12-04
- **Context & Requirements:** Need clear routing between read-only insights (`InsightsAgent`) and approval-gated writes (`ExecutionAgent`), plus offline deterministic testability (`FR-031`–`FR-038`).
- **Alternatives Considered:** (A) Explicit Python orchestration (`Coordinator`, `InsightsAgent`, `ExecutionAgent`) + `google-genai` (`GEMINI_API_KEY` env var) + `DeterministicFallbackLLMClient`; (B) Heavyweight multi-agent framework (LangGraph/CrewAI).
- **Advantages / Disadvantages:** Explicit orchestration avoids opaque framework magic, keeps tool dispatch auditable, and allows zero-network `pytest` and Playwright runs without hardcoded secrets.
- **Selected Approach & Rationale:** Explicit orchestration in `backend/src/agents/` with `GeminiLLMClient` / `DeterministicFallbackLLMClient`.
- **Verification:** `backend/tests/unit/test_foundation.py::test_llm_client_fallback_without_api_key` and `backend/tests/integration/test_insights_activities.py`.
- **Status:** APPROVED

---

## DEC-03: Persistence & Simulation Boundary — Local SQLite

- **Date:** 2026-12-04
- **Context & Requirements:** Persist all operational records, pending actions, and append-only audit logs locally without connecting to external POS/ERP/HR/notification systems (`AGENTS.md` §10).
- **Alternatives Considered:** (A) SQLite (`backend/src/db/schema.sql`); (B) PostgreSQL; (C) In-memory dicts.
- **Advantages / Disadvantages:** SQLite provides ACID transactions (critical for atomic `claim_for_execution` and `GoodsReceiptDiscrepancy` writes) with zero external server setup.
- **Selected Approach & Rationale:** Local SQLite with `BEGIN IMMEDIATE` atomic claim semantics.
- **Verification:** `backend/tests/unit/test_foundation.py::test_pending_action_atomic_claim_and_idempotency` and `test_act_21_goods_receipt_discrepancy_atomic_and_integrity`.
- **Status:** APPROVED

---

## DEC-04: Frontend Stack — React + Vite + TypeScript

- **Date:** 2026-12-04
- **Context & Requirements:** Provide a lightweight web chat UI (`FR-039`) with explicit `ActionPreviewCard` (`Approve` / `Reject`) and reference ID display.
- **Alternatives Considered:** (A) React + Vite + TypeScript; (B) Server-rendered Jinja templates.
- **Selected Approach & Rationale:** React + Vite + TypeScript in `frontend/` proxying `/api` to FastAPI.
- **Verification:** `npm run build` (`tsc -b && vite build`) and Playwright E2E suite.
- **Status:** APPROVED

---

## DEC-05: Verification Strategy — `pytest` + `@playwright/test`

- **Date:** 2026-12-04
- **Context & Requirements:** Mandatory unit, contract, integration, and browser E2E verification (`AGENTS.md` §8).
- **Selected Approach & Rationale:** `pytest` + `httpx` in `backend/tests/` and TypeScript `@playwright/test` in `frontend/tests/e2e/web_ui.spec.ts`.
- **Status:** APPROVED

---

## PLAN-01 & PLAN-02: Interrupted Approval Recovery & Roster Change Status

- **PLAN-01:** If execution is interrupted after `approved` atomic claim and remains in `approved`, repeat `/approve` returns `409 Conflict` rather than auto-re-executing, preventing duplicate writes. Managers submit a new `action_id` if retry is needed.
- **PLAN-02:** `create_roster_change_request` (`FR-024`) persists an operational request with status `Pending Approval` without directly mutating `shift_assignments`.
- **Status:** APPROVED

