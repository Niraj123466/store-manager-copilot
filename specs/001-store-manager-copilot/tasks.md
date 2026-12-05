---
description: "Dependency-ordered implementation task list for Store Manager Copilot"
---

# Tasks: Store Manager Copilot

**Input**: Design documents from `specs/001-store-manager-copilot/`  
**Prerequisites**: [plan.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/plan.md), [spec.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/spec.md), [research.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/research.md), [data-model.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/data-model.md), [api-and-tools.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/specs/001-store-manager-copilot/contracts/api-and-tools.md)

**Tests**: Mandatory per [constitution.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/.specify/memory/constitution.md) Principle VIII and [AGENTS.md](file:///Users/nirajvaijinathmore/Desktop/dev/store-manager-copilot/store-manager-copilot/AGENTS.md) §8.

## Format: `[ID] [P?] [Story?] Description with file path`

---

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Create `backend/` and `frontend/` directory skeleton per `plan.md` in `backend/pyproject.toml` and `frontend/package.json`
- [X] T002 [P] Configure environment settings (`GEMINI_API_KEY`, `DB_PATH`, `REFERENCE_DATE`, `STORE_TZ`, `STORE_ID='STORE-001'`, `ACTOR_ID='MGR-001'`) without hardcoded secrets in `backend/src/config.py` (`NFR-001`)
- [X] T003 [P] Configure `pytest` and linting/formatting settings in `backend/pyproject.toml` and `.env.example`

---

## Phase 2: Foundational (Blocking Prerequisites)

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Create SQLite DDL schema enforcing all PKs, FKs, enums, and `CHECK` constraints from `data-model.md` (`Store.role`, `InventoryBalance.available_qty`, `InventoryBalance.reorder_level`, `InventoryBalance.target_stock_level`, `POSTransaction.tx_type`, `ExpectedDelivery.status`, `GoodsReceiptDiscrepancy.expected_qty`, `GoodsReceiptDiscrepancy.received_qty`, `TaskOrTicket.status`, `OperationalRequest.status`, `PendingAction.status`) in `backend/src/db/schema.sql`
- [X] T005 Implement SQLite connection, WAL mode, `PRAGMA foreign_keys = ON`, and `BEGIN IMMEDIATE` atomic transaction helper in `backend/src/db/connection.py`
- [X] T006 Implement deterministic fictional dataset seeder (`STORE-001`, `WH-002`, 15–30 SKUs, >=14 days POS transactions & targets, deliveries, 5–10 staff, shifts, initial tasks) in `backend/src/db/seed.py` (`SC-007`)
- [X] T007 [P] Define Pydantic v2 domain models and enums matching `data-model.md` (`Store`, `Product`, `InventoryBalance`, `POSTransaction`, `ExpectedDelivery`, `GoodsReceiptDiscrepancy`, `StaffMember`, `ShiftSchedule`, `TaskOrTicket`, `OperationalRequest`, `PendingAction`, `MockNotification`, `AuditLogEntry`) in `backend/src/models/domain.py`
- [X] T008 [P] Define Pydantic v2 tool and API request/response contracts per `contracts/api-and-tools.md` in `backend/src/models/contracts.py` (`FR-040`)
- [X] T009 Implement append-only `AuditRepository` (redacting secrets) and `PendingActionRepository` (atomic `pending -> approved` claim, `pending -> rejected`, idempotent handling of terminal states `executed`, `failed`, and `rejected` — `/reject` idempotent on `rejected` and `409` on `executed`/`failed`; `/approve` idempotent on `executed`/`failed` and `409` on `rejected` or in-flight `approved`) in `backend/src/repositories/audit_and_actions.py` (`FR-035`, `FR-036`)
- [X] T010 Implement Gemini API adapter (`google-genai`) and deterministic mock/test router interface in `backend/src/agents/llm_client.py` (`DEC-02`, `NFR-001`)
- [X] T011 [P] Add foundational unit tests for `reference_date` calendar math (`CL-08`), `AuditRepository`, and `PendingAction` atomic state machine & `action_id` idempotency (`CL-07`) in `backend/tests/unit/test_foundation.py`

**Checkpoint**: Foundation ready — user story implementation can begin in small approved batches.

---

## Phase 3: User Story 1 — Morning Read-Only Store Insights & Follow-Ups (Priority: P1) 🎯 MVP

**Goal**: Deliver deterministic read-only insights for Activities 01–10 (`FR-001`–`FR-010`) with strict read-only tool isolation (`FR-032`) and multi-turn follow-up context (`FR-033`).

**Independent Test**: Query all 10 insight activities (`01`–`10`) + follow-ups against seeded SQLite DB and verify deterministic calculations, missing-data disclosures, and zero DB mutations.

### Tests for User Story 1 (Mandatory)

- [X] T012 [P] [US1] Write unit tests for all 10 deterministic insight calculators (`CL-01`–`CL-04`, `CL-08`–`CL-10`, `CL-14`, missing-data & `Discrepancy Reported` edge cases) in `backend/tests/unit/test_calculators.py`
- [X] T013 [P] [US1] Write integration tests for Activities 01–10 (`test_act_01`..`test_act_10`), read-only tool isolation, and multi-turn follow-up context in `backend/tests/integration/test_insights_activities.py`

### Implementation for User Story 1

- [X] T014 [P] [US1] Implement store-scoped read-only repositories for POS, Inventory/ERP, HR/Rostering, and Tasks in `backend/src/repositories/read_repos.py` (`FR-034`, `CL-06`)
- [X] T015 [US1] Implement pure deterministic calculators for `FR-001`–`FR-010` (Net/Gross sales, basket value, rankings, low stock, DoS/slow-moving, delivery classification + `Discrepancy Reported`, weighted return rate, shift coverage, P1/P2/P3 priorities) in `backend/src/calculators/insights.py`
- [X] T016 [US1] Implement strictly read-only Insights tool wrappers (`get_sales_vs_target`..`get_daily_priorities`) injecting server-side `STORE-001` and `reference_date` in `backend/src/tools/insights_tools.py` (`FR-032`, `FR-040`)
- [X] T017 [US1] Implement `InsightsAgent` and `Coordinator` read-only routing + `conversation_turns` context in `backend/src/agents/insights_agent.py` and `backend/src/agents/coordinator.py` (`FR-031`, `FR-033`)

**Checkpoint**: User Story 1 (`ACT-01`–`ACT-10`) independently testable.

---

## Phase 4: User Story 5 — Web Chat UI, Structured Tool Contracts & Fail-Safe Persistence (Priority: P1)

**Goal**: Expose FastAPI endpoints (`/api/health`, `/api/chat`, `/api/actions/{action_id}/approve`, `/api/actions/{action_id}/reject`, `/api/records/{ref_id}`, `/api/audit`) and React/Vite chat UI with preview/approve/reject controls and `reference_date` display (`FR-039`–`FR-041`).

**Independent Test**: Verify insight responses without previews, execution preview + approve/reject controls, schema rejection, fail-closed error handling, and `GET /api/records/{ref_id}` retrieval.

### Tests for User Story 5 (Mandatory)

- [X] T018 [P] [US5] Write contract tests for Pydantic tool validation errors, server-side `store_id`/`actor_id`/`reference_date` injection, and `/approve` concurrency/`404`/`409` state machine in `backend/tests/contract/test_contracts_and_auth.py`
- [X] T019 [P] [US5] Write integration tests for fail-closed tool errors, post-write retrieval verification (`FR-041`), and `GET /api/audit` in `backend/tests/integration/test_approval_and_audit.py`

### Implementation for User Story 5

- [X] T020 [US5] Implement `ExecutionAgent` (missing-info collection, preview generation, `PendingAction` creation, `/approve` atomic execution, post-write verification, `/reject`) in `backend/src/agents/execution_agent.py` (`FR-031`, `FR-041`)
- [X] T021 [US5] Implement FastAPI endpoints and CORS/lifespan setup in `backend/src/api/main.py` (`contracts/api-and-tools.md` §1)
- [X] T022 [P] [US5] Implement typed frontend API client and `ReferenceBadge` (`STORE-001`, `reference_date`) in `frontend/src/api/client.ts` and `frontend/src/components/ReferenceBadge.tsx` (`FR-038`, `FR-039`)
- [X] T023 [US5] Implement `ChatThread`, `ActionPreviewCard` (explicit Approve/Reject + `reference_id` badge), and `App.tsx` in `frontend/src/components/ChatThread.tsx`, `frontend/src/components/ActionPreviewCard.tsx`, and `frontend/src/App.tsx` (`FR-039`)

**Checkpoint**: Web chat UI + approval/audit/fail-closed infrastructure ready.

---

## Phase 5: User Story 2 — Approved Inventory, Stock & Pricing Execution (Priority: P2)

**Goal**: Implement Activities 11–18 and 21 (`FR-011`–`FR-018`, `FR-021`) with `CL-05`, `CL-11`, `CL-12`, and `CL-13` rules.

**Independent Test**: Test `test_act_11`–`test_act_18` and `test_act_21` through missing-info prompts, preview, approval, rejection, `Pending Approval` status, atomic discrepancy transaction, and post-write retrieval.

### Tests for User Story 2 (Mandatory)

- [X] T024 [P] [US2] Write integration tests `test_act_11` through `test_act_18` and `test_act_21` (including `CL-11` `target_stock_level` vs. ask manager, `CL-05` `WH-002 -> STORE-001` transfer validation, `CL-12` `Pending Approval` non-mutation, `CL-13` atomic `GoodsReceiptDiscrepancy` matching `ExpectedDelivery.product_id` & `expected_qty`) in `backend/tests/integration/test_execution_inventory.py`

### Implementation for User Story 2

- [X] T025 [US2] Implement write repositories for `tasks_and_tickets` (`TaskOrTicket`), `operational_requests` (`OperationalRequest` with canonical `Pending Approval`), and atomic `GoodsReceiptDiscrepancy` + `ExpectedDelivery` update in `backend/src/repositories/write_repos.py` (`data-model.md` §4, §6, §7)
- [X] T026 [US2] Implement validated execution tools `create_replenishment_task`, `create_purchase_requisition`, `create_stock_transfer_request`, `create_stock_count_task`, `create_stock_investigation`, `create_disposal_request`, `create_merchandising_task`, `create_price_correction_request`, and `record_goods_receipt_discrepancy` in `backend/src/tools/execution_tools.py`
- [X] T027 [US2] Wire Activities 11–18 and 21 into `ExecutionAgent` intent/parameter extraction and preview templates in `backend/src/agents/execution_agent.py`

**Checkpoint**: User Story 2 (`ACT-11`–`ACT-18`, `ACT-21`) complete and verified.

---

## Phase 6: User Story 3 — Promotions, Suppliers, Customer, HR & Facility Actions (Priority: P3)

**Goal**: Implement Activities 19–20 and 22–27 (`FR-019`–`FR-020`, `FR-022`–`FR-027`) with mock notifications and `Pending Approval` request semantics (`CL-12`).

**Independent Test**: Test `test_act_19`, `test_act_20`, `test_act_22`–`test_act_27` including invalid transaction/staff IDs and zero external side effects.

### Tests for User Story 3 (Mandatory)

- [X] T028 [P] [US3] Write integration tests `test_act_19`, `test_act_20`, and `test_act_22`–`test_act_27` (including invalid `transaction_id`/`staff_id` rejection and mock notification persistence) in `backend/tests/integration/test_execution_ops.py`

### Implementation for User Story 3

- [X] T029 [US3] Implement `MockNotification` repository (`mock_notifications`) and tools `create_promotion_request` (`FR-019`, `Pending Approval` per `CL-12`), `send_supplier_followup` (`FR-020`), `create_customer_complaint` (`FR-022`), `create_refund_approval_request` (`FR-023`, `Pending Approval` per `CL-12`), `create_roster_change_request` (`FR-024`, `Pending Approval` per `PLAN-02`), `assign_shift_checklist` (`FR-025`), `create_maintenance_ticket` (`FR-026`), and `log_safety_incident` (`FR-027`) in `backend/src/repositories/write_repos.py` and `backend/src/tools/execution_tools.py`
- [X] T030 [US3] Wire Activities 19–20 and 22–27 into `ExecutionAgent` in `backend/src/agents/execution_agent.py`

**Checkpoint**: User Story 3 (`ACT-19`–`ACT-20`, `ACT-22`–`ACT-27`) complete and verified.

---

## Phase 7: User Story 4 — Area Manager Reporting & Task Lifecycle (Priority: P4)

**Goal**: Implement Activities 28–30 (`FR-028`–`FR-030`) for mock area manager summary, task update/close, and overdue task reschedule/escalate with mock owner notification.

**Independent Test**: Test `test_act_28`, `test_act_29`, `test_act_30` including cross-store task rejection and post-update retrieval.

### Tests for User Story 4 (Mandatory)

- [X] T031 [P] [US4] Write integration tests `test_act_28`, `test_act_29`, and `test_act_30` (including non-existent/cross-store task failure and notification persistence) in `backend/tests/integration/test_execution_lifecycle.py`

### Implementation for User Story 4

- [X] T032 [US4] Implement `send_area_manager_summary`, `update_or_close_task`, and `reschedule_or_escalate_task` in `backend/src/tools/execution_tools.py` and `backend/src/repositories/write_repos.py`
- [X] T033 [US4] Wire Activities 28–30 into `ExecutionAgent` in `backend/src/agents/execution_agent.py`

**Checkpoint**: All 30 mandatory activities (`ACT-01`–`ACT-30`) implemented and verified.

---

## Phase 8: Polish, E2E Verification, ADRs & Interview Prep

- [X] T034 [P] Implement TypeScript/Node Playwright E2E tests (`@playwright/test` in `frontend/package.json` and `frontend/playwright.config.ts`) covering insights query (no preview), preview -> approve -> `reference_id` retrieval, and reject flow in `frontend/tests/e2e/web_ui.spec.ts` (`DEC-05`, `FR-039`)
- [X] T035 [P] Record ADRs (`DEC-01`–`DEC-07`, `PLAN-01`–`PLAN-02`) in `docs/decisions/` and interview preparation notes in `docs/interview/` (`AGENTS.md` §7, §12)
- [X] T036 [P] Write root `README.md` with setup, architecture overview, and validation instructions (`quickstart.md`)
- [X] T037 Run full `pytest` + Playwright verification suite and confirm all 30 activities and edge cases pass (`AGENTS.md` §8)

---

## Post-Implementation Security & Concurrency Hardening (Verified)

- [X] `AUD-01` (`DEC-07`): Single-process `LockedConnection`/`LockedCursor` (`RLock`), `busy_timeout = 5000`, `lifespan` close, and HTTP `503` lock handler (`backend/tests/integration/test_sqlite_concurrency.py::test_twenty_concurrent_approvals_single_execution` et al.)
- [X] `AUD-02` (`DEC-06`): HMAC-SHA256 bearer-token auth (`backend/src/auth.py`), `session_owners`, `actor_id` checks on `/approve` & `/reject`, and `auth_rejected` `403` audit logging (`backend/tests/integration/test_auth_and_ownership.py`)
- [X] `AUD-03`–`AUD-06`: LLM outage deterministic fallback (`insights_agent.py`), `system_instruction` separation (`llm_client.py`), `/api/audit` pagination & rate limiting (`RATE_LIMIT_PER_MINUTE`), and strict `ChatRequest` validation (`contracts.py`)
- [X] `BL-01`–`BL-03`: Canonical `create_stock_transfer_request` (`ACT-13`) and upfront quantity (`1..100,000`) & ID validation in `nl_action_parser.py` (`test_execution_inventory.py`)

---

## Dependencies & Execution Order

- **Phase 1 (Setup)** → **Phase 2 (Foundational)** [BLOCKS all user stories]
- **Phase 3 (US1)** & **Phase 4 (US5)** can proceed after Phase 2 (US1 delivers deterministic insights; US5 delivers FastAPI + React UI + approval/audit engine)
- **Phase 5 (US2)**, **Phase 6 (US3)**, **Phase 7 (US4)** depend on Phase 2 and Phase 4 (`ExecutionAgent` + `PendingAction` engine) and can be delivered incrementally in small reviewable batches
- **Phase 8 (Polish & E2E)** runs after all 30 activities are complete

