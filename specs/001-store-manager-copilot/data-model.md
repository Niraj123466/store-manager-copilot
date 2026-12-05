# Data Model: Store Manager Copilot

**Feature**: `001-store-manager-copilot` | **Storage**: SQLite (`PRAGMA foreign_keys = ON`)

## Core Entities & Constraints

### 1. `Store` (`stores`)
- `Store.store_id` (TEXT PK): Canonical store identifier (`STORE-001` primary, `WH-002` designated secondary).
- `Store.name` (TEXT NOT NULL): Human-readable location name.
- `Store.role` (TEXT NOT NULL, ENUM `('primary', 'designated_secondary')`): Authorization role.

### 2. `Product` (`products` & `inventory_balances`)
- `Product.product_id` (TEXT PK): SKU identifier (e.g., `SKU-001`..`SKU-020`).
- `Product.name` (TEXT NOT NULL)
- `Product.category` (TEXT NOT NULL)
- `Product.unit_price` (REAL NOT NULL, CHECK `>= 0`)
- `Product.is_active` (INTEGER NOT NULL, DEFAULT `1`, ENUM `(0, 1)`): Active vs. inactive/discontinued (`CL-10`).
- `InventoryBalance.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `InventoryBalance.product_id` (TEXT FK -> `products.product_id`, NOT NULL)
- `InventoryBalance.available_qty` (INTEGER NOT NULL, CHECK `>= 0`)
- `InventoryBalance.reorder_level` (INTEGER NOT NULL, CHECK `>= 0`)
- `InventoryBalance.target_stock_level` (INTEGER NULL, CHECK `target_stock_level IS NULL OR target_stock_level >= 0`): Optional approved target for `CL-11` (`FR-011`).
- `InventoryBalance.stock_age_days` (INTEGER NOT NULL, CHECK `>= 0`)
- PK: `(store_id, product_id)`.

### 3. `POSTransaction` (`pos_transactions`) & `DailySalesTarget` (`daily_sales_targets`)
- `POSTransaction.transaction_id` (TEXT PK)
- `POSTransaction.store_id` (TEXT FK -> `stores.store_id`, NOT NULL, `STORE-001`)
- `POSTransaction.tx_date` (TEXT NOT NULL, ISO `YYYY-MM-DD`): Purchase transaction date or return processing date (`CL-09`).
- `POSTransaction.tx_type` (TEXT NOT NULL, ENUM `('purchase', 'return')`)
- `POSTransaction.product_id` (TEXT FK -> `products.product_id`, NULLABLE only to test incomplete attribution disclosure per `CL-09`, normally NOT NULL)
- `POSTransaction.quantity` (INTEGER NOT NULL, CHECK `> 0`)
- `POSTransaction.amount` (REAL NOT NULL, CHECK `>= 0`): Gross sale amount for `purchase`, return amount for `return`.
- `DailySalesTarget.store_id` (TEXT FK -> `stores.store_id`)
- `DailySalesTarget.target_date` (TEXT NOT NULL, ISO `YYYY-MM-DD`)
- `DailySalesTarget.target_amount` (REAL NOT NULL, CHECK `>= 0`)
- PK: `(store_id, target_date)`.

### 4. `ExpectedDelivery` (`expected_deliveries`) & `GoodsReceiptDiscrepancy` (`goods_receipt_discrepancies`)
- `ExpectedDelivery.delivery_id` (TEXT PK)
- `ExpectedDelivery.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `ExpectedDelivery.supplier_name` (TEXT NOT NULL)
- `ExpectedDelivery.product_id` (TEXT FK -> `products.product_id`, NOT NULL)
- `ExpectedDelivery.expected_qty` (INTEGER NOT NULL, CHECK `> 0`)
- `ExpectedDelivery.expected_date` (TEXT NOT NULL, ISO `YYYY-MM-DD`)
- `ExpectedDelivery.status` (TEXT NOT NULL, ENUM `('Pending', 'In Transit', 'Delayed', 'At Risk', 'Delivered', 'Cancelled', 'Discrepancy Reported')`)
- `ExpectedDelivery.severity` (TEXT NULL, ENUM `('Critical', 'High', 'Medium', 'Low')`)
- `ExpectedDelivery.arrival_confirmed` (INTEGER NOT NULL, DEFAULT `0`, ENUM `(0, 1)`)
- `GoodsReceiptDiscrepancy.discrepancy_id` (TEXT PK, returned as `ref_id`)
- `GoodsReceiptDiscrepancy.delivery_id` (TEXT FK -> `expected_deliveries.delivery_id`, NOT NULL)
- `GoodsReceiptDiscrepancy.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `GoodsReceiptDiscrepancy.product_id` (TEXT FK -> `products.product_id`, NOT NULL; MUST match `expected_deliveries.product_id`)
- `GoodsReceiptDiscrepancy.expected_qty` (INTEGER NOT NULL, CHECK `>= 0`; MUST equal `expected_deliveries.expected_qty`)
- `GoodsReceiptDiscrepancy.received_qty` (INTEGER NOT NULL, CHECK `>= 0`)
- `GoodsReceiptDiscrepancy.difference` (INTEGER NOT NULL): Always `received_qty - expected_qty` (`CL-13`).
- `GoodsReceiptDiscrepancy.issue_type` (TEXT NOT NULL)
- `GoodsReceiptDiscrepancy.manager_notes` (TEXT NOT NULL)
- `GoodsReceiptDiscrepancy.reporting_manager` (TEXT NOT NULL)
- `GoodsReceiptDiscrepancy.reference_date` (TEXT NOT NULL, ISO `YYYY-MM-DD`)

### 5. `StaffMember` (`staff_members`) & `ShiftSchedule` (`shift_schedules`)
- `StaffMember.staff_id` (TEXT PK)
- `StaffMember.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `StaffMember.name` (TEXT NOT NULL)
- `StaffMember.role` (TEXT NOT NULL)
- `ShiftSchedule.shift_id` (TEXT PK)
- `ShiftSchedule.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `ShiftSchedule.shift_date` (TEXT NOT NULL, ISO `YYYY-MM-DD`)
- `ShiftSchedule.shift_window` (TEXT NOT NULL, e.g., `06:00-14:00`)
- `ShiftSchedule.required_coverage` (INTEGER NULL, CHECK `required_coverage IS NULL OR required_coverage >= 0`)
- `ShiftAssignment` (`shift_assignments`): `shift_id` (FK), `staff_id` (FK), `availability_status` (ENUM `('confirmed_available', 'leave', 'absent', 'unavailable')`).

### 6. `TaskOrTicket` (`tasks_and_tickets`)
Covers Activities 11, 14, 15, 17, 22, 25, 26, 27, 29, 30:
- `TaskOrTicket.task_id` (TEXT PK)
- `TaskOrTicket.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `TaskOrTicket.record_type` (TEXT NOT NULL, ENUM `('replenishment', 'stock_count', 'stock_investigation', 'merchandising', 'customer_complaint', 'checklist', 'maintenance', 'safety_incident')`)
- `TaskOrTicket.title` (TEXT NOT NULL)
- `TaskOrTicket.description` (TEXT NOT NULL)
- `TaskOrTicket.product_id` (TEXT FK -> `products.product_id`, NULLABLE)
- `TaskOrTicket.quantity` (INTEGER NULL, CHECK `quantity IS NULL OR quantity > 0`)
- `TaskOrTicket.quantity_source` (TEXT NULL, ENUM `('manager_provided', 'target_stock_calculated')`): Required for replenishment (`CL-11`).
- `TaskOrTicket.owner_staff_id` (TEXT FK -> `staff_members.staff_id`, NULLABLE)
- `TaskOrTicket.priority` (TEXT NULL, ENUM `('Critical', 'High', 'Medium', 'Low')`)
- `TaskOrTicket.due_date` (TEXT NULL, ISO `YYYY-MM-DD`)
- `TaskOrTicket.location_detail` (TEXT NULL)
- `TaskOrTicket.status` (TEXT NOT NULL, ENUM `('Open', 'In Progress', 'Escalated', 'Closed')`)
- `TaskOrTicket.completion_notes` (TEXT NULL)

### 7. `ApprovalRequestRecord` (`operational_requests`)
Covers downstream-approval requests (`CL-12`: Activities 12, 13, 16, 18, 19, 23, 24):
- `OperationalRequest.request_id` (TEXT PK)
- `OperationalRequest.store_id` (TEXT FK -> `stores.store_id`, NOT NULL)
- `OperationalRequest.request_type` (TEXT NOT NULL, ENUM `('purchase_requisition', 'stock_transfer', 'disposal', 'price_label_correction', 'markdown_promotion', 'refund_return', 'roster_change')`)
- `OperationalRequest.source_location_id` (TEXT NULL, `WH-002` for `stock_transfer`)
- `OperationalRequest.destination_location_id` (TEXT NULL, `STORE-001` for `stock_transfer`)
- `OperationalRequest.product_id` (TEXT FK -> `products.product_id`, NULLABLE)
- `OperationalRequest.transaction_id` (TEXT FK -> `pos_transactions.transaction_id`, NULLABLE)
- `OperationalRequest.staff_id` (TEXT FK -> `staff_members.staff_id`, NULLABLE)
- `OperationalRequest.quantity` (INTEGER NULL, CHECK `quantity IS NULL OR quantity > 0`)
- `OperationalRequest.reason` (TEXT NOT NULL)
- `OperationalRequest.payload_json` (TEXT NOT NULL)
- `OperationalRequest.status` (TEXT NOT NULL, ENUM `('Pending Approval')` at creation — `Requested` and `Pending Approval` in `CL-12` are equivalent labels, with `Pending Approval` standardized as the canonical persisted initial state; no automatic transition to downstream `Approved`/`Executed` in copilot v1)

### 8. `PendingAction` (`pending_actions`), `MockNotification` (`mock_notifications`), `AuditLogEntry` (`audit_logs`), `ConversationTurn` (`conversation_turns`), `SessionOwner` (`session_owners`)
- `PendingAction.action_id` (TEXT PK — mandatory unique idempotency key per `CL-07`)
- `PendingAction.store_id` (TEXT NOT NULL)
- `PendingAction.actor_id` (TEXT NOT NULL, `MGR-001`)
- `PendingAction.action_type` (TEXT NOT NULL)
- `PendingAction.validated_payload_json` (TEXT NOT NULL)
- `PendingAction.preview_summary` (TEXT NOT NULL)
- `PendingAction.status` (TEXT NOT NULL, ENUM `('pending', 'approved', 'rejected', 'executed', 'failed')`)
  - Allowed transitions: `pending -> approved -> executed | failed` (claimed atomically via `UPDATE ... WHERE action_id = ? AND status = 'pending'` to prevent concurrent double-execution) and `pending -> rejected`. `rejected`, `executed`, and `failed` are terminal states.
- `PendingAction.reference_id` (TEXT NULL)
- `PendingAction.outcome_json` (TEXT NULL)
- `MockNotification.notification_id` (TEXT PK) — covers Activities 20, 28, 30.
- `AuditLogEntry.event_id` (TEXT PK), `timestamp`, `store_id`, `actor_id`, `action_id`, `event_type`, `operation`, `inputs_json`, `outcome`, `reference_id` (append-only; zero secrets).
- `ConversationTurn.turn_id` (INTEGER PK AUTOINCREMENT), `session_id`, `role`, `content`, `metadata_json`, `created_at`.
- `SessionOwner.session_id` (TEXT PK), `store_id` (TEXT FK -> `stores.store_id`, NOT NULL), `actor_id` (TEXT NOT NULL), `created_at` (TEXT NOT NULL) — binds each chat session to its creating `(store_id, actor_id)` to prevent cross-actor/cross-store session hijacking.

