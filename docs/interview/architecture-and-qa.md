# Interview Preparation & Architecture Walkthrough

**Project:** Store Manager Copilot

---

## 1. Business Problem & Scope
Retail store managers spend significant time querying fragmented POS, inventory, delivery, return, and staffing data, then manually creating follow-up tasks, requisitions, and escalations. Store Manager Copilot unifies **30 operational activities**:
- **Activities 01–10**: Read-only analytical insights (sales vs target, 7-day trends, top/bottom products, basket metrics, stockouts, overstock, overdue deliveries, return anomalies, understaffed shifts, daily priorities).
- **Activities 11–30**: Write/operational actions (replenishment, purchase requisitions, transfers, cycle counts, markdowns, discrepancies, promotions, supplier follow-ups, complaints, refunds, roster changes, shift checklists, maintenance, safety incidents, area manager summaries, task updates/rescheduling).

## 2. Architecture & Execution Flow
1. **Frontend (`frontend/`)**: React + Vite + TypeScript chat UI bootstraps a bearer token via `POST /api/auth/login` (`client.ts`) and sends authenticated `POST /api/chat/stream` requests with `session_id` and `message`.
2. **Coordinator (`backend/src/agents/coordinator.py`)**:
   - Enforces `session_owners` binding so one actor cannot hijack another actor's `session_id` (`403`).
   - Persists the user turn in `conversation_turns`.
   - Resolves follow-up context (e.g., `"Which of those has the lowest stock?"` after `ACT-05`).
   - Routes read-only queries to `InsightsAgent` and write requests to `ExecutionAgent`.
3. **InsightsAgent (`backend/src/agents/insights_agent.py`)**:
   - Calls `InsightsToolkit` backed by `ReadOnlyStoreRepository` (enforces `store_id == STORE-001`) and deterministic `calculators/insights.py` functions.
   - Passes `system_prompt` separately via `GenerateContentConfig(system_instruction=...)` to phrase explanations of already-computed numbers (routing and parameter extraction never use the LLM), and falls back to the verified deterministic `summary` if the LLM raises or times out.
   - Never mutates operational tables and never returns an `ActionPreview`.
4. **ExecutionAgent (`backend/src/agents/execution_agent.py`)**:
   - Validates inputs via Pydantic contracts (`models/contracts.py`) and `nl_action_parser.py` (rejecting negative/zero/oversized quantities and non-existent IDs upfront) and checks store boundaries (only `STORE-001`, plus `WH-002 -> STORE-001` for transfers).
   - Persists a `PendingAction` (`status='pending'`) and returns an `ActionPreviewDTO`.
   - **Runtime Approval Gate**: Only authenticated `POST /api/actions/{action_id}/approve` by the owning actor executes the tool. `PendingActionRepository.claim_for_execution` runs an atomic `BEGIN IMMEDIATE` transition `pending -> approved` under `LockedConnection`.
   - Terminal states (`executed`, `rejected`, `failed`) are idempotent on repeat calls. An interrupted `approved` action returns `409 Conflict` (`PLAN-01`) to prevent duplicate side effects.
   - `POST /api/actions/{action_id}/reject` transitions `pending -> rejected` without mutating business tables.
5. **Audit Trail (`AuditRepository`)**:
   - Append-only `audit_logs` records every preview, approval/rejection, tool call, and failure with secret redaction.

## 3. Key Trade-offs & Design Choices
- **Explicit Orchestration vs Agent Framework**: Easy to audit, zero hidden loops, deterministic offline testing without `GEMINI_API_KEY`.
- **SQLite `BEGIN IMMEDIATE` Claim vs Optimistic Locking**: Guarantees single execution under concurrent `/approve` requests in a local SQLite deployment.
- **Deterministic Calculators**: All numeric KPIs (net sales, basket value, weighted return rate, reorder gaps) are computed in Python, never hallucinated by an LLM.

## 4. Edge Cases & Failure Handling
- **Missing required inputs** (e.g., missing quantity when `target_stock_level` is null): `ExecutionAgent` prompts the manager instead of guessing (`CL-11`).
- **Invalid IDs / cross-store / cross-actor access**: Fail closed with `401`/`403`/`404` and zero operational mutations; rate-limited chat/action floods return `429`; SQLite lock contention returns `503`.
- **LLM outage / stream interruption**: `InsightsAgent` falls back to the verified deterministic summary instead of returning `500` or an empty SSE stream.
- **Duplicate approval / rejection**: Idempotent return of existing terminal result (`executed`, `rejected`, `failed`).
- **Atomic discrepancy logging (`ACT-21`)**: Inserts `goods_receipt_discrepancies` and updates `deliveries.status = 'Discrepancy Reported'` in one SQLite transaction.

## 5. Likely Technical Interview Questions & Spoken Answers
- **Q: How do you prevent an LLM from accidentally mutating store data?**
  - *Answer*: Two layers: `InsightsAgent` only has read-only tools, and `ExecutionAgent` only creates `pending_actions` previews during chat. Actual database writes only happen inside `POST /api/actions/{action_id}/approve` after an atomic `pending -> approved` claim.
- **Q: How do you handle concurrent or duplicate approve clicks?**
  - *Answer*: `claim_for_execution` uses `BEGIN IMMEDIATE` in SQLite. The first caller transitions `pending -> approved` and executes; a second caller either receives the persisted terminal `executed`/`failed` result idempotently or `409 Conflict` if execution is still in-flight.
- **Q: How do you test LLM-backed flows deterministically in CI?**
  - *Answer*: `LLMClient` defaults to `DeterministicFallbackLLMClient` when `GEMINI_API_KEY` is unset, and all 30 activities have deterministic Python calculators and Pydantic-validated tools tested by `pytest` and Playwright.

## 6. Verification Evidence
- Backend: `pytest` — **71 passed** across unit, contract, auth/ownership, SQLite concurrency, and 30-activity integration suites; `ruff check` passes cleanly.
- Frontend: `npm run build` (`tsc -b && vite build`) and Playwright E2E (`frontend/tests/e2e/web_ui.spec.ts` — **3 passed**).

