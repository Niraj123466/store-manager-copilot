# Implementation Plan: Intelligent Routing, Hybrid Memory & Security Upgrade

**Branch**: `main` (Feature Directory: `specs/002-intelligent-routing-memory-security`) | **Date**: 2026-12-07 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/002-intelligent-routing-memory-security/spec.md)

**Input**: Clarified feature specification (`CL-15`–`CL-20` resolved) and Technical Owner-approved decisions (`DEC-08`–`DEC-11`, preserving `DEC-01`–`DEC-07`, `CL-01`–`CL-14`, `PLAN-01`–`PLAN-02`).

## Summary

Upgrade the single-store (`STORE-001`) Store Manager Copilot with: (1) read-only Gemini structured-output intent classification (`google-genai` `3.7.0`) supporting paraphrases, typos, shorthand, English, Hindi, Marathi, and mixed languages under a `5s` total / `3s` attempt budget with safe deterministic fallback (`DEC-08`); (2) two-layer hybrid conversational memory reusing `conversation_turns.metadata_json` (`10` recent turns `<= 500` chars + up to `15` DB-validated records across `50` assistant turns, `24h` inactivity TTL, `6,000`-char cap) with strict provenance separation (`DEC-09`); (3) a dedicated deterministic entity-resolution stage with unified `ACT-05` ambiguity rules (`CL-16`) and context-grounded live action verification (`DEC-10`); and (4) defense-in-depth prompt-injection controls with metadata-only audit logging (`CL-20`) plus template-constrained numeric placeholder verification for multilingual insights (`DEC-11`). Both `handle_message()` and `handle_message_stream()` share the exact same pre-routing security, memory, classification, and entity-resolution pipeline (`FR-045`).

## Technical Context

**Language/Version**: Python 3.12 (`>= 3.11`), TypeScript / Node.js 20+ (`DEC-01`, `DEC-04`)  
**Primary Dependencies**: FastAPI, Pydantic v2, `google-genai` `3.7.0` (`GEMINI_API_KEY` env var), React + Vite (`DEC-01`, `DEC-02`, `DEC-04`)  
**Storage**: SQLite (`sqlite3`, existing `backend/src/db/schema.sql`, zero new tables or migrations) (`DEC-03`, `DEC-07`, `DEC-09`)  
**Testing**: `pytest` + `httpx` (offline mocked unit/contract/integration + evaluation harness), `Playwright` (UI E2E), separate opt-in live Gemini evaluation (`DEC-05`, `NFR-005`, `NFR-006`)  
**Target Platform**: Local web application (`backend/` + `frontend/`)  
**Project Type**: Web application (`backend/` + `frontend/`)  
**Performance Goals**: Offline deterministic routing `< 500ms`; live Gemini classification bounded to `5.0s` total / `3.0s` per-attempt timeout (`NFR-003`, `CL-17`)  
**Constraints**: `FR-031` one activity per turn; `STORE-001` (`WH-002 -> STORE-001` transfer exception only); zero LLM tool/DB permissions; zero chat-triggered approvals; zero raw prompt text or secrets in `audit_logs` (`CL-20`); `6,000`-char context cap (`CL-18`)  
**Scale/Scope**: Single primary store (`STORE-001`), secondary warehouse (`WH-002`), all 30 activities (`ACT-01`–`ACT-30`), `FR-042`–`FR-057`, `NFR-002`–`NFR-006`

## Constitution Check

*GATE: Evaluated against [constitution.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/.specify/memory/constitution.md) Principles I–XI.*

| Principle | Compliance Strategy | Status |
| :--- | :--- | :--- |
| I. Specification-First | Plan derives strictly from clarified `spec.md` (`CL-15`–`CL-20`) and approved `DEC-08`–`DEC-11`. | PASS |
| II. Complete Traceability | Every `FR-042`–`FR-057` and `NFR-002`–`NFR-006` maps to `TS-001`–`TS-048`, contracts, and planned test files. | PASS |
| III. Read-Only Insights vs. Execution | Classifier has zero execution tools/DB access; `InsightsAgent` remains read-only; `ExecutionAgent` retains preview/approval boundary. | PASS |
| IV. Human Approval & Persistence | Chat never invokes `/approve` or `/reject` (`FR-052`); `PendingAction` preview + UI approve/reject + `PLAN-01` atomic claim preserved. | PASS |
| V. Store-Level Authorization & Integrity | `STORE-001` / `MGR-001` bound server-side; `entity_resolver.py` grounds every candidate against `STORE-001` DB records; invalid/unauthorized entities rejected. | PASS |
| VI. Deterministic Calculations | All KPI math, comparison direction, trends, rankings, and conclusions remain Python-only; `FR-056` placeholder guard protects numbers. | PASS |
| VII. Auditability & Idempotency | Append-only `audit_logs` adds sanitized metadata-only `prompt_injection` events (`CL-20`); `action_id` idempotency and classification retry safety preserved. | PASS |
| VIII. Testing & Verification | Offline `pytest` covers `TS-001`–`TS-047` + all 30 activities + Playwright regression; separate opt-in live eval (`TS-048`). | PASS |
| IX. Maintainability & Security | Minimal modular extensions (`memory.py`, `entity_resolver.py`, `security_guard.py`) with zero unapproved frameworks or secrets. | PASS |
| X. Mock-Only Integrations | No live POS/ERP/HR/messaging connections; offline CI requires zero Gemini credentials. | PASS |
| XI. Structured Tool Contracts & Context | Closed Pydantic `IntentClassification` (`extra="forbid"`); `ValidatedTurnMemory` provenance separates candidates from DB-validated memory; context never implies approval. | PASS |

## Project Structure

### Documentation (this feature)

```text
specs/002-intelligent-routing-memory-security/
├── spec.md                  # Clarified specification (CL-15..CL-20, TS-001..TS-048)
├── plan.md                  # This file (/speckit-plan output)
├── research.md              # Baseline verification & DEC-08..DEC-11 summary
├── data-model.md            # Classification, memory & entity-resolution schemas
├── quickstart.md            # Offline & opt-in live validation scenarios
├── contracts/
│   └── api-and-tools.md     # Internal routing contracts, schemas & error matrix
├── checklists/
│   └── requirements.md      # Spec quality checklist
└── tasks.md                 # Created next via /speckit-tasks
```

### Source Code (repository root — planned extensions only)

```text
backend/
├── src/
│   ├── models/
│   │   ├── contracts.py             # Existing API/tool contracts (unchanged public REST DTOs)
│   │   └── routing.py               # NEW: Closed IntentClassification, activity param schemas, ResponseLanguage enum
│   ├── agents/
│   │   ├── llm_client.py            # EXTEND: classify_intent(), 5s/3s timeout & CL-17 retry budget
│   │   ├── security_guard.py        # NEW: Prompt delimiting, pre/post guards, fixed refusals, CL-20 audit events
│   │   ├── memory.py                # NEW: 2-layer hybrid memory, 24h TTL, 50-turn/15-record/6000-char bounds
│   │   ├── entity_resolver.py       # NEW: Deterministic STORE-001 grounding, ACT-05 rules, live action lookup
│   │   ├── nl_action_parser.py      # REFINE: Align ACT-05 fallback & reuse entity_resolver helpers
│   │   ├── insights_agent.py        # EXTEND: Constrained template phrasing + numeric placeholder guard (FR-056)
│   │   ├── execution_agent.py       # EXTEND: Consume validated entities/intents cleanly (approval flow unchanged)
│   │   └── coordinator.py           # EXTEND: Unified handle_message() / handle_message_stream() pipeline (optional llm_client arg + getattr classify_intent fallback)
│   └── config.py                    # EXTEND: Optional bounded timeout/retry config defaults (no secrets)
└── tests/
    ├── unit/                        # Classifier schema, memory TTL/bounds, entity resolver, placeholder guard, security guard
    ├── contract/                    # IntentClassification strictness & streaming/sync contract parity
    ├── integration/                 # Multi-turn memory, ambiguity, prompt injection, fallback, 30-activity regression
    └── eval/                        # Versioned routing evaluation dataset + offline/opt-in-live runner

frontend/                            # Unchanged unless verification exposes a regression
```

**Structure Decision**: Keep the existing `backend/` + `frontend/` architecture (`DEC-01`, `DEC-04`), adding three focused internal modules (`routing.py`, `security_guard.py`, `memory.py`, `entity_resolver.py`) under `backend/src/` without altering REST endpoint paths or SQLite DDL.

## Complexity Tracking

No Constitution violations require justification.

