-- Store Manager Copilot SQLite Schema
-- Enforces foreign keys, domain enums, CHECK constraints, and action_id idempotency.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('primary', 'designated_secondary'))
);

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL CHECK (unit_price >= 0),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS inventory_balances (
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    available_qty INTEGER NOT NULL CHECK (available_qty >= 0),
    reorder_level INTEGER NOT NULL CHECK (reorder_level >= 0),
    target_stock_level INTEGER NULL CHECK (target_stock_level IS NULL OR target_stock_level >= 0),
    stock_age_days INTEGER NOT NULL DEFAULT 0 CHECK (stock_age_days >= 0),
    PRIMARY KEY (store_id, product_id)
);

CREATE TABLE IF NOT EXISTS pos_transactions (
    transaction_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    tx_date TEXT NOT NULL,
    tx_type TEXT NOT NULL CHECK (tx_type IN ('purchase', 'return')),
    product_id TEXT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    amount REAL NOT NULL CHECK (amount >= 0)
);

CREATE TABLE IF NOT EXISTS daily_sales_targets (
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    target_date TEXT NOT NULL,
    target_amount REAL NOT NULL CHECK (target_amount >= 0),
    PRIMARY KEY (store_id, target_date)
);

CREATE TABLE IF NOT EXISTS expected_deliveries (
    delivery_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    supplier_name TEXT NOT NULL,
    product_id TEXT NOT NULL REFERENCES products(product_id),
    expected_qty INTEGER NOT NULL CHECK (expected_qty > 0),
    expected_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'Pending', 'In Transit', 'Delayed', 'At Risk',
        'Delivered', 'Cancelled', 'Discrepancy Reported'
    )),
    severity TEXT NULL CHECK (severity IS NULL OR severity IN ('Critical', 'High', 'Medium', 'Low')),
    arrival_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (arrival_confirmed IN (0, 1))
);

CREATE TABLE IF NOT EXISTS goods_receipt_discrepancies (
    discrepancy_id TEXT PRIMARY KEY,
    delivery_id TEXT NOT NULL REFERENCES expected_deliveries(delivery_id),
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    expected_qty INTEGER NOT NULL CHECK (expected_qty >= 0),
    received_qty INTEGER NOT NULL CHECK (received_qty >= 0),
    difference INTEGER NOT NULL,
    issue_type TEXT NOT NULL,
    manager_notes TEXT NOT NULL,
    reporting_manager TEXT NOT NULL,
    reference_date TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff_members (
    staff_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    name TEXT NOT NULL,
    role TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shift_schedules (
    shift_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    shift_date TEXT NOT NULL,
    shift_window TEXT NOT NULL,
    required_coverage INTEGER NULL CHECK (required_coverage IS NULL OR required_coverage >= 0)
);

CREATE TABLE IF NOT EXISTS shift_assignments (
    shift_id TEXT NOT NULL REFERENCES shift_schedules(shift_id),
    staff_id TEXT NOT NULL REFERENCES staff_members(staff_id),
    availability_status TEXT NOT NULL CHECK (
        availability_status IN ('confirmed_available', 'leave', 'absent', 'unavailable')
    ),
    PRIMARY KEY (shift_id, staff_id)
);

CREATE TABLE IF NOT EXISTS tasks_and_tickets (
    task_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    record_type TEXT NOT NULL CHECK (record_type IN (
        'replenishment', 'stock_count', 'stock_investigation', 'merchandising',
        'customer_complaint', 'checklist', 'maintenance', 'safety_incident'
    )),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    product_id TEXT NULL REFERENCES products(product_id),
    quantity INTEGER NULL CHECK (quantity IS NULL OR quantity > 0),
    quantity_source TEXT NULL CHECK (
        quantity_source IS NULL OR quantity_source IN ('manager_provided', 'target_stock_calculated')
    ),
    owner_staff_id TEXT NULL REFERENCES staff_members(staff_id),
    priority TEXT NULL CHECK (priority IS NULL OR priority IN ('Critical', 'High', 'Medium', 'Low')),
    due_date TEXT NULL,
    location_detail TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('Open', 'In Progress', 'Escalated', 'Closed')),
    completion_notes TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS operational_requests (
    request_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    request_type TEXT NOT NULL CHECK (request_type IN (
        'purchase_requisition', 'stock_transfer', 'disposal',
        'price_label_correction', 'markdown_promotion',
        'refund_return', 'roster_change'
    )),
    source_location_id TEXT NULL REFERENCES stores(store_id),
    destination_location_id TEXT NULL REFERENCES stores(store_id),
    product_id TEXT NULL REFERENCES products(product_id),
    transaction_id TEXT NULL REFERENCES pos_transactions(transaction_id),
    staff_id TEXT NULL REFERENCES staff_members(staff_id),
    quantity INTEGER NULL CHECK (quantity IS NULL OR quantity > 0),
    reason TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Pending Approval')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_actions (
    action_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    actor_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    validated_payload_json TEXT NOT NULL,
    preview_summary TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'executed', 'failed')),
    reference_id TEXT NULL,
    outcome_json TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mock_notifications (
    notification_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    notification_type TEXT NOT NULL CHECK (
        notification_type IN ('supplier_followup', 'area_manager_summary', 'task_escalation')
    ),
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    related_ref_id TEXT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    event_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    store_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action_id TEXT NULL,
    event_type TEXT NOT NULL,
    operation TEXT NOT NULL,
    inputs_json TEXT NOT NULL,
    outcome TEXT NOT NULL,
    reference_id TEXT NULL
);

CREATE TABLE IF NOT EXISTS conversation_turns (
    turn_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_owners (
    session_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    actor_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);

