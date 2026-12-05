# Implementation Plan: Store Manager Copilot

**Branch**: `main` (Feature Directory: `specs/001-store-manager-copilot`) | **Date**: 2026-12-04 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/spec.md)

**Input**: Clarified feature specification from `specs/001-store-manager-copilot/spec.md` (`CL-01`–`CL-14` resolved) and Phase 4 pre-approved technology decisions (`DEC-01`–`DEC-05`).

## Summary

Build a single-store (`STORE-001`) Store Manager Copilot supporting all 30 mandatory supermarket management activities (10 read-only insight activities + 20 preview-and-approval execution activities) using explicit multi-agent orchestration (Coordinator, read-only Insights Agent, Execution Agent), deterministic Python calculators, structured Pydantic v2 tool contracts, SQLite transactional persistence with `action_id` idempotency and append-only audit logging, and a React/Vite/TypeScript web chat UI.

## Technical Context

**Language/Version**: Python 3.11+ (Backend); TypeScript / Node.js 20+ (Frontend) (`DEC-01`, `DEC-04`)  
**Primary Dependencies**: FastAPI, Pydantic v2, Google Gemini API (`google-genai` via `GEMINI_API_KEY` env var), React + Vite (`DEC-01`, `DEC-02`, `DEC-04`)  
**Storage**: SQLite (`sqlite3`, single local file with WAL mode, foreign keys enabled, and ACID transactions) (`DEC-03`)  
**Testing**: `pytest` (unit, contract, service, API, all 30 activities & edge cases) + `Playwright` (web UI E2E) (`DEC-05`)  
**Target Platform**: Local web application (FastAPI backend + Vite/React frontend)  
**Project Type**: Web application (`backend/` + `frontend/`)  
**Performance Goals**: Deterministic local insight queries `< 500ms` (excluding external LLM round-trip); atomic local SQLite persistence  
**Constraints**: All integrations simulated locally (`FR-037`); strict `STORE-001` authorization (`FR-034`, `WH-002` read/request only for `FR-013`); zero secrets in source/logs (`NFR-001`); configurable `reference_date` (`FR-038`)  
**Scale/Scope**: 1 primary store (`STORE-001`), 1 designated secondary location (`WH-002`), 15–30 SKUs, 14+ days POS history, 5–10 staff, all 30 activities (`SC-007`)

## Constitution Check

*GATE: Evaluated against [constitution.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/.specify/memory/constitution.md) Principles I–XI.*

| Principle | Compliance Strategy | Status |
| :--- | :--- | :--- |
| I. Specification-First | Plan derives strictly from approved `spec.md` (`CL-01`–`CL-14`) and `DEC-01`–`DEC-05`. | PASS |
| II. Complete Traceability | Every `FR-001`–`FR-041` and `NFR-001` maps to calculators/tools, API endpoints, and `pytest` cases. | PASS |
| III. Read-Only Insights vs. Execution | Insights Agent receives read-only tool registry only; Execution Agent receives write tools behind preview/approval gate; Coordinator routes only. | PASS |
| IV. Human Approval & Persistence | Pending actions persist as `pending`; only explicit `/approve` on a `pending` action (claimed atomically) invokes write tool, verifies record, and returns `ref_id` + status; `/reject` transitions `pending -> rejected` and leaves business tables untouched. | PASS |
| V. Store-Level Authorization & Integrity | Server-side session injects trusted `store_id == STORE-001` and `actor_id == MGR-001` (never overridable by browser or LLM arguments); `WH-002 -> STORE-001` allowed only for `FR-013` `TransferRequest`; SQLite FKs and quantity/delivery checks enforced. | PASS |
| VI. Deterministic Calculations | All `FR-001`–`FR-010` math runs in pure Python calculator functions using `CL-08`/`CL-09` rules; LLM never computes numbers or invents missing data. | PASS |
| VII. Auditability & Idempotency | Append-only `audit_logs` table + unique `action_id` constraint/lookup in `pending_actions` (`CL-07`). | PASS |
| VIII. Testing & Verification | Mandatory `pytest` suite covering all 30 activities + all `AGENTS.md` §8 failure scenarios + `Playwright` UI E2E. | PASS |
| IX. Maintainability & Security | Clear modular layers (`api`, `agents`, `calculators`, `tools`, `repositories`, `models`), `GEMINI_API_KEY` from env only, no hardcoded secrets. | PASS |
| X. Mock-Only Integrations | All POS, ERP/WMS, HR, ServiceDesk, and Messaging systems are local SQLite-backed mock repositories. | PASS |
| XI. Structured Tool Contracts & Context | Pydantic v2 input/output schemas for every tool; session `conversation_turns` stored for follow-ups without ever implying write approval. | PASS |

## Project Structure

### Documentation (this feature)

```text
specs/001-store-manager-copilot/
├── spec.md              # Approved Phase 2/3 specification (CL-01..CL-14)
├── plan.md              # This file (/speckit-plan output)
├── research.md          # Phase 0 technology & architecture decisions (DEC-01..DEC-05)
├── data-model.md        # Phase 1 entities, constraints, and SQLite schema design
├── quickstart.md        # Phase 1 runnable validation & test scenarios
├── contracts/
│   └── api-and-tools.md # Phase 1 REST API & Pydantic tool contracts
└── checklists/
    └── requirements.md  # Spec quality checklist
```

### Source Code (repository root)

```text
backend/
├── pyproject.toml
├── src/
│   ├── config.py                # Env settings (GEMINI_API_KEY, AUTH_SECRET, DB_PATH, REFERENCE_DATE, STORE_TZ, rate limit)
│   ├── auth.py                  # HMAC-SHA256 bearer token issuance & verification (AuthActor)
│   ├── db/
│   │   ├── connection.py        # Thread-safe LockedConnection/LockedCursor, WAL, busy_timeout, FK pragma, BEGIN IMMEDIATE
│   │   ├── schema.sql           # DDL for all entities, audit_logs, pending_actions, session_owners
│   │   └── seed.py              # Deterministic fictional dataset (>=14d POS, 15-30 SKUs, 5-10 staff)
│   ├── models/
│   │   ├── domain.py            # Pydantic v2 domain models & enums
│   │   └── contracts.py         # Tool input/output & strict API request/response schemas
│   ├── repositories/            # Store-scoped SQLite data access (POS, Inventory/ERP, HR, Tasks, Messaging, Audit)
│   ├── calculators/             # Pure deterministic functions (sales, trends, rankings, basket, stock, deliveries, returns, staffing, priority)
│   ├── tools/
│   │   ├── insights_tools.py    # Strictly read-only tool wrappers for Insights Agent
│   │   └── execution_tools.py   # Validated write tool wrappers + post-write retrieval verification
│   ├── agents/
│   │   ├── llm_client.py        # Gemini API adapter (system_instruction) + deterministic mock/test router
│   │   ├── nl_action_parser.py  # Deterministic NL intent, quantity, location & entity validation (ACT-11..30)
│   │   ├── coordinator.py       # Session-owner enforcement, intent routing, conversation context
│   │   ├── insights_agent.py    # Read-only insights orchestration + LLM outage fallback
│   │   └── execution_agent.py   # Preview, actor-bound approval/rejection, idempotency dispatch
│   └── api/
│       └── main.py              # FastAPI app, auth/rate-limit deps, REST/SSE endpoints, lifespan, 503 lock handler
└── tests/
    ├── unit/                    # Calculators, validators, date anchor, idempotency, LLM client
    ├── contract/                # Pydantic tool schema, ChatRequest strictness, pagination & rate-limit tests
    └── integration/             # 30-activity API + DB persistence, auth/ownership, concurrency & failure/retry tests

frontend/
├── package.json
├── vite.config.ts
└── src/
    ├── App.tsx                  # Chat layout and reference_date/store_id banner (records/audit lookup via backend API)
    ├── api/client.ts            # Typed fetch wrapper for FastAPI endpoints
    └── components/
        ├── ChatThread.tsx       # Multi-turn messages & deterministic insight rendering
        ├── ActionPreviewCard.tsx# Explicit Approve / Reject card + reference ID badge
        └── ReferenceBadge.tsx   # Displays active reference_date & store_id (STORE-001)

docs/
├── decisions/                   # ADRs (DEC-01..DEC-07)
└── interview/                   # Interview preparation notes
```

**Structure Decision**: Web application (`backend/` + `frontend/`) per approved `DEC-01` (FastAPI) and `DEC-04` (React/Vite/TypeScript), keeping domain calculators, read-only tools, execution tools, and SQLite repositories cleanly separated.

## Complexity Tracking

No Constitution violations require justification.
