"""Deterministic fictional dataset seeder (SC-007: >=14d POS, 15-30 SKUs, 5-10 staff)."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from db.connection import init_schema


def seed_database(conn: sqlite3.Connection, reference_date: date = date(2026, 12, 4)) -> None:
    """Populate deterministic fictional supermarket data idempotently if empty."""
    init_schema(conn)
    existing = conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0]
    if existing > 0:
        return

    # 1. Stores (STORE-001 primary, WH-002 designated secondary per CL-05)
    conn.executemany(
        "INSERT INTO stores (store_id, name, role) VALUES (?, ?, ?)",
        [
            ("STORE-001", "AINSERS Fresh Mart - Downtown", "primary"),
            ("WH-002", "AINSERS Central Distribution Warehouse", "designated_secondary"),
        ],
    )

    # 2. 18 Products (17 active + 1 inactive/discontinued for CL-10 testing)
    products = [
        ("SKU-001", "Whole Milk 1L", "Dairy", 2.50, 1),
        ("SKU-002", "Sourdough Bread 500g", "Bakery", 3.80, 1),
        ("SKU-003", "Organic Eggs 12ct", "Dairy", 5.20, 1),
        ("SKU-004", "Bananas 1kg", "Produce", 1.90, 1),
        ("SKU-005", "Gala Apples 1kg", "Produce", 3.40, 1),
        ("SKU-006", "Basmati Rice 5kg", "Pantry", 12.00, 1),
        ("SKU-007", "Olive Oil 750ml", "Pantry", 11.50, 1),
        ("SKU-008", "Arabica Coffee 250g", "Beverages", 8.90, 1),
        ("SKU-009", "Green Tea 25bags", "Beverages", 4.20, 1),
        ("SKU-010", "Greek Yogurt 500g", "Dairy", 4.60, 1),
        ("SKU-011", "Chicken Breast 500g", "Meat", 6.50, 1),
        ("SKU-012", "Atlantic Salmon 300g", "Seafood", 9.80, 1),
        ("SKU-013", "Sparkling Water 6pk", "Beverages", 5.00, 1),
        ("SKU-014", "Pasta Sauce 500g", "Pantry", 3.60, 1),
        ("SKU-015", "Dark Chocolate 100g", "Snacks", 3.20, 1),
        ("SKU-016", "Laundry Detergent 2L", "Household", 10.50, 1),
        ("SKU-017", "Truffle Salt 200g", "Pantry", 14.00, 1),
        ("SKU-018", "Seasonal Pumpkin Spice Tea", "Beverages", 4.50, 0),  # inactive
    ]
    conn.executemany(
        "INSERT INTO products (product_id, name, category, unit_price, is_active) VALUES (?, ?, ?, ?, ?)",
        products,
    )

    # 3. Inventory balances for STORE-001 (OOS, below reorder, overstocked DoS>30, slow-moving)
    #    and WH-002 (designated secondary)
    store_inventory = [
        ("STORE-001", "SKU-001", 0, 20, 60, 1),     # Out of stock, has target_stock_level
        ("STORE-001", "SKU-002", 8, 15, 40, 1),     # Below reorder, has target_stock_level
        ("STORE-001", "SKU-003", 10, 18, None, 2),  # Below reorder, NO target_stock_level (CL-11)
        ("STORE-001", "SKU-004", 45, 20, 60, 2),
        ("STORE-001", "SKU-005", 38, 15, 50, 3),
        ("STORE-001", "SKU-006", 180, 10, 40, 45),  # Overstocked (DoS > 30)
        ("STORE-001", "SKU-007", 25, 10, 30, 12),
        ("STORE-001", "SKU-008", 22, 10, 35, 10),
        ("STORE-001", "SKU-009", 40, 8, 25, 35),    # Slow-moving (<3 units in 14d)
        ("STORE-001", "SKU-010", 30, 12, 40, 4),
        ("STORE-001", "SKU-011", 18, 12, 30, 2),
        ("STORE-001", "SKU-012", 14, 10, 25, 2),
        ("STORE-001", "SKU-013", 50, 15, 60, 6),
        ("STORE-001", "SKU-014", 32, 12, 40, 8),
        ("STORE-001", "SKU-015", 28, 10, 35, 9),
        ("STORE-001", "SKU-016", 90, 8, 25, 40),    # Overstocked + slow-moving
        ("STORE-001", "SKU-017", 12, 0, None, 20),  # Zero sales & reorder_level=0 (CL-01 edge)
        ("STORE-001", "SKU-018", 5, 0, None, 60),   # Inactive
    ]
    wh_inventory = [
        ("WH-002", pid, 200, 30, 300, 5) for pid, *_ in products if pid != "SKU-018"
    ]
    conn.executemany(
        """INSERT INTO inventory_balances
           (store_id, product_id, available_qty, reorder_level, target_stock_level, stock_age_days)
           VALUES (?, ?, ?, ?, ?, ?)""",
        store_inventory + wh_inventory,
    )

    # 4. 14 days of POS transactions [reference_date - 14 .. reference_date - 1] + daily targets
    tx_rows = []
    target_rows = []
    tx_seq = 1
    for days_ago in range(14, 0, -1):
        d = (reference_date - timedelta(days=days_ago)).isoformat()
        target_rows.append(("STORE-001", d, 1200.0))

        # High-velocity staples
        daily_purchases = [
            ("SKU-001", 18, 2.50),
            ("SKU-002", 14, 3.80),
            ("SKU-003", 12, 5.20),
            ("SKU-004", 20, 1.90),
            ("SKU-005", 10, 3.40),
            ("SKU-008", 6, 8.90),
            ("SKU-010", 8, 4.60),
            ("SKU-011", 7, 6.50),
            ("SKU-013", 9, 5.00),
            ("SKU-014", 5, 3.60),
            ("SKU-015", 5, 3.20),
        ]
        if days_ago % 2 == 0:
            daily_purchases.append(("SKU-006", 1, 12.00))  # 7 units in 14d (0.5/day -> DoS 360d)
            daily_purchases.append(("SKU-007", 2, 11.50))
            daily_purchases.append(("SKU-012", 3, 9.80))
        if days_ago == 10:
            daily_purchases.append(("SKU-009", 1, 4.20))  # Slow-moving: 1 unit in 14d
        if days_ago == 12:
            daily_purchases.append(("SKU-016", 1, 10.50)) # Slow-moving: 1 unit in 14d

        for pid, qty, price in daily_purchases:
            tx_rows.append((f"TX-{tx_seq:04d}", "STORE-001", d, "purchase", pid, qty, round(qty * price, 2)))
            tx_seq += 1

    # Returns: SKU-012 has unusually high returns (e.g., 6 returned out of 21 sold = 28.6%)
    d_yest = (reference_date - timedelta(days=1)).isoformat()
    d_3ago = (reference_date - timedelta(days=3)).isoformat()
    tx_rows.extend([
        (f"TX-{tx_seq:04d}", "STORE-001", d_yest, "return", "SKU-012", 4, 39.20),
        (f"TX-{tx_seq + 1:04d}", "STORE-001", d_3ago, "return", "SKU-012", 2, 19.60),
        (f"TX-{tx_seq + 2:04d}", "STORE-001", d_yest, "return", "SKU-008", 1, 8.90),
    ])

    conn.executemany(
        """INSERT INTO pos_transactions
           (transaction_id, store_id, tx_date, tx_type, product_id, quantity, amount)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        tx_rows,
    )
    conn.executemany(
        "INSERT INTO daily_sales_targets (store_id, target_date, target_amount) VALUES (?, ?, ?)",
        target_rows,
    )

    # 5. Expected Deliveries (Overdue, At Risk, On Track, Delivered)
    conn.executemany(
        """INSERT INTO expected_deliveries
           (delivery_id, store_id, supplier_name, product_id, expected_qty, expected_date, status, severity, arrival_confirmed)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            ("DEL-001", "STORE-001", "FreshDairy Co", "SKU-001", 40, (reference_date - timedelta(days=1)).isoformat(), "In Transit", "Critical", 0),
            ("DEL-002", "STORE-001", "Artisan Bakehouse", "SKU-002", 30, reference_date.isoformat(), "Pending", "High", 0),
            ("DEL-003", "STORE-001", "Global Foods", "SKU-007", 20, (reference_date + timedelta(days=2)).isoformat(), "Delayed", "Medium", 0),
            ("DEL-004", "STORE-001", "OceanCatch", "SKU-012", 25, (reference_date + timedelta(days=3)).isoformat(), "In Transit", "Low", 1),
            ("DEL-005", "STORE-001", "FarmDirect", "SKU-004", 50, (reference_date - timedelta(days=2)).isoformat(), "Delivered", "Low", 1),
        ],
    )

    # 6. Staff (7 staff members, within 5-10) & Shifts (today + next 6 days)
    conn.executemany(
        "INSERT INTO staff_members (staff_id, store_id, name, role) VALUES (?, ?, ?, ?)",
        [
            ("STF-001", "STORE-001", "Ravi Kumar", "Stock Associate"),
            ("STF-002", "STORE-001", "Anita Sharma", "Cashier"),
            ("STF-003", "STORE-001", "Vikram Patel", "Shift Supervisor"),
            ("STF-004", "STORE-001", "Priya Nair", "Cashier"),
            ("STF-005", "STORE-001", "Arjun Mehta", "Receiving Clerk"),
            ("STF-006", "STORE-001", "Neha Verma", "Stock Associate"),
            ("STF-007", "STORE-001", "Karan Singh", "Maintenance Tech"),
        ],
    )
    today_iso = reference_date.isoformat()
    tmrw_iso = (reference_date + timedelta(days=1)).isoformat()
    conn.executemany(
        "INSERT INTO shift_schedules (shift_id, store_id, shift_date, shift_window, required_coverage) VALUES (?, ?, ?, ?, ?)",
        [
            ("SHF-001", "STORE-001", today_iso, "06:00-14:00", 4),  # Understaffed today (2 available + 1 leave)
            ("SHF-002", "STORE-001", today_iso, "14:00-22:00", 3),  # Adequately staffed (3)
            ("SHF-003", "STORE-001", tmrw_iso, "06:00-14:00", 4),   # Understaffed tomorrow (3)
        ],
    )
    conn.executemany(
        "INSERT INTO shift_assignments (shift_id, staff_id, availability_status) VALUES (?, ?, ?)",
        [
            ("SHF-001", "STF-001", "confirmed_available"),
            ("SHF-001", "STF-002", "confirmed_available"),
            ("SHF-001", "STF-003", "leave"),
            ("SHF-002", "STF-004", "confirmed_available"),
            ("SHF-002", "STF-005", "confirmed_available"),
            ("SHF-002", "STF-006", "confirmed_available"),
            ("SHF-003", "STF-001", "confirmed_available"),
            ("SHF-003", "STF-002", "confirmed_available"),
            ("SHF-003", "STF-003", "confirmed_available"),
        ],
    )

    # 7. Seeded open/overdue tasks for Activity 10, 29, 30
    now_iso = f"{today_iso}T08:00:00Z"
    conn.executemany(
        """INSERT INTO tasks_and_tickets
           (task_id, store_id, record_type, title, description, product_id, quantity, quantity_source,
            owner_staff_id, priority, due_date, location_detail, status, completion_notes, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            ("TSK-001", "STORE-001", "safety_incident", "Wet floor near dairy aisle", "Clean spill and place caution sign", None, None, None, "STF-007", "High", today_iso, "Aisle 3", "Open", None, now_iso, now_iso),
            ("TSK-002", "STORE-001", "maintenance", "Freezer unit #2 temperature drift", "Inspect compressor seal", None, None, None, "STF-007", "Critical", (reference_date - timedelta(days=1)).isoformat(), "Frozen Section", "Open", None, now_iso, now_iso),
            ("TSK-003", "STORE-001", "customer_complaint", "Damaged bread packaging reported", "Follow up with customer", "SKU-002", None, None, "STF-003", "Medium", today_iso, "Customer Desk", "Open", None, now_iso, now_iso),
            ("TSK-004", "STORE-001", "merchandising", "Refresh end-cap display", "Restock beverages end-cap", "SKU-013", None, None, "STF-006", "Low", (reference_date - timedelta(days=2)).isoformat(), "Aisle 5", "Open", None, now_iso, now_iso),
        ],
    )
    conn.commit()

