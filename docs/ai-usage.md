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

