# AI Usage Evidence & Engineering Review Log

**Project:** Store Manager Copilot  
**Methodology:** GitHub Spec Kit v1.4.7 + Governed Small-Batch Implementation (`AGENTS.md`)

---

## 1. Workflow & Prompts Used
1. **Governance & Specification (`/speckit-constitution`, `/speckit-specify`, `/speckit-clarify`)**
   - Broke the 30 assignment activities into `FR-001`–`FR-041`, `NFR-001`, and `SC-001`–`SC-007`.
   - Resolved 14 ambiguities (`CL-01`–`CL-14`) with the Technical Owner before planning (store scope `STORE-001` / `WH-002`, `reference_date = 2026-12-04`, `action_id` idempotency, `Pending Approval` statuses).
2. **Architecture, Planning & Task Breakdown (`/speckit-plan`, `/speckit-checklist`, `/speckit-tasks`, `/speckit-analyze`)**
   - Pre-approved technology stack (`DEC-01`–`DEC-05`): Python 3.12 + FastAPI + Pydantic v2, explicit multi-agent orchestration + Gemini API (`DeterministicFallbackLLMClient` offline fallback), SQLite, React + Vite + TypeScript, `pytest` + `@playwright/test`.
   - Generated `T001`–`T037` and executed in 8 reviewable batches (`Batch 1`–`Batch 8`), stopping after each batch for Technical Owner review and test verification.
3. **Convergence & Post-Review Refinements (`/speckit-converge`)**
   - Verified 100% alignment between `spec.md`, `plan.md`, `tasks.md`, and code.
4. **Feature 002 — Intelligent Routing, Hybrid Memory & Security Upgrade (`002-intelligent-routing-memory-security`)**
   - Extended requirements `FR-042`–`FR-057`, `NFR-002`–`NFR-006`, `SC-008`–`SC-015`, `TS-001`–`TS-048`, and resolved `CL-15`–`CL-20` + `DEC-08`–`DEC-11`.
   - Verified `google-genai 3.7.0` SDK behavior (`HttpOptions.timeout` in milliseconds; `HttpRetryOptions(attempts=1)` to disable SDK retries and enforce the `5s` total / `3s` attempt budget in Python).
   - Delivered in 6 reviewed batches (`T038`–`T062`) covering closed `IntentClassification` (`models/routing.py`), `HybridMemoryStore` (`memory.py`), `DeterministicEntityResolver` (`entity_resolver.py`), `security_guard.py` (`CL-20` metadata-only audit), `InsightsAgent` `[[NUM_k]]` placeholder protection (`FR-056`), unified sync/stream `Coordinator` routing (`FR-045`), and separated offline/live evaluation (`backend/tests/eval/`).

---

## 2. Reviews, Bugs Caught & Fixes Applied
1. **Atomic Approval & Interrupted Execution (`PLAN-01`)**:
   - *Review finding*: Concurrent or interrupted `/approve` requests could cause duplicate writes if auto-retried.
   - *Fix*: Implemented SQLite `BEGIN IMMEDIATE` `pending -> approved` claim in `PendingActionRepository.claim_for_execution`; terminal states (`executed`, `rejected`, `failed`) replay idempotently, while interrupted `approved` returns `409 Conflict`.
2. **Roster Change Status (`PLAN-02`)**:
   - *Review finding*: `FR-024` (`create_roster_change_request`) must not directly mutate `shift_assignments`.
   - *Fix*: Persisted as an operational request in `Pending Approval` status.
3. **Gemini Model Deprecation (`404 NOT_FOUND`)**:
   - *Issue*: `models/gemini-2.5-flash` returned `404` for new API keys.
   - *Fix*: Updated default model in `config.py`, `llm_client.py`, and `.env.example` to `gemini-3.5-flash-lite`.
4. **UI Formatting & Streaming**:
   - *Issue*: Gemini Markdown bullets (`* **...**`) rendered as raw asterisks and responses blocked until completion.
   - *Fix*: Added `POST /api/chat/stream` (SSE `chunk` + `done` events), `sendChatMessageStream` in `frontend/src/api/client.ts`, and safe React Markdown list/bold/code rendering in `ChatThread.tsx`.
5. **Natural-Language Chat Routing for `ACT-11`–`ACT-30`**:
   - *Issue*: Initial chat parser only handled `replenish` (`ACT-11`).
   - *Fix*: Added `nl_action_parser.py` covering all 20 execution activities (`11–30`) and `ACT-05 -> ACT-11` staff-name follow-ups (e.g., `"Assign replenishment to Ravi"`).

---

## 3. Post-Implementation Security & Reliability Audit Remediations
1. **Single-Process SQLite Thread-Safety & Concurrency (`AUD-01`, `DEC-07`)**:
   - *Finding*: Sharing a single `sqlite3.Connection` across FastAPI worker threads caused `OperationalError` HTTP 500s under concurrent load and 20-way `/approve` races.
   - *Fix*: Added `LockedConnection` + `LockedCursor` (`threading.RLock`) for single-process synchronization, `PRAGMA busy_timeout = 5000`, `immediate_transaction()` across all writes, `lifespan` connection close, and HTTP `503` on `sqlite3.OperationalError`. Verified by `backend/tests/integration/test_sqlite_concurrency.py` (including `test_twenty_concurrent_approvals_single_execution`).
2. **Bearer-Token Auth & Session/Action Ownership (`AUD-02`, `DEC-06`)**:
   - *Finding*: Unauthenticated endpoints allowed cross-session `session_id` hijacking and unauthorized `/approve`, `/reject`, `/records`, and `/audit` access.
   - *Fix*: Added HMAC-SHA256 bearer tokens (`backend/src/auth.py`), `POST /api/auth/login`, `session_owners` binding, `actor_id` checks on `/approve` & `/reject`, and `auth_rejected` audit logging on `403`. Verified by `backend/tests/integration/test_auth_and_ownership.py`.
3. **`ACT-13` Stock Transfer & NL Parser Validation (`BL-01`–`BL-03`)**:
   - *Finding*: `nl_action_parser.py` emitted `create_transfer_request` instead of `create_stock_transfer_request`, stripped negative signs, and deferred invalid ID checks.
   - *Fix*: Aligned `ACT-13` to `create_stock_transfer_request`, added `from`/`to` location parsing, rejected negative/zero/oversized (`>100,000`) quantities, and validated SKUs/deliveries/transactions/tasks upfront (`test_execution_inventory.py`).
4. **LLM Resilience, Prompt Separation & API Hardening (`AUD-03`–`AUD-06`)**:
   - *Fix*: Added deterministic summary fallback on LLM failure (`insights_agent.py`), `system_instruction` separation (`llm_client.py`), `/api/audit` pagination (`limit`/`offset`), per-actor sliding-window rate limiting (`RATE_LIMIT_PER_MINUTE`, `429`), and strict `ChatRequest` validation (`extra="forbid"`, non-blank `message`).
5. **Deferred Production Capabilities (Not Implemented in v1)**:
   - Multi-user / multi-store OIDC/SSO authentication and fine-grained RBAC (v1 uses single-manager `MGR-001` / `STORE-001` demo identity).
   - Multi-process / horizontally scaled database (PostgreSQL + Alembic migrations) and centralized observability (structured JSON logs, OpenTelemetry).
   - Single-turn compound-query splitting/merging (v1 supports single-intent routing per turn + `FR-033` multi-turn follow-ups).

