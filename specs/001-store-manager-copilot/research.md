# Research & Technology Decisions: Store Manager Copilot

**Feature**: `001-store-manager-copilot` | **Date**: 2026-12-04  
**Status**: Approved (`DEC-01`–`DEC-07`, `PLAN-01`–`PLAN-02`)

## `DEC-01`: Backend Language & API Framework
- **Decision**: Python 3.11+ with FastAPI and Pydantic v2.
- **Rationale**: Pydantic v2 enforces strict structured tool input/output contracts (`FR-040`), Python's `datetime`/`zoneinfo`/`Decimal` support deterministic calendar and financial math (`FR-038`), and FastAPI provides clean OpenAPI contracts and `TestClient` integration.
- **Alternatives Considered**: TypeScript (Node.js + Express/Fastify + Zod) — rejected to keep numerical/data logic and `pytest` testing in one ecosystem.

## `DEC-02`: Agent Orchestration & Model Provider
- **Decision**: Explicit Python orchestration (`Coordinator`, `InsightsAgent`, `ExecutionAgent`) with Google Gemini API (`google-genai`) via `GEMINI_API_KEY` environment variable, plus an injectable test-double router for deterministic automated tests.
- **Rationale**: Explicit state/routing code makes read-only tool isolation (`FR-032`), missing-input collection (`FR-011`), preview/approval pausing (`FR-033`, `CL-12`), and audit logging (`FR-035`) 100% transparent and interview-defensible without framework magic.
- **Alternatives Considered**: LangGraph / CrewAI / AutoGen — deferred/rejected to avoid unnecessary abstraction overhead for a 3-role deterministic workflow.

## `DEC-03`: Local Persistence & Mock Systems Storage
- **Decision**: SQLite (`sqlite3`, local file, WAL mode, `PRAGMA foreign_keys = ON`).
- **Rationale**: Zero external server setup, full ACID transactions (`CL-13` atomic discrepancy + delivery status update), foreign-key integrity (`Constitution V`), and unique constraints on `action_id` (`CL-07` idempotency).
- **Alternatives Considered**: PostgreSQL (adds Docker/service setup overhead); JSON/CSV files (lacks atomic transactions and concurrent write safety).

## `DEC-04`: Web Chat UI
- **Decision**: React + Vite + TypeScript single-page chat application.
- **Rationale**: Cleanly renders conversational turns, inline `ActionPreviewCard` with explicit Approve/Reject buttons (`FR-039`), active `reference_date` banner (`CL-08`), and returned `ref_id` status badges, while supporting Playwright E2E tests.
- **Alternatives Considered**: Streamlit (awkward for stateful inline approve/reject cards); plain HTML/HTMX (less structured component typing).

## `DEC-05`: Testing & Verification Stack
- **Decision**: `pytest` (unit, contract, integration across all 30 activities and edge cases) + `Playwright` (browser E2E for insight-to-action-to-retrieval flows).
- **Rationale**: Matches FastAPI/Python backend and React frontend, providing fast deterministic backend verification and real browser UI verification.
- **Alternatives Considered**: `pytest` alone (would leave `FR-039` UI controls untested in a real browser).

## `DEC-06`: Local Bearer Token Authentication & Session/Action Ownership
- **Decision**: Standard-library HMAC-SHA256 signed bearer tokens (`backend/src/auth.py`) issued via `POST /api/auth/login` (`MGR-001` / `STORE-001`), with `session_owners` and `pending_actions.actor_id` ownership checks (`401`/`403`) and `auth_rejected` audit logging.
- **Rationale**: Prevents unauthenticated API access and cross-session/cross-actor hijacking without adding third-party JWT dependencies or a login screen.
- **Alternatives Considered**: `HttpOnly` session cookies + CSRF tokens; static `X-API-Key`.

## `DEC-07`: Single-Process Thread-Safe SQLite Synchronization & Lock Handling
- **Decision**: `LockedConnection` + `LockedCursor` (`threading.RLock`) in `backend/src/db/connection.py` synchronizing access to the shared SQLite connection within the single application process, combined with `PRAGMA busy_timeout = 5000`, `immediate_transaction()` on writes, FastAPI `lifespan` connection close, and an HTTP `503` handler on `sqlite3.OperationalError`.
- **Rationale**: Improves single-process SQLite concurrency handling by synchronizing shared-connection access across FastAPI worker threads. The implementation prevents handled SQLite operational errors from surfacing as unhandled HTTP 500 responses and returns HTTP 503 when the database cannot complete an operation. `busy_timeout` improves resilience to external database locks. Multi-process or horizontally scaled SQLite deployments remain unsupported by this design; PostgreSQL is deferred.
- **Alternatives Considered**: Per-request connection factories across all repositories/agents.

## `PLAN-01`: Interrupted Approval Recovery
- **Decision**: If execution is interrupted after `pending -> approved` claim and remains `approved`, repeat `/approve` returns `409 Conflict` rather than auto-re-executing.
- **Rationale**: Prevents duplicate writes; managers submit a new `action_id` if retry is needed.

## `PLAN-02`: Roster Change Request Semantics (`FR-024`)
- **Decision**: `create_roster_change_request` persists an operational request in `Pending Approval` status without directly mutating `shift_assignments`.
- **Rationale**: Matches submission-only semantics (`CL-12`).

