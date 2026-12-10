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

---

## DEC-06: Local Bearer Token Authentication & Session/Action Ownership

- **Date:** 2026-12-05
- **Context & Requirements:** Unauthenticated API access allowed cross-session `session_id` hijacking and unauthorized `/approve`, `/reject`, `/records`, and `/audit` calls (`AUD-02`).
- **Alternatives Considered:** (A) Standard-library HMAC-SHA256 signed bearer tokens (`backend/src/auth.py`) with `POST /api/auth/login` + `session_owners` + `actor_id` checks; (B) `HttpOnly` session cookies + CSRF tokens; (C) Static `X-API-Key`.
- **Selected Approach & Rationale:** Option A (`AuthActor` via `Depends(get_current_actor)`), binding `session_owners` and `pending_actions` to `(store_id, actor_id)` with zero extra third-party dependencies.
- **Verification:** `backend/tests/integration/test_auth_and_ownership.py`.
- **Status:** APPROVED & IMPLEMENTED

---

## DEC-07: Thread-Safe SQLite Synchronization & Lock Handling

- **Date:** 2026-12-05
- **Context & Requirements:** Sharing a raw `sqlite3.Connection` across FastAPI AnyIO worker threads caused `OperationalError` 500s and interleaved cursor reads under concurrent requests (`AUD-01`).
- **Alternatives Considered:** (A) `LockedConnection` + `LockedCursor` (`threading.RLock`) with `PRAGMA busy_timeout = 5000`, `immediate_transaction()` on all writes, `lifespan` connection close, and `503` handler on `sqlite3.OperationalError`; (B) Refactoring all repositories/agents for per-request connections (breaks `:memory:` test fixtures).
- **Selected Approach & Rationale:** Option A preserves existing `:memory:` test injection and `PLAN-01` semantics. Improves single-process SQLite concurrency handling by synchronizing shared-connection access across FastAPI worker threads. The implementation prevents handled SQLite operational errors from surfacing as unhandled HTTP 500 responses and returns HTTP 503 when the database cannot complete an operation. `busy_timeout` improves resilience to external database locks. Multi-process or horizontally scaled SQLite deployments remain unsupported by this design; PostgreSQL is deferred.
- **Verification:** `backend/tests/integration/test_sqlite_concurrency.py` (including 20-way concurrent `/approve` race).
- **Status:** APPROVED & IMPLEMENTED

---

## DEC-08: Hybrid Structured Intent Classification & Deterministic Fallback

- **Date:** 2026-12-07
- **Context & Requirements:** English keyword/regex routing failed on paraphrases, typos, retail shorthand, and Hindi/Marathi/mixed-language requests (`FR-042`–`FR-045`, `FR-055`, `NFR-002`, `NFR-003`, `CL-17`, `CL-19`).
- **Alternatives Considered:** (A) Read-only `google-genai` structured JSON classifier (`IntentClassification` with closed enums, strict per-activity parameters, `5.0s` total / `3.0s` per-attempt timeout, `HttpRetryOptions(attempts=1)` disabling SDK retries, max `1` Python transient retry when `>= 1.5s` remains) with deterministic English fallback (`_detect_insight_activity` + `parse_execution_intent`); (B) Heavyweight framework (LangGraph/CrewAI); (C) Regex-only multilingual dictionaries.
- **Selected Approach & Rationale:** Option A preserves `DEC-02` explicit orchestration, zero LLM execution/DB permissions, offline deterministic CI (`NFR-005`), and separated opt-in live evaluation (`NFR-006`).
- **Verification:** `backend/tests/unit/test_intent_classification.py`, `backend/tests/integration/test_hybrid_routing_and_security.py`, `backend/tests/eval/test_routing_eval.py`.
- **Status:** APPROVED & IMPLEMENTED

---

## DEC-09: Two-Layer Hybrid Conversational Memory Reusing `conversation_turns.metadata_json`

- **Date:** 2026-12-07
- **Context & Requirements:** Single-turn `LIMIT 1` assistant metadata lost prior entities after >= 3 unrelated turns (`FR-046`–`FR-048`, `CL-15`, `CL-18`).
- **Alternatives Considered:** (A) Reuse `conversation_turns` and `metadata_json` via `HybridMemoryStore` (recent 10 turns `<= 500` chars/turn + up to 15 DB-validated records from <= 50 earlier assistant turns, `24h` inactivity TTL, `6,000`-char context cap, user turns strictly untrusted); (B) New SQLite migration table or external vector DB / Redis.
- **Selected Approach & Rationale:** Option A requires zero schema migration, preserves `session_owners` isolation (`DEC-06`), and handles malformed historical metadata gracefully (`TS-035`).
- **Verification:** `backend/tests/unit/test_hybrid_memory.py`, `backend/tests/integration/test_hybrid_memory_and_resolution.py`.
- **Status:** APPROVED & IMPLEMENTED

---

## DEC-10: Dedicated Deterministic Entity-Resolution & Context-Grounded Action Lookup

- **Date:** 2026-12-07
- **Context & Requirements:** Candidate entities from Gemini or multi-turn memory must be deterministically verified against `STORE-001` before previewing (`FR-049`–`FR-052`, `CL-16`).
- **Alternatives Considered:** (A) Centralized `DeterministicEntityResolver` (`backend/src/agents/entity_resolver.py`) shared by Gemini and fallback paths, enforcing exact/none/multiple clarification, unified 5-rule `ACT-05` tie-breaking (`CL-16`), `CL-11` vs. `ACT-12` quantity validation, and session-context-only live action lookup; (B) Injecting raw DB catalogs into LLM prompts or duplicating lookups.
- **Selected Approach & Rationale:** Option A keeps raw DB tables out of prompts (`NFR-004`), prevents silent wrong-SKU guesses on multi-item `ACT-05` or tied lowest stock, and blocks guessing a global single pending action outside session context (`FR-052`).
- **Verification:** `backend/tests/unit/test_entity_resolver.py`, `backend/tests/integration/test_hybrid_memory_and_resolution.py`, `backend/tests/integration/test_chat_execution_routing.py`.
- **Status:** APPROVED & IMPLEMENTED

---

## DEC-11: Defense-in-Depth Prompt-Injection Guard & Numeric Placeholder Protection

- **Date:** 2026-12-07
- **Context & Requirements:** LLM routing and multilingual insight phrasing expand prompt-injection and numeric-mutation surfaces (`FR-053`–`FR-056`, `CL-20`, `NFR-004`).
- **Alternatives Considered:** (A) Multi-layer `security_guard.py` (XML-escaped untrusted delimiters, zero classifier tools/DB, deterministic pre/post-guards ensuring `prompt_injection`/`out_of_scope` never enter execution parser, metadata-only `CL-20` audit events without raw text or digests) + `InsightsAgent` constrained template phrasing with `[[NUM_k]]` placeholder protection, exact validation, deterministic reinsertion, and verified-summary fallback; (B) LLM-only detection without deterministic enforcement.
- **Selected Approach & Rationale:** Option A enforces security boundaries deterministically even when Gemini fails or emits malformed JSON (`TS-047`), while preserving Python authority over KPI facts, comparison direction, trends, rankings, and conclusions (`FR-056`).
- **Verification:** `backend/tests/unit/test_security_guard.py`, `backend/tests/unit/test_placeholder_guard.py`, `backend/tests/integration/test_hybrid_routing_and_security.py`.
- **Status:** APPROVED & IMPLEMENTED

---

## DEC-12: Dual-Channel Request Observability (Terminal Summaries + Rotating JSONL)

- **Date:** 2026-12-10
- **Context & Requirements:** Needed end-to-end request tracing, per-stage duration metrics (`classify_ms`, `memory_load_ms`, `security_guard_ms`, `insight_tool_ms`, `llm_generate_ms`, `execution_ms`), SSE streaming latency (`ttft_ms` + completion `total_ms`), and error/fallback diagnostics without polluting SQLite `audit_logs`, adding external runtime dependencies, or leaking secrets/`prompt_injection` payloads (`CL-20`, `NFR-001`, `NFR-004`).
- **Alternatives Considered:** (A) Zero-dependency Python stdlib `logging` + `contextvars` + dual handlers (`TerminalSummaryFormatter` on `stdout` + `RotatingFileHandler` `JsonLineFormatter` writing `logs/store_copilot.jsonl`); (B) `structlog` third-party library; (C) OpenTelemetry SDK + local collector/Jaeger.
- **Selected Approach & Rationale:** Option A avoids extra dependencies, attaches `request_id`/`session_id`/`actor_id` automatically across FastAPI sync threads, SSE generators, and existing `logging.getLogger(__name__)` calls, separates high-volume telemetry from SQLite business audit records, and strips credentials/CRLF/blocked injection payloads via `observability.py`.
- **Verification:** `backend/tests/unit/test_observability.py` (`X-Request-ID` propagation, SSE `ttft_ms`/`total_ms`, stage timings, secret + `CL-20` redaction).
- **Status:** APPROVED & IMPLEMENTED

