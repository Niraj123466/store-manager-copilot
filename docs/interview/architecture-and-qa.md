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
   - Runs a unified `_prepare_turn()` pipeline for both `handle_message()` and `handle_message_stream()` (`FR-045`): deterministic security pre-guards (`security_guard.py`), two-layer hybrid memory (`memory.py`: 10 recent turns + up to 15 DB-validated records across 50 assistant turns within 24h TTL), read-only `classify_intent()` (`5s` total / `3s` attempt budget, `CL-17`) with deterministic fallback, and deterministic `STORE-001` entity resolution (`entity_resolver.py`, `CL-16`).
   - Routes read-only queries to `InsightsAgent` and validated operational requests to `ExecutionAgent`.
3. **InsightsAgent (`backend/src/agents/insights_agent.py`)**:
   - Calls `InsightsToolkit` backed by `ReadOnlyStoreRepository` (enforces `store_id == STORE-001`) and deterministic `calculators/insights.py` functions.
   - Python retains full control over computed facts, comparison direction, trend classifications, rankings, and conclusions. Numeric facts and ISO dates are protected as `[[NUM_k]]` placeholders before optional multilingual phrasing (`en`, `hi`, `mr`, `en-hi`, `en-mr`), validated against missing, duplicated, altered, or unexpected numbers (`FR-056`), reinserted deterministically, and fallen back to the verified deterministic `summary` on any mismatch or LLM failure.
   - Never mutates operational tables and never returns an `ActionPreview`.
4. **ExecutionAgent (`backend/src/agents/execution_agent.py`)**:
   - Validates inputs via Pydantic contracts (`models/contracts.py`) and `nl_action_parser.py` (rejecting negative/zero/oversized quantities and non-existent IDs upfront) and checks store boundaries (only `STORE-001`, plus `WH-002 -> STORE-001` for transfers).
   - Persists a `PendingAction` (`status='pending'`) and returns an `ActionPreviewDTO`.
   - **Runtime Approval Gate**: Only authenticated `POST /api/actions/{action_id}/approve` by the owning actor executes the tool. `PendingActionRepository.claim_for_execution` runs an atomic `BEGIN IMMEDIATE` transition `pending -> approved` under `LockedConnection`.
   - Terminal states (`executed`, `rejected`, `failed`) are idempotent on repeat calls. An interrupted `approved` action returns `409 Conflict` (`PLAN-01`) to prevent duplicate side effects.
   - `POST /api/actions/{action_id}/reject` transitions `pending -> rejected` without mutating business tables.
5. **Audit Trail (`AuditRepository`) & Dual-Channel Request Observability (`DEC-12`)**:
   - Append-only `audit_logs` records every preview, approval/rejection, tool call, and failure with secret redaction.
   - `observability.py` propagates per-request `X-Request-ID` (`ContextVar` + thread-safe `RequestTrace`) across sync/SSE routes and emits concise terminal request summaries plus detailed rotating JSONL logs (`logs/store_copilot.jsonl`) with per-stage latencies (`classify_ms`, `memory_load_ms`, `security_guard_ms`, `insight_tool_ms`, `llm_generate_ms`, `execution_ms`), SSE `ttft_ms`, Gemini token usage, and `CL-20`/credential redaction.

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
  - *Answer*: `LLMClient` defaults to `DeterministicFallbackLLMClient` when `GEMINI_API_KEY` is unset, structured intent classification (`IntentClassification`) is tested with mocked structured outputs and forced timeout/429/5xx/malformed-JSON doubles, and all 30 activities have deterministic Python calculators and Pydantic-validated tools tested by `pytest` and Playwright. Live Gemini accuracy is measured separately via an explicit `--live` evaluation runner (`backend/tests/eval/run_live_eval.py`).
- **Q: Why is LLM prompt-injection detection not your primary security boundary?**
  - *Answer*: Model classification is only a supplementary signal (`FR-053`). Security is enforced deterministically in Python: the classifier has zero tools or SQL access, `security_guard.py` blocks overt overrides/exfiltrations/chat-approvals, malformed-JSON fallbacks still pass through `STORE-001` validation, `PendingAction` requires explicit UI `/approve`, and security audit logs store metadata only without raw prompt text (`CL-20`).

## 6. Verification Evidence
- Backend: `pytest` — **153 passed** (`0` failed, `0` skipped) across unit, contract, auth/ownership, SQLite concurrency, hybrid memory, entity resolution, security/placeholder guards, observability (`DEC-12`), 30-activity integration, and offline routing evaluation suites; `ruff check` passes cleanly.
- Live Gemini evaluation (`backend/tests/eval/run_live_eval.py --live --delay 4.0`, `gemini-3.5-flash-lite`): **35/37 (94.6%)** overall accuracy, **0** Insight/Execution confusions, **1253.7 ms** mean latency.
- Frontend: `npm run build` (`tsc -b && vite build`) and Playwright E2E (`frontend/tests/e2e/web_ui.spec.ts` — **3 passed**).

