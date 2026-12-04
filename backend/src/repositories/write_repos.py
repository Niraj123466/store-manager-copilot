"""Store-scoped SQLite write repositories for Execution tools (FR-011..FR-030)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any

from config import TRUSTED_SECONDARY_LOCATION_ID, TRUSTED_STORE_ID
from db.connection import immediate_transaction


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _assert_store(store_id: str) -> None:
    if store_id != TRUSTED_STORE_ID:
        raise PermissionError(f"Unauthorized store write attempted for store_id={store_id!r}")


class WriteStoreRepository:
    """Validated write persistence for tasks, operational requests, discrepancies, and notifications."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _assert_product_exists(self, product_id: str) -> None:
        row = self._conn.execute("SELECT 1 FROM products WHERE product_id = ?", (product_id,)).fetchone()
        if row is None:
            raise ValueError(f"Invalid product_id: {product_id!r}")

    def _assert_staff_in_store(self, store_id: str, staff_id: str) -> None:
        row = self._conn.execute(
            "SELECT 1 FROM staff_members WHERE staff_id = ? AND store_id = ?",
            (staff_id, store_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"Invalid staff_id {staff_id!r} for store {store_id!r}")

    def create_task_or_ticket(
        self,
        *,
        store_id: str,
        record_type: str,
        title: str,
        description: str,
        product_id: str | None = None,
        quantity: int | None = None,
        quantity_source: str | None = None,
        owner_staff_id: str | None = None,
        priority: str | None = "Medium",
        due_date: str | None = None,
        location_detail: str | None = None,
    ) -> dict[str, Any]:
        _assert_store(store_id)
        if product_id is not None:
            self._assert_product_exists(product_id)
        if owner_staff_id is not None:
            self._assert_staff_in_store(store_id, owner_staff_id)
        task_id = f"TSK-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now_iso()
        with immediate_transaction(self._conn):
            self._conn.execute(
                """INSERT INTO tasks_and_tickets
                   (task_id, store_id, record_type, title, description, product_id, quantity,
                    quantity_source, owner_staff_id, priority, due_date, location_detail,
                    status, completion_notes, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Open', NULL, ?, ?)""",
                (
                    task_id,
                    store_id,
                    record_type,
                    title,
                    description,
                    product_id,
                    quantity,
                    quantity_source,
                    owner_staff_id,
                    priority,
                    due_date,
                    location_detail,
                    now,
                    now,
                ),
            )
        row = self._conn.execute("SELECT * FROM tasks_and_tickets WHERE task_id = ?", (task_id,)).fetchone()
        return dict(row)

    def create_operational_request(
        self,
        *,
        store_id: str,
        request_type: str,
        reason: str,
        payload: dict[str, Any],
        source_location_id: str | None = None,
        destination_location_id: str | None = None,
        product_id: str | None = None,
        transaction_id: str | None = None,
        staff_id: str | None = None,
        quantity: int | None = None,
    ) -> dict[str, Any]:
        _assert_store(store_id)
        if request_type == "stock_transfer" and (
            source_location_id != TRUSTED_SECONDARY_LOCATION_ID
            or destination_location_id != TRUSTED_STORE_ID
        ):
            raise PermissionError(
                f"Stock transfer only permitted from {TRUSTED_SECONDARY_LOCATION_ID} to {TRUSTED_STORE_ID}"
            )
        if product_id is not None:
            self._assert_product_exists(product_id)
        if staff_id is not None:
            self._assert_staff_in_store(store_id, staff_id)
        if transaction_id is not None:
            tx = self._conn.execute(
                "SELECT 1 FROM pos_transactions WHERE transaction_id = ? AND store_id = ?",
                (transaction_id, store_id),
            ).fetchone()
            if tx is None:
                raise ValueError(f"Invalid transaction_id {transaction_id!r} for store {store_id!r}")

        req_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now_iso()
        with immediate_transaction(self._conn):
            self._conn.execute(
                """INSERT INTO operational_requests
                   (request_id, store_id, request_type, source_location_id, destination_location_id,
                    product_id, transaction_id, staff_id, quantity, reason, payload_json, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending Approval', ?)""",
                (
                    req_id,
                    store_id,
                    request_type,
                    source_location_id,
                    destination_location_id,
                    product_id,
                    transaction_id,
                    staff_id,
                    quantity,
                    reason,
                    json.dumps(payload, sort_keys=True),
                    now,
                ),
            )
        row = self._conn.execute("SELECT * FROM operational_requests WHERE request_id = ?", (req_id,)).fetchone()
        return dict(row)

    def record_goods_receipt_discrepancy(
        self,
        *,
        store_id: str,
        delivery_id: str,
        product_id: str,
        expected_qty: int,
        received_qty: int,
        issue_type: str,
        manager_notes: str,
        reporting_manager: str,
        reference_date: str,
    ) -> dict[str, Any]:
        """Atomic CL-13 transaction: insert discrepancy + set delivery to Discrepancy Reported."""
        _assert_store(store_id)
        self._assert_product_exists(product_id)
        if expected_qty < 0 or received_qty < 0:
            raise ValueError("Quantities must be non-negative")

        discrepancy_id = f"DISC-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now_iso()
        difference = received_qty - expected_qty

        with immediate_transaction(self._conn):
            delivery = self._conn.execute(
                "SELECT delivery_id, store_id, product_id, expected_qty FROM expected_deliveries WHERE delivery_id = ?",
                (delivery_id,),
            ).fetchone()
            if delivery is None:
                raise ValueError(f"Delivery {delivery_id!r} not found")
            if delivery["store_id"] != store_id:
                raise PermissionError(f"Delivery {delivery_id!r} does not belong to {store_id}")
            if delivery["product_id"] != product_id:
                raise ValueError(f"Product {product_id!r} does not match delivery product {delivery['product_id']!r}")
            if int(delivery["expected_qty"]) != expected_qty:
                raise ValueError(
                    f"expected_qty ({expected_qty}) does not match delivery expected_qty ({delivery['expected_qty']})"
                )

            self._conn.execute(
                """INSERT INTO goods_receipt_discrepancies
                   (discrepancy_id, delivery_id, store_id, product_id, expected_qty, received_qty,
                    difference, issue_type, manager_notes, reporting_manager, reference_date, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    discrepancy_id,
                    delivery_id,
                    store_id,
                    product_id,
                    expected_qty,
                    received_qty,
                    difference,
                    issue_type,
                    manager_notes,
                    reporting_manager,
                    reference_date,
                    now,
                ),
            )
            self._conn.execute(
                "UPDATE expected_deliveries SET status = 'Discrepancy Reported' WHERE delivery_id = ? AND store_id = ?",
                (delivery_id, store_id),
            )

        disc_row = self._conn.execute(
            "SELECT * FROM goods_receipt_discrepancies WHERE discrepancy_id = ?", (discrepancy_id,)
        ).fetchone()
        del_row = self._conn.execute(
            "SELECT status FROM expected_deliveries WHERE delivery_id = ?", (delivery_id,)
        ).fetchone()
        if disc_row is None or del_row is None or del_row["status"] != "Discrepancy Reported":
            raise RuntimeError("Post-write verification failed for goods receipt discrepancy")
        return {**dict(disc_row), "delivery_status": del_row["status"]}

    def create_mock_notification(
        self,
        *,
        store_id: str,
        notification_type: str,
        recipient: str,
        subject: str,
        body: str,
        related_ref_id: str | None = None,
    ) -> dict[str, Any]:
        _assert_store(store_id)
        if notification_type == "supplier_followup" and related_ref_id is not None:
            d = self._conn.execute(
                "SELECT 1 FROM expected_deliveries WHERE delivery_id = ? AND store_id = ?",
                (related_ref_id, store_id),
            ).fetchone()
            if d is None:
                raise ValueError(f"Delivery {related_ref_id!r} not found in {store_id}")
        nid = f"NTF-{uuid.uuid4().hex[:8].upper()}"
        now = _utc_now_iso()
        with immediate_transaction(self._conn):
            self._conn.execute(
                """INSERT INTO mock_notifications
                   (notification_id, store_id, notification_type, recipient, subject, body, related_ref_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (nid, store_id, notification_type, recipient, subject, body, related_ref_id, now),
            )
        row = self._conn.execute("SELECT * FROM mock_notifications WHERE notification_id = ?", (nid,)).fetchone()
        return dict(row)

    def update_or_close_task(
        self,
        *,
        store_id: str,
        task_id: str,
        new_status: str,
        completion_notes: str,
    ) -> dict[str, Any]:
        _assert_store(store_id)
        now = _utc_now_iso()
        with immediate_transaction(self._conn):
            row = self._conn.execute(
                "SELECT * FROM tasks_and_tickets WHERE task_id = ? AND store_id = ?",
                (task_id, store_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"Task {task_id!r} not found in {store_id}")
            if row["status"] == "Closed":
                raise ValueError(f"Task {task_id!r} is already Closed")
            self._conn.execute(
                """UPDATE tasks_and_tickets
                   SET status = ?, completion_notes = ?, updated_at = ?
                   WHERE task_id = ? AND store_id = ?""",
                (new_status, completion_notes, now, task_id, store_id),
            )
        updated = self._conn.execute("SELECT * FROM tasks_and_tickets WHERE task_id = ?", (task_id,)).fetchone()
        return dict(updated)

    def reschedule_or_escalate_task(
        self,
        *,
        store_id: str,
        task_id: str,
        action: str,
        new_due_date: str | None,
        reason: str,
    ) -> dict[str, Any]:
        _assert_store(store_id)
        now = _utc_now_iso()
        nid = f"NTF-{uuid.uuid4().hex[:8].upper()}"
        with immediate_transaction(self._conn):
            row = self._conn.execute(
                "SELECT * FROM tasks_and_tickets WHERE task_id = ? AND store_id = ?",
                (task_id, store_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"Task {task_id!r} not found in {store_id}")
            if row["status"] == "Closed":
                raise ValueError(f"Closed task {task_id!r} cannot be rescheduled or escalated")
            if action == "reschedule":
                if not new_due_date:
                    raise ValueError("new_due_date is required when action='reschedule'")
                self._conn.execute(
                    "UPDATE tasks_and_tickets SET due_date = ?, updated_at = ? WHERE task_id = ? AND store_id = ?",
                    (new_due_date, now, task_id, store_id),
                )
            else:
                self._conn.execute(
                    "UPDATE tasks_and_tickets SET status = 'Escalated', updated_at = ? WHERE task_id = ? AND store_id = ?",
                    (now, task_id, store_id),
                )
            recipient = row["owner_staff_id"] or "Store Supervisor"
            self._conn.execute(
                """INSERT INTO mock_notifications
                   (notification_id, store_id, notification_type, recipient, subject, body, related_ref_id, created_at)
                   VALUES (?, ?, 'task_escalation', ?, ?, ?, ?, ?)""",
                (
                    nid,
                    store_id,
                    recipient,
                    f"Task {task_id} {action}d",
                    f"Reason: {reason}" + (f" | New due date: {new_due_date}" if new_due_date else ""),
                    task_id,
                    now,
                ),
            )
        updated = self._conn.execute("SELECT * FROM tasks_and_tickets WHERE task_id = ?", (task_id,)).fetchone()
        return {**dict(updated), "notification_id": nid}
