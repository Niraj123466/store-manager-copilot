"""Natural-language intent & entity parser for ExecutionAgent (Activities 11-30)."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta
from typing import Any

from models.contracts import (
    AreaManagerSummaryInput,
    CustomerComplaintInput,
    DisposalRequestInput,
    GoodsReceiptDiscrepancyInput,
    MaintenanceTicketInput,
    MerchandisingTaskInput,
    PriceCorrectionInput,
    PromotionRequestInput,
    PurchaseRequisitionInput,
    RefundApprovalInput,
    ReplenishmentInput,
    RescheduleOrEscalateTaskInput,
    RosterChangeInput,
    SafetyIncidentInput,
    Severity,
    ShiftChecklistInput,
    StockCountInput,
    StockInvestigationInput,
    StockTransferInput,
    SupplierFollowupInput,
    UpdateOrCloseTaskInput,
)
from models.domain import QuantitySource

MAX_QTY = 100_000
MAX_AMOUNT = 100_000.0


def _clean_for_numbers(message: str) -> str:
    cleaned = re.sub(r"\b[A-Z]+-\d+\b", " ", message, flags=re.IGNORECASE)
    return re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", cleaned)


def _has_negative_number(message: str) -> bool:
    return bool(re.search(r"(?<!\w)-\d+(?:\.\d+)?\b", _clean_for_numbers(message)))


def _extract_id(pattern: str, message: str) -> str | None:
    m = re.search(pattern, message, re.IGNORECASE)
    return m.group(0).upper() if m else None


def _extract_ints(message: str) -> list[int]:
    return [int(n) for n in re.findall(r"\b\d+\b", _clean_for_numbers(message))]


def _extract_floats(message: str) -> list[float]:
    return [float(n) for n in re.findall(r"\b\d+(?:\.\d+)?\b", _clean_for_numbers(message))]


def _product_exists(conn: sqlite3.Connection, product_id: str) -> bool:
    return conn.execute("SELECT 1 FROM products WHERE product_id = ?", (product_id,)).fetchone() is not None


def _delivery_exists(conn: sqlite3.Connection, store_id: str, delivery_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM expected_deliveries WHERE delivery_id = ? AND store_id = ?",
            (delivery_id, store_id),
        ).fetchone()
        is not None
    )


def _transaction_exists(conn: sqlite3.Connection, store_id: str, transaction_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM pos_transactions WHERE transaction_id = ? AND store_id = ?",
            (transaction_id, store_id),
        ).fetchone()
        is not None
    )


def _task_exists(conn: sqlite3.Connection, store_id: str, task_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM tasks_and_tickets WHERE task_id = ? AND store_id = ?",
            (task_id, store_id),
        ).fetchone()
        is not None
    )


def _extract_transfer_quantity(message: str) -> tuple[int | None, str | None]:
    """Extract a standalone transfer quantity without reading digits from IDs or dates."""
    cleaned = re.sub(r"\b[A-Z]+-\d+\b", " ", message, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", cleaned)
    if re.search(r"(?<!\w)-\d+\b", cleaned):
        return (None, "negative")
    nums = [int(n) for n in re.findall(r"\b\d+\b", cleaned)]
    if not nums:
        return (None, "missing")
    if nums[0] <= 0:
        return (None, "non_positive")
    return (nums[0], None)


def _extract_transfer_locations(message: str, default_dst: str) -> tuple[str | None, str | None, str | None]:
    """Parse explicit 'from <LOC>' and 'to <LOC>' regardless of phrase order."""
    from_matches = re.findall(r"\bfrom\s+((?:WH|STORE)-\d+)\b", message, flags=re.IGNORECASE)
    to_matches = re.findall(r"\bto\s+((?:WH|STORE)-\d+)\b", message, flags=re.IGNORECASE)
    all_locs = [m.upper() for m in re.findall(r"\b(?:WH|STORE)-\d+\b", message, flags=re.IGNORECASE)]

    if len(from_matches) > 1 or len(to_matches) > 1:
        return (None, None, "Please specify a single 'from <location>' and 'to <location>' (only WH-002 to STORE-001 is permitted).")

    explicit_count = len(from_matches) + len(to_matches)
    if len(all_locs) > explicit_count:
        return (None, None, "Transfer locations are ambiguous. Please specify 'from <location>' and 'to <location>' (only WH-002 to STORE-001 is permitted).")

    src = from_matches[0].upper() if from_matches else "WH-002"
    dst = to_matches[0].upper() if to_matches else default_dst
    return (src, dst, None)


def _extract_date(message: str, ref_iso: str) -> str | None:
    m = re.search(r"\b\d{4}-\d{2}-\d{2}\b", message)
    if m:
        return m.group(0)
    ref = date.fromisoformat(ref_iso)
    low = message.lower()
    if "tomorrow" in low:
        return (ref + timedelta(days=1)).isoformat()
    if "today" in low:
        return ref.isoformat()
    return None


def _resolve_staff(conn: sqlite3.Connection, store_id: str, message: str) -> tuple[str | None, str | None]:
    explicit = _extract_id(r"\bSTF-\d+\b", message)
    if explicit:
        row = conn.execute(
            "SELECT staff_id, name FROM staff_members WHERE store_id = ? AND staff_id = ?",
            (store_id, explicit),
        ).fetchone()
        return (row["staff_id"], row["name"]) if row else (explicit, None)
    low = message.lower()
    rows = conn.execute("SELECT staff_id, name FROM staff_members WHERE store_id = ?", (store_id,)).fetchall()
    for r in rows:
        first = r["name"].split()[0].lower()
        if re.search(rf"\b{re.escape(first)}\b", low) or r["name"].lower() in low:
            return r["staff_id"], r["name"]
    return None, None


def _resolve_sku(
    conn: sqlite3.Connection, store_id: str, message: str, last_meta: dict[str, Any]
) -> str | None:
    explicit = _extract_id(r"\bSKU-\d+\b", message)
    if explicit:
        return explicit
    low = message.lower()
    for r in conn.execute("SELECT product_id, name FROM products").fetchall():
        if r["name"].lower() in low:
            return r["product_id"]
    if last_meta.get("activity") == "ACT-05":
        prev = last_meta.get("insight_data", {})
        items = prev.get("out_of_stock", []) + prev.get("below_reorder_level", [])
        if items:
            lowest = min(items, key=lambda x: (int(x["available_qty"]), x["product_id"]))
            return lowest["product_id"]
    if last_meta.get("activity") == "ACT-05-followup":
        item = last_meta.get("insight_data", {}).get("follow_up_item")
        if item:
            return item["product_id"]
    return None


def _extract_priority(message: str) -> Severity:
    low = message.lower()
    if "critical" in low:
        return Severity.CRITICAL
    if "medium" in low:
        return Severity.MEDIUM
    if "low" in low:
        return Severity.LOW
    return Severity.HIGH


def parse_execution_intent(
    *,
    conn: sqlite3.Connection,
    store_id: str,
    ref_iso: str,
    message: str,
    last_meta: dict[str, Any],
) -> tuple[str, dict[str, Any], str] | str | None:
    """Return (action_type, validated_payload, preview_summary), a clarification string, or None."""
    low = message.lower()
    sku = _resolve_sku(conn, store_id, message, last_meta)
    staff_id, staff_name = _resolve_staff(conn, store_id, message)
    ints = _extract_ints(message)
    floats = _extract_floats(message)
    del_id = _extract_id(r"\bDEL-\d+\b", message)
    tx_id = _extract_id(r"\bTX-\d+\b", message)
    task_id = _extract_id(r"\bTSK-\d+\b", message)
    due = _extract_date(message, ref_iso)

    # 11. Replenishment
    if "replenish" in low:
        if not sku:
            return "Which product SKU should I create a replenishment task for?"
        if _has_negative_number(message) or 0 in ints:
            return f"Please specify a positive integer replenishment quantity (1–{MAX_QTY}) for {sku}."
        row = conn.execute(
            "SELECT available_qty, target_stock_level FROM inventory_balances WHERE store_id = ? AND product_id = ?",
            (store_id, sku),
        ).fetchone()
        if row is None:
            return f"Product {sku} was not found in {store_id}."
        qty = next((n for n in ints if n > 0), None)
        if qty is not None and qty > MAX_QTY:
            return f"Please specify a replenishment quantity between 1 and {MAX_QTY} for {sku}."
        qty_source = QuantitySource.MANAGER_PROVIDED
        if qty is None:
            target, avail = row["target_stock_level"], row["available_qty"]
            if target is not None and int(target) > int(avail):
                qty = int(target) - int(avail)
                qty_source = QuantitySource.TARGET_STOCK_CALCULATED
            else:
                return f"Please specify a positive integer replenishment quantity for {sku} (no valid target_stock_level above available stock)."
        owner = staff_id or "STF-001"
        owner_label = staff_name or owner
        payload = ReplenishmentInput(product_id=sku, quantity=qty, quantity_source=qty_source, owner_staff_id=owner).model_dump(mode="json")
        return ("create_replenishment_task", payload, f"Assign replenishment of {qty}x {sku} ({qty_source.value}) to {owner_label}")

    # 12. Purchase requisition
    if "purchase requisition" in low or "requisition" in low:
        if not sku:
            return "Which product SKU is this purchase requisition for?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        if _has_negative_number(message) or 0 in ints:
            return f"Please specify a positive integer purchase requisition quantity (1–{MAX_QTY}) for {sku}."
        qty = next((n for n in ints if n > 0), None)
        if qty is None or qty > MAX_QTY:
            return f"Please specify a purchase requisition quantity between 1 and {MAX_QTY} for {sku}."
        payload = PurchaseRequisitionInput(product_id=sku, quantity=qty, reason=message.strip()).model_dump(mode="json")
        return ("create_purchase_requisition", payload, f"Raise purchase requisition for {qty}x {sku} (Pending Approval)")

    # 13. Stock transfer
    if "transfer" in low:
        if not sku:
            return "Which product SKU should be transferred?"
        prod_row = conn.execute("SELECT 1 FROM products WHERE product_id = ?", (sku,)).fetchone()
        if prod_row is None:
            return f"Product {sku} was not found."
        qty, qty_err = _extract_transfer_quantity(message)
        if qty_err in ("negative", "non_positive"):
            return f"Please specify a positive integer transfer quantity for {sku}."
        if qty is None:
            return f"Please specify the transfer quantity for {sku}."
        src, dst, loc_err = _extract_transfer_locations(message, store_id)
        if loc_err is not None or src is None or dst is None:
            return loc_err or "Please specify transfer locations clearly."
        if src != "WH-002" or dst != store_id:
            return f"Stock transfers are only permitted from WH-002 to {store_id}."
        payload = StockTransferInput(
            source_location_id=src,
            destination_location_id=dst,
            product_id=sku,
            quantity=qty,
        ).model_dump(mode="json")
        return ("create_stock_transfer_request", payload, f"Request transfer of {qty}x {sku} from {src} to {dst}")

    # 14. Stock count
    if "stock count" in low or "stock-count" in low or "cycle count" in low:
        if sku and not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        owner = staff_id or "STF-001"
        payload = StockCountInput(product_id=sku, category=None if sku else "Dairy", owner_staff_id=owner, due_date=due or ref_iso).model_dump(mode="json")
        target = sku or "Dairy category"
        return ("create_stock_count_task", payload, f"Assign physical stock count for {target} to {owner}")

    # 15. Stock investigation
    if "mismatch" in low or "investigation" in low or "investigate" in low:
        if not sku:
            return "Which product SKU has a stock mismatch to investigate?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        if _has_negative_number(message) or len(ints) < 2 or ints[0] > MAX_QTY or ints[1] > MAX_QTY:
            return f"Please provide valid non-negative physical and system counts (0–{MAX_QTY}) for {sku}."
        payload = StockInvestigationInput(product_id=sku, physical_count=ints[0], system_count=ints[1], notes=message.strip()).model_dump(mode="json")
        return ("create_stock_investigation", payload, f"Investigate stock mismatch for {sku} (physical={ints[0]}, system={ints[1]})")

    # 22. Customer complaint (check before "damaged" disposal keyword)
    if "complaint" in low:
        owner = staff_id or "STF-003"
        prio = _extract_priority(message)
        payload = CustomerComplaintInput(description=message.strip(), owner_staff_id=owner, priority=prio).model_dump(mode="json")
        return ("create_customer_complaint", payload, f"Create {prio.value} customer complaint ticket assigned to {owner}")

    # 16. Disposal request
    if "dispos" in low or "damaged" in low or "expired" in low:
        if not sku:
            return "Which product SKU needs a disposal request?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        if _has_negative_number(message) or 0 in ints:
            return f"Please specify a positive integer disposal quantity (1–{MAX_QTY}) for {sku}."
        qty = next((n for n in ints if n > 0), None)
        if qty is None or qty > MAX_QTY:
            return f"Please specify a disposal quantity between 1 and {MAX_QTY} for {sku}."
        payload = DisposalRequestInput(product_id=sku, quantity=qty, reason=message.strip()).model_dump(mode="json")
        return ("create_disposal_request", payload, f"Request disposal of {qty}x {sku} (Pending Approval)")

    # 17. Merchandising / shelf-refilling
    if "shelf-refill" in low or "shelf refill" in low or "merchandising" in low or "facing" in low:
        if not sku:
            return "Which product SKU is the merchandising task for?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        owner = staff_id or "STF-006"
        payload = MerchandisingTaskInput(product_id=sku, owner_staff_id=owner, due_date=due or ref_iso, notes=message.strip()).model_dump(mode="json")
        return ("create_merchandising_task", payload, f"Assign shelf-refilling/merchandising for {sku} to {owner} (due {due or ref_iso})")

    # 18. Price label correction
    if "price label" in low or "price correction" in low or "shelf price" in low:
        if not sku:
            return "Which product SKU has an incorrect shelf price label?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        if _has_negative_number(message) or len(floats) < 2 or floats[0] > MAX_AMOUNT or floats[1] > MAX_AMOUNT:
            return f"Please provide valid non-negative current and expected prices (0–{MAX_AMOUNT}) for {sku}."
        payload = PriceCorrectionInput(product_id=sku, current_label_price=floats[0], expected_price=floats[1], reason=message.strip()).model_dump(mode="json")
        return ("create_price_correction_request", payload, f"Request price label correction for {sku} ({floats[0]} -> {floats[1]})")

    # 19. Promotion / markdown
    if "promotion" in low or "markdown" in low or "discount" in low:
        if not sku:
            return "Which product SKU is this promotion/markdown request for?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        payload = PromotionRequestInput(product_id=sku, discount_description=message.strip(), effective_dates=f"{ref_iso}..{ref_iso}", reason=message.strip()).model_dump(mode="json")
        return ("create_promotion_request", payload, f"Raise promotion/markdown request for {sku} (Pending Approval)")

    # 21. Goods-receipt discrepancy (check before 20 so DEL-xxx discrepancy routes here)
    if "discrepancy" in low or "goods receipt" in low or "goods-receipt" in low:
        if not del_id or not sku or len(ints) < 2:
            return "Please provide delivery ID (DEL-xxx), product SKU (SKU-xxx), expected qty, and received qty."
        if not _delivery_exists(conn, store_id, del_id):
            return f"Delivery {del_id} was not found in {store_id}."
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        if _has_negative_number(message) or ints[0] > MAX_QTY or ints[1] > MAX_QTY:
            return f"Please provide valid non-negative expected and received quantities (0–{MAX_QTY})."
        payload = GoodsReceiptDiscrepancyInput(delivery_id=del_id, product_id=sku, expected_qty=ints[0], received_qty=ints[1], issue_type="shortage", manager_notes=message.strip()).model_dump(mode="json")
        return ("record_goods_receipt_discrepancy", payload, f"Record discrepancy on {del_id} for {sku} (expected {ints[0]}, received {ints[1]})")

    # 20. Supplier follow-up
    if "supplier" in low or ("follow" in low and del_id):
        if not del_id:
            return "Which delivery ID (DEL-xxx) should I follow up with the supplier on?"
        if not _delivery_exists(conn, store_id, del_id):
            return f"Delivery {del_id} was not found in {store_id}."
        payload = SupplierFollowupInput(delivery_id=del_id, message=message.strip()).model_dump(mode="json")
        return ("send_supplier_followup", payload, f"Send mock supplier follow-up for {del_id}")

    # 23. Refund / return approval
    if "refund" in low or "return approval" in low:
        if not tx_id or not sku or not floats:
            return "Please provide transaction ID (TX-xxx), product SKU (SKU-xxx), and refund amount."
        if not _transaction_exists(conn, store_id, tx_id):
            return f"Transaction {tx_id} was not found in {store_id}."
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        if _has_negative_number(message) or floats[0] <= 0 or floats[0] > MAX_AMOUNT:
            return f"Please provide a valid positive refund amount (<= {MAX_AMOUNT})."
        payload = RefundApprovalInput(transaction_id=tx_id, product_id=sku, amount=floats[0], reason=message.strip()).model_dump(mode="json")
        return ("create_refund_approval_request", payload, f"Raise refund approval for {tx_id} ({sku}, amount {floats[0]})")

    # 24. Roster change / shift coverage
    if "roster" in low or "shift coverage" in low or "swap shift" in low:
        if not staff_id:
            return "Which staff member (name or STF-xxx) is the roster change request for?"
        payload = RosterChangeInput(staff_id=staff_id, shift_date=due or ref_iso, requested_change=message.strip()).model_dump(mode="json")
        return ("create_roster_change_request", payload, f"Create roster change request for {staff_name or staff_id} on {due or ref_iso}")

    # 25. Opening / closing checklist
    if "checklist" in low:
        ctype = "closing" if "closing" in low else "opening"
        owner = staff_id or "STF-003"
        payload = ShiftChecklistInput(checklist_type=ctype, owner_staff_id=owner, shift_date=due or ref_iso).model_dump(mode="json")
        return ("assign_shift_checklist", payload, f"Assign {ctype} checklist to {staff_name or owner} for {due or ref_iso}")

    # 29. Update or close task (check before keyword triggers when TSK-xxx is present)
    if ("close" in low or "update" in low or "complete" in low) and task_id:
        if not _task_exists(conn, store_id, task_id):
            return f"Task {task_id} was not found in {store_id}."
        new_status = "Closed" if "close" in low or "complete" in low else "In Progress"
        payload = UpdateOrCloseTaskInput(task_id=task_id, new_status=new_status, completion_notes=message.strip()).model_dump(mode="json")
        return ("update_or_close_task", payload, f"Update {task_id} to {new_status}")

    # 30. Reschedule or escalate overdue task
    if ("reschedule" in low or "escalate" in low) and task_id:
        if not _task_exists(conn, store_id, task_id):
            return f"Task {task_id} was not found in {store_id}."
        act = "escalate" if "escalate" in low else "reschedule"
        payload = RescheduleOrEscalateTaskInput(task_id=task_id, action=act, new_due_date=due, reason=message.strip()).model_dump(mode="json")
        return ("reschedule_or_escalate_task", payload, f"{act.capitalize()} overdue task {task_id} and notify owner")

    # 26. Equipment maintenance
    if "maintenance" in low or "freezer" in low or "equipment" in low:
        prio = _extract_priority(message)
        payload = MaintenanceTicketInput(issue=message.strip(), location_detail="Sales floor", priority=prio).model_dump(mode="json")
        return ("create_maintenance_ticket", payload, f"Create {prio.value} equipment maintenance ticket")

    # 27. Safety / housekeeping incident
    if "safety" in low or "housekeeping" in low or "spill" in low or "incident" in low:
        owner = staff_id or "STF-007"
        payload = SafetyIncidentInput(description=message.strip(), owner_staff_id=owner, location_detail="Sales floor").model_dump(mode="json")
        return ("log_safety_incident", payload, f"Log safety/housekeeping incident assigned to {staff_name or owner}")

    # 28. Area manager daily summary
    if "area manager" in low or "daily summary" in low or "performance summary" in low:
        payload = AreaManagerSummaryInput(recipient="Area Manager", notes=message.strip()).model_dump(mode="json")
        return ("send_area_manager_summary", payload, "Send mock daily performance summary to Area Manager")

    return None
