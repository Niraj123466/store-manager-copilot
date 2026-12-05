# Interface & Tool Contracts: Store Manager Copilot

**Feature**: `001-store-manager-copilot` | **Validation**: Pydantic v2 (`FR-040`)

## 1. REST API Endpoints (FastAPI)

| Method & Path | Purpose | Key Request / Response Fields |
| :--- | :--- | :--- |
| `GET /api/health` | Health & operating context | Returns `status`, `store_id` (`STORE-001`), `reference_date` (`CL-08`). Public. |
| `POST /api/auth/login` | Issue local demo bearer token | Accepts `{actor_id, store_id}` (restricted to `MGR-001`/`STORE-001`; `403` otherwise); returns `{access_token, token_type, actor_id, store_id, expires_in}`. |
| `POST /api/chat` | Submit manager message (`FR-039`) | Requires `Authorization: Bearer <token>` (`401`/`403`), per-actor rate limit (`429`). Request: `{session_id, message}` (`extra="forbid"`, non-blank). Response: `{session_id, reply, agent_used, reference_date, insight_data?, pending_action?}`. Insight queries return `pending_action: null`. |
| `POST /api/chat/stream` | Stream manager chat via SSE (`FR-039`) | Same auth, rate-limit, and `session_owners` checks as `POST /api/chat`; emits `chunk` and `done` SSE events, falling back to deterministic summary on LLM failure. |
| `POST /api/actions/{action_id}/approve` | Explicitly approve pending preview | Requires `Authorization: Bearer <token>` and action ownership (`401`/`403`), rate limit (`429`). Server injects trusted `STORE-001`/`MGR-001` (`CL-06`). Unknown `action_id` → `404`. Terminal `rejected` → `409 Conflict` (never executes). Terminal `executed`/`failed` → returns persisted `outcome_json` & `reference_id` idempotently (`CL-07`). `pending` → atomically claims row (`UPDATE ... SET status = 'approved' WHERE action_id = ? AND status = 'pending'`); only the single caller with `rowcount == 1` executes the tool, verifies persisted record (`FR-041`), transitions to `executed`/`failed`, logs audit, and returns `{action_id, status, reference_id, record}`. Concurrent callers or retries observing `status == 'approved'` (in-flight or interrupted after claim) receive `409 Conflict` and MUST NOT automatically re-execute (preventing duplicate writes; `PLAN-01` approved: `409 Conflict` + new manager request with new `action_id` for v1). |
| `POST /api/actions/{action_id}/reject` | Explicitly reject pending preview | Requires `Authorization: Bearer <token>` and action ownership (`401`/`403`), rate limit (`429`). Unknown `action_id` → `404`. `pending` → transitions `pending -> rejected`, writes audit log, mutates zero business tables. Terminal `rejected` → returns existing `rejected` status idempotently (`200 OK`). `approved` (in-flight), `executed`, or `failed` → `409 Conflict`. |
| `GET /api/records/{ref_id}` | Post-write retrieval verification (`FR-041`) | Requires `Authorization: Bearer <token>`. Looks up task, discrepancy, operational request, or notification in `STORE-001` by `ref_id`. |
| `GET /api/audit` | Inspect append-only audit trail (`FR-035`) | Requires `Authorization: Bearer <token>`. Supports `limit` (`1..500`, default `100`) and `offset` (`>= 0`, default `0`); returns ordered `AuditLogEntry` records for `STORE-001` (secrets excluded). |

## 2. Read-Only Insights Tool Contracts (Insights Agent Only — `FR-032`)

All insight tools receive trusted server-injected `store_id` (`STORE-001` per `CL-06`) and server-configured `reference_date` (`CL-08`) — neither browser input nor LLM tool arguments may override `store_id`, `actor_id`, or `reference_date` (explicit `reference_date` overrides are available only via internal test hooks). Manager-requested reporting-period overrides (`start_date`, `end_date`, `lookahead_days`) remain supported relative to the server `reference_date`. All tools return deterministic structured payloads with `data_completeness` flags:
1. `get_sales_vs_target(store_id, reference_date)` → `FR-001` (Net Sales, Gross Sales, Returns, Target, Variance, Dates)
2. `get_sales_trend_7d(store_id, reference_date)` → `FR-002` (7 daily Net/Gross/Return rows + trend)
3. `get_product_category_rankings(store_id, reference_date, start_date?, end_date?, metric='net_sales')` → `FR-003` (Top 5/Bottom 5 active SKUs, Top 3/Bottom 3 categories)
4. `get_pos_basket_metrics(store_id, reference_date, start_date?, end_date?)` → `FR-004` (`purchase_transaction_count`, `gross_sales`, `average_basket_value`)
5. `get_low_stock_products(store_id)` → `FR-005` (OOS and `< reorder_level` SKUs)
6. `get_overstocked_and_slow_moving(store_id, reference_date)` → `FR-006` (`CL-01` DoS / fallback / `< 3 units` rules)
7. `get_delivery_risks(store_id, reference_date)` → `FR-007` (`CL-02` `Overdue` / `At Risk` / `On Track`, plus surfacing `Discrepancy Reported` deliveries as a distinct delivery exception rather than hiding them under `On Track`)
8. `get_high_return_products(store_id, reference_date)` → `FR-008` (`CL-03` weighted `store_avg_return_rate` + `>= 5 units` guard)
9. `get_understaffed_shifts(store_id, reference_date, lookahead_days=7, start_date?, end_date?)` → `FR-009` (`CL-14` `[ref, ref+6]` inclusive)
10. `get_daily_priorities(store_id, reference_date)` → `FR-010` (`CL-04` P1/P2/P3 deterministic tiers + tie-breakers, surfacing `Discrepancy Reported` delivery exceptions under P3 operational exceptions unless already `Overdue`/`At Risk`)

## 3. Execution Write Tool Contracts (Execution Agent Only — Behind Approval Gate)

Every execution tool receives trusted server-injected `store_id == 'STORE-001'` and `actor_id == 'MGR-001'` (never overridable by browser or LLM arguments) plus `action_id`, runs only after explicit approval of a `pending` action, persists to SQLite, verifies post-write existence, and returns `{status, reference_id, record}` (or structured fail-closed error):
- **Task / Ticket Tools** (`tasks_and_tickets`): `create_replenishment_task` (`FR-011`, `quantity_source`), `create_stock_count_task` (`FR-014`), `create_stock_investigation` (`FR-015`), `create_merchandising_task` (`FR-017`), `create_customer_complaint` (`FR-022`), `assign_shift_checklist` (`FR-025`), `create_maintenance_ticket` (`FR-026`), `log_safety_incident` (`FR-027`), `update_or_close_task` (`FR-029`), `reschedule_or_escalate_task` (`FR-030`, + mock notification).
- **Operational Request Tools** (`operational_requests`):
  - `CL-12` downstream-approval requests (canonical initial state `Pending Approval` per `CL-12`): `create_purchase_requisition` (`FR-012`), `create_stock_transfer_request` (`FR-013`, `source == WH-002`, `destination == STORE-001`), `create_disposal_request` (`FR-016`), `create_price_correction_request` (`FR-018`), `create_promotion_request` (`FR-019`), `create_refund_approval_request` (`FR-023`).
  - `FR-024` roster change request: `create_roster_change_request` (`FR-024` — `PLAN-02` approved: persists in `Pending Approval` without mutating `shift_assignments`, matching submission-only semantics).
- **Delivery Discrepancy Tool** (`CL-13` atomic transaction): `record_goods_receipt_discrepancy` (`FR-021`, validates `delivery_id` in `STORE-001`, `product_id == delivery.product_id`, `expected_qty == delivery.expected_qty`, `received_qty >= 0`; atomically inserts `GoodsReceiptDiscrepancy` + updates `ExpectedDelivery.status = 'Discrepancy Reported'` + verifies both rows).
- **Mock Notification Tools** (`mock_notifications`): `send_supplier_followup` (`FR-020`), `send_area_manager_summary` (`FR-028`).

## 4. Complete 30-Activity Traceability Matrix

| Activity | `FR` | Tool Name | Persistence Operation | Automated Test Target |
| :--- | :--- | :--- | :--- | :--- |
| 01 | `FR-001` | `get_sales_vs_target` | Read `pos_transactions`, `daily_sales_targets` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 02 | `FR-002` | `get_sales_trend_7d` | Read `pos_transactions` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 03 | `FR-003` | `get_product_category_rankings` | Read `pos_transactions`, `products` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 04 | `FR-004` | `get_pos_basket_metrics` | Read `pos_transactions` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 05 | `FR-005` | `get_low_stock_products` | Read `inventory_balances`, `products` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 06 | `FR-006` | `get_overstocked_and_slow_moving` | Read `inventory_balances`, `pos_transactions` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 07 | `FR-007` | `get_delivery_risks` | Read `expected_deliveries` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 08 | `FR-008` | `get_high_return_products` | Read `pos_transactions`, `products` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 09 | `FR-009` | `get_understaffed_shifts` | Read `shift_schedules`, `shift_assignments` | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 10 | `FR-010` | `get_daily_priorities` | Read tasks, deliveries, inventory, shifts | `test_insights_activities.py::test_insight_activities_01_through_10` |
| 11 | `FR-011` | `create_replenishment_task` | Insert `tasks_and_tickets` (`replenishment`) | `test_execution_inventory.py::test_act_11_replenishment_target_vs_missing_quantity` |
| 12 | `FR-012` | `create_purchase_requisition` | Insert `operational_requests` (`Pending Approval`) | `test_execution_inventory.py::test_act_12_purchase_requisition_pending_approval` |
| 13 | `FR-013` | `create_stock_transfer_request` | Insert `operational_requests` (`Pending Approval`) | `test_execution_inventory.py::test_act_13_stock_transfer_wh002_to_store001_and_reject_arbitrary`, `test_execution_inventory.py::test_act_13_nl_chat_full_workflow_and_validation` |
| 14 | `FR-014` | `create_stock_count_task` | Insert `tasks_and_tickets` (`stock_count`) | `test_execution_inventory.py::test_act_14_15_16_17_18_inventory_and_pricing_activities` |
| 15 | `FR-015` | `create_stock_investigation` | Insert `tasks_and_tickets` (`stock_investigation`) | `test_execution_inventory.py::test_act_14_15_16_17_18_inventory_and_pricing_activities` |
| 16 | `FR-016` | `create_disposal_request` | Insert `operational_requests` (`Pending Approval`) | `test_execution_inventory.py::test_act_14_15_16_17_18_inventory_and_pricing_activities` |
| 17 | `FR-017` | `create_merchandising_task` | Insert `tasks_and_tickets` (`merchandising`) | `test_execution_inventory.py::test_act_14_15_16_17_18_inventory_and_pricing_activities` |
| 18 | `FR-018` | `create_price_correction_request` | Insert `operational_requests` (`Pending Approval`) | `test_execution_inventory.py::test_act_14_15_16_17_18_inventory_and_pricing_activities` |
| 19 | `FR-019` | `create_promotion_request` | Insert `operational_requests` (`Pending Approval`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 20 | `FR-020` | `send_supplier_followup` | Insert `mock_notifications` | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 21 | `FR-021` | `record_goods_receipt_discrepancy` | Atomic insert `goods_receipt_discrepancies` + update `expected_deliveries` | `test_execution_inventory.py::test_act_21_goods_receipt_discrepancy_atomic_and_integrity` |
| 22 | `FR-022` | `create_customer_complaint` | Insert `tasks_and_tickets` (`customer_complaint`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 23 | `FR-023` | `create_refund_approval_request` | Insert `operational_requests` (`Pending Approval`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 24 | `FR-024` | `create_roster_change_request` | Insert `operational_requests` (`Pending Approval`, `PLAN-02`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 25 | `FR-025` | `assign_shift_checklist` | Insert `tasks_and_tickets` (`checklist`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 26 | `FR-026` | `create_maintenance_ticket` | Insert `tasks_and_tickets` (`maintenance`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 27 | `FR-027` | `log_safety_incident` | Insert `tasks_and_tickets` (`safety_incident`) | `test_execution_ops.py::test_act_19_20_22_23_24_25_26_27_operations` |
| 28 | `FR-028` | `send_area_manager_summary` | Insert `mock_notifications` | `test_execution_lifecycle.py::test_act_28_area_manager_summary_mock` |
| 29 | `FR-029` | `update_or_close_task` | Update `tasks_and_tickets` (`Closed` / notes) | `test_execution_lifecycle.py::test_act_29_update_or_close_task_and_nonexistent_failure` |
| 30 | `FR-030` | `reschedule_or_escalate_task` | Update `tasks_and_tickets` + insert `mock_notifications` | `test_execution_lifecycle.py::test_act_30_reschedule_or_escalate_overdue_task_and_notify_owner` |

