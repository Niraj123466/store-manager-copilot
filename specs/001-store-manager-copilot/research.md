# Research & Technology Decisions: Store Manager Copilot

**Feature**: `001-store-manager-copilot` | **Date**: 2026-12-04  
**Status**: Approved in Phase 4 (`DEC-01`–`DEC-05`)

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

