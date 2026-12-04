"""Strictly read-only store-scoped repositories for Insights Agent (FR-032, FR-034, CL-06)."""

from __future__ import annotations

import sqlite3
from typing import Any

from config import TRUSTED_STORE_ID


def _assert_authorized_store(store_id: str) -> None:
    if store_id != TRUSTED_STORE_ID:
        raise PermissionError(f"Unauthorized store access attempted for store_id={store_id!r}")


class ReadOnlyStoreRepository:
    """Provides strictly read-only queries scoped to STORE-001."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_pos_transactions(
        self, store_id: str, start_date: str, end_date: str
    ) -> list[dict[str, Any]]:
        _assert_authorized_store(store_id)
        rows = self._conn.execute(
            """SELECT transaction_id, store_id, tx_date, tx_type, product_id, quantity, amount
               FROM pos_transactions
               WHERE store_id = ? AND tx_date >= ? AND tx_date <= ?
               ORDER BY tx_date ASC, transaction_id ASC""",
            (store_id, start_date, end_date),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_sales_targets(
        self, store_id: str, start_date: str, end_date: str
    ) -> dict[str, float]:
        _assert_authorized_store(store_id)
        rows = self._conn.execute(
            """SELECT target_date, target_amount
               FROM daily_sales_targets
               WHERE store_id = ? AND target_date >= ? AND target_date <= ?""",
            (store_id, start_date, end_date),
        ).fetchall()
        return {r["target_date"]: float(r["target_amount"]) for r in rows}

    def get_products_with_inventory(
        self, store_id: str, include_inactive: bool = False
    ) -> list[dict[str, Any]]:
        _assert_authorized_store(store_id)
        where_active = "" if include_inactive else "AND p.is_active = 1"
        rows = self._conn.execute(
            f"""SELECT p.product_id, p.name, p.category, p.unit_price, p.is_active,
                       ib.available_qty, ib.reorder_level, ib.target_stock_level, ib.stock_age_days
                FROM products p
                JOIN inventory_balances ib
                  ON ib.product_id = p.product_id AND ib.store_id = ?
                WHERE 1=1 {where_active}
                ORDER BY p.product_id ASC""",
            (store_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_expected_deliveries(self, store_id: str) -> list[dict[str, Any]]:
        _assert_authorized_store(store_id)
        rows = self._conn.execute(
            """SELECT delivery_id, store_id, supplier_name, product_id, expected_qty,
                      expected_date, status, severity, arrival_confirmed
               FROM expected_deliveries
               WHERE store_id = ?
               ORDER BY expected_date ASC, delivery_id ASC""",
            (store_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_shifts_with_assignments(
        self, store_id: str, start_date: str, end_date: str
    ) -> list[dict[str, Any]]:
        _assert_authorized_store(store_id)
        shifts = self._conn.execute(
            """SELECT shift_id, store_id, shift_date, shift_window, required_coverage
               FROM shift_schedules
               WHERE store_id = ? AND shift_date >= ? AND shift_date <= ?
               ORDER BY shift_date ASC, shift_id ASC""",
            (store_id, start_date, end_date),
        ).fetchall()
        result: list[dict[str, Any]] = []
        for s in shifts:
            assigns = self._conn.execute(
                """SELECT sa.staff_id, sm.name, sa.availability_status
                   FROM shift_assignments sa
                   JOIN staff_members sm ON sm.staff_id = sa.staff_id
                   WHERE sa.shift_id = ?
                   ORDER BY sa.staff_id ASC""",
                (s["shift_id"],),
            ).fetchall()
            item = dict(s)
            item["assignments"] = [dict(a) for a in assigns]
            result.append(item)
        return result

    def get_open_tasks(self, store_id: str) -> list[dict[str, Any]]:
        _assert_authorized_store(store_id)
        rows = self._conn.execute(
            """SELECT task_id, store_id, record_type, title, description, product_id,
                      owner_staff_id, priority, due_date, location_detail, status
               FROM tasks_and_tickets
               WHERE store_id = ? AND status != 'Closed'
               ORDER BY task_id ASC""",
            (store_id,),
        ).fetchall()
        return [dict(r) for r in rows]

