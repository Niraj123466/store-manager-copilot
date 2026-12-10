"""Natural-language intent & entity parser for ExecutionAgent (Activities 11-30)."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta
from typing import Any

from agents.entity_resolver import DeterministicEntityResolver
from agents.memory import HybridMemoryContext
from config import TRUSTED_ACTOR_ID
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
from models.routing import ActivityId, CandidateParams, IntentClassification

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


def _resolve_staff(
    conn: sqlite3.Connection,
    store_id: str,
    message: str,
    ref_iso: str,
    memory_ctx: HybridMemoryContext | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Return (staff_id, staff_name, clarification_prompt)."""
    resolver = DeterministicEntityResolver(conn, store_id, TRUSTED_ACTOR_ID, ref_iso)
    explicit = _extract_id(r"\bSTF-\d+\b", message)
    if explicit:
        res = resolver.resolve_staff(staff_ref=explicit)
        if res.status == "resolved":
            return res.resolved_params["staff_id"], res.resolved_params["staff_name"], None
        return explicit, None, None  # Preserve invalid-ID error path in execution tools/tests

    res = resolver.resolve_staff(message=message, memory_ctx=memory_ctx)
    if res.status == "resolved":
        return res.resolved_params["staff_id"], res.resolved_params["staff_name"], None
    if res.status in ("ambiguous", "invalid"):
        return None, None, res.clarification_prompt
    return None, None, None


def _resolve_sku(
    conn: sqlite3.Connection,
    store_id: str,
    message: str,
    ref_iso: str,
    last_meta: dict[str, Any],
    memory_ctx: HybridMemoryContext | None = None,
) -> tuple[str | None, str | None]:
    """Return (product_id, clarification_prompt) preserving CL-16 ACT-05 rules."""
    explicit = _extract_id(r"\bSKU-\d+\b", message)
    if explicit:
        return explicit, None
    resolver = DeterministicEntityResolver(conn, store_id, TRUSTED_ACTOR_ID, ref_iso)
    res = resolver.resolve_product(
        message=message,
        last_meta=last_meta,
        memory_ctx=memory_ctx,
    )
    if res.status == "resolved":
        return res.resolved_params["product_id"], None
    if res.status in ("ambiguous", "invalid"):
        return None, res.clarification_prompt
    return None, None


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
    memory_ctx: HybridMemoryContext | None = None,
) -> tuple[str, dict[str, Any], str] | str | None:
    """Return (action_type, validated_payload, preview_summary), a clarification string, or None."""
    low = message.lower()
    sku, sku_clarify = _resolve_sku(conn, store_id, message, ref_iso, last_meta, memory_ctx=memory_ctx)
    staff_id, staff_name, staff_clarify = _resolve_staff(conn, store_id, message, ref_iso, memory_ctx=memory_ctx)
    ints = _extract_ints(message)
    floats = _extract_floats(message)
    del_id = _extract_id(r"\bDEL-\d+\b", message)
    tx_id = _extract_id(r"\bTX-\d+\b", message)
    task_id = _extract_id(r"\bTSK-\d+\b", message)
    due = _extract_date(message, ref_iso)

    # 11. Replenishment
    if "replenish" in low:
        if sku_clarify:
            return sku_clarify
        if staff_clarify:
            return staff_clarify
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
        if sku_clarify:
            return sku_clarify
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
        if sku_clarify:
            return sku_clarify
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
        if staff_clarify:
            return staff_clarify
        if sku_clarify:
            return sku_clarify
        if sku and not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        owner = staff_id or "STF-001"
        payload = StockCountInput(product_id=sku, category=None if sku else "Dairy", owner_staff_id=owner, due_date=due or ref_iso).model_dump(mode="json")
        target = sku or "Dairy category"
        return ("create_stock_count_task", payload, f"Assign physical stock count for {target} to {owner}")

    # 15. Stock investigation
    if "mismatch" in low or "investigation" in low or "investigate" in low:
        if sku_clarify:
            return sku_clarify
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
        if staff_clarify:
            return staff_clarify
        owner = staff_id or "STF-003"
        prio = _extract_priority(message)
        payload = CustomerComplaintInput(description=message.strip(), owner_staff_id=owner, priority=prio).model_dump(mode="json")
        return ("create_customer_complaint", payload, f"Create {prio.value} customer complaint ticket assigned to {owner}")

    # 16. Disposal request
    if "dispos" in low or "damaged" in low or "expired" in low:
        if sku_clarify:
            return sku_clarify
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
        if sku_clarify:
            return sku_clarify
        if staff_clarify:
            return staff_clarify
        if not sku:
            return "Which product SKU is the merchandising task for?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        owner = staff_id or "STF-006"
        payload = MerchandisingTaskInput(product_id=sku, owner_staff_id=owner, due_date=due or ref_iso, notes=message.strip()).model_dump(mode="json")
        return ("create_merchandising_task", payload, f"Assign shelf-refilling/merchandising for {sku} to {owner} (due {due or ref_iso})")

    # 18. Price label correction
    if "price label" in low or "price correction" in low or "shelf price" in low:
        if sku_clarify:
            return sku_clarify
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
        if sku_clarify:
            return sku_clarify
        if not sku:
            return "Which product SKU is this promotion/markdown request for?"
        if not _product_exists(conn, sku):
            return f"Product {sku} was not found."
        payload = PromotionRequestInput(product_id=sku, discount_description=message.strip(), effective_dates=f"{ref_iso}..{ref_iso}", reason=message.strip()).model_dump(mode="json")
        return ("create_promotion_request", payload, f"Raise promotion/markdown request for {sku} (Pending Approval)")

    # 21. Goods-receipt discrepancy (check before 20 so DEL-xxx discrepancy routes here)
    if "discrepancy" in low or "goods receipt" in low or "goods-receipt" in low:
        if sku_clarify:
            return sku_clarify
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
        if sku_clarify:
            return sku_clarify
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
        if staff_clarify:
            return staff_clarify
        if not staff_id:
            return "Which staff member (name or STF-xxx) is the roster change request for?"
        payload = RosterChangeInput(staff_id=staff_id, shift_date=due or ref_iso, requested_change=message.strip()).model_dump(mode="json")
        return ("create_roster_change_request", payload, f"Create roster change request for {staff_name or staff_id} on {due or ref_iso}")

    # 25. Opening / closing checklist
    if "checklist" in low:
        if staff_clarify:
            return staff_clarify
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
        if staff_clarify:
            return staff_clarify
        owner = staff_id or "STF-007"
        payload = SafetyIncidentInput(description=message.strip(), owner_staff_id=owner, location_detail="Sales floor").model_dump(mode="json")
        return ("log_safety_incident", payload, f"Log safety/housekeeping incident assigned to {staff_name or owner}")

    # 28. Area manager daily summary
    if "area manager" in low or "daily summary" in low or "performance summary" in low:
        payload = AreaManagerSummaryInput(recipient="Area Manager", notes=message.strip()).model_dump(mode="json")
        return ("send_area_manager_summary", payload, "Send mock daily performance summary to Area Manager")

    return None


def _collect_db_validated_entities(
    conn: sqlite3.Connection, store_id: str, payload: dict[str, Any]
) -> list[dict[str, Any]]:
    """Collect strictly DB-validated entity records from a validated execution payload."""
    entities: list[dict[str, Any]] = []
    pid = payload.get("product_id")
    if isinstance(pid, str):
        row = conn.execute(
            "SELECT product_id, name, category FROM products WHERE product_id = ? AND is_active = 1",
            (pid,),
        ).fetchone()
        if row is not None:
            entities.append(
                {
                    "kind": "product",
                    "id": row["product_id"],
                    "label": row["name"],
                    "category": row["category"],
                    "focus": "single",
                    "provenance": "db_validated",
                }
            )
    sid = payload.get("owner_staff_id") or payload.get("staff_id")
    if isinstance(sid, str):
        srow = conn.execute(
            "SELECT staff_id, name FROM staff_members WHERE staff_id = ? AND store_id = ?",
            (sid, store_id),
        ).fetchone()
        if srow is not None:
            entities.append(
                {"kind": "staff", "id": srow["staff_id"], "label": srow["name"], "provenance": "db_validated"}
            )
    did = payload.get("delivery_id")
    if isinstance(did, str):
        drow = conn.execute(
            "SELECT delivery_id, supplier_name FROM expected_deliveries WHERE delivery_id = ? AND store_id = ?",
            (did, store_id),
        ).fetchone()
        if drow is not None:
            entities.append(
                {
                    "kind": "delivery",
                    "id": drow["delivery_id"],
                    "label": f"{drow['delivery_id']} ({drow['supplier_name']})",
                    "provenance": "db_validated",
                }
            )
    tid = payload.get("task_id")
    if isinstance(tid, str):
        trow = conn.execute(
            "SELECT task_id, title FROM tasks_and_tickets WHERE task_id = ? AND store_id = ?",
            (tid, store_id),
        ).fetchone()
        if trow is not None:
            entities.append(
                {"kind": "task", "id": trow["task_id"], "label": trow["title"], "provenance": "db_validated"}
            )
    return entities


def parse_execution_intent_with_entities(
    *,
    conn: sqlite3.Connection,
    store_id: str,
    ref_iso: str,
    message: str,
    last_meta: dict[str, Any],
    memory_ctx: HybridMemoryContext | None = None,
) -> tuple[tuple[str, dict[str, Any], str] | str | None, list[dict[str, Any]]]:
    """Parse execution intent and return DB-validated entities for hybrid memory persistence."""
    parsed = parse_execution_intent(
        conn=conn,
        store_id=store_id,
        ref_iso=ref_iso,
        message=message,
        last_meta=last_meta,
        memory_ctx=memory_ctx,
    )
    if isinstance(parsed, tuple):
        _, payload, _ = parsed
        return parsed, _collect_db_validated_entities(conn, store_id, payload)
    return parsed, []


def _verified_int_from_message(candidate: int | None, message: str) -> int | None:
    """Prevent LLM-invented quantities by requiring numeric grounding in user input (TS-037)."""
    if candidate is None:
        return None
    msg_ints = _extract_ints(message)
    return candidate if candidate in msg_ints else None


def _verified_float_from_message(candidate: float | None, message: str) -> float | None:
    if candidate is None:
        return None
    msg_floats = _extract_floats(message)
    return candidate if any(abs(candidate - f) < 1e-6 for f in msg_floats) else None


def _ground_int(
    candidate: int | None,
    message: str,
    *,
    allow_zero: bool = True,
    index: int = 0,
) -> int | None:
    """Verify LLM int candidate against user input or extract explicit unmentioned int deterministically."""
    if _has_negative_number(message):
        return None
    msg_ints = _extract_ints(message)
    if candidate is not None:
        if candidate not in msg_ints or candidate > MAX_QTY:
            return None
        return candidate if (allow_zero or candidate > 0) else None
    if index >= len(msg_ints):
        return None
    if not allow_zero and 0 in msg_ints:
        return None
    val = msg_ints[index]
    if val > MAX_QTY:
        return None
    return val if (allow_zero or val > 0) else None


def _ground_float(
    candidate: float | None,
    message: str,
    *,
    positive: bool = False,
    index: int = 0,
) -> float | None:
    """Verify LLM float candidate against user input or extract explicit unmentioned float deterministically."""
    if _has_negative_number(message):
        return None
    msg_floats = _extract_floats(message)
    if candidate is not None:
        if not any(abs(candidate - f) < 1e-6 for f in msg_floats) or candidate > MAX_AMOUNT:
            return None
        return candidate if (not positive or candidate > 0.0) else None
    if index >= len(msg_floats):
        return None
    val = msg_floats[index]
    if val > MAX_AMOUNT:
        return None
    return val if (not positive or val > 0.0) else None


def build_execution_from_classification(
    *,
    conn: sqlite3.Connection,
    store_id: str,
    actor_id: str,
    ref_iso: str,
    message: str,
    classification: IntentClassification,
    last_meta: dict[str, Any],
    memory_ctx: HybridMemoryContext | None = None,
) -> tuple[str, dict[str, Any], str, list[dict[str, Any]]] | str:
    """Resolve entities & validate deterministic execution contracts for classified ACT-11..30."""
    act = classification.activity_id
    params = classification.extracted_params or CandidateParams()
    resolver = DeterministicEntityResolver(conn, store_id, actor_id, ref_iso)
    validated_entities: list[dict[str, Any]] = []

    def _resolve_prod(*, require_inv: bool = False) -> tuple[str | None, dict[str, Any], str | None]:
        res = resolver.resolve_product(
            product_ref=params.product_ref,
            message=message,
            last_meta=last_meta,
            memory_ctx=memory_ctx,
            require_inventory_row=require_inv,
        )
        if res.status != "resolved":
            return None, {}, res.clarification_prompt or "Which product SKU is this for?"
        for item in res.validated_memory_items:
            if item.get("kind") == "product":
                validated_entities.append({**item, "focus": "single"})
            else:
                validated_entities.append(item)
        return res.resolved_params["product_id"], res.resolved_params, None

    def _resolve_emp(default_id: str | None = None) -> tuple[str | None, str | None, str | None]:
        if params.staff_ref is None and default_id is not None:
            # Check if message explicitly mentions a staff member before using default
            msg_res = resolver.resolve_staff(message=message, memory_ctx=memory_ctx)
            if msg_res.status == "resolved":
                validated_entities.extend(msg_res.validated_memory_items)
                return msg_res.resolved_params["staff_id"], msg_res.resolved_params["staff_name"], None
            if msg_res.status == "ambiguous":
                return None, None, msg_res.clarification_prompt
            return default_id, default_id, None
        res = resolver.resolve_staff(staff_ref=params.staff_ref, message=message, memory_ctx=memory_ctx)
        if res.status != "resolved":
            return None, None, res.clarification_prompt or "Which staff member should be assigned?"
        validated_entities.extend(res.validated_memory_items)
        return res.resolved_params["staff_id"], res.resolved_params["staff_name"], None

    due = resolver.resolve_date_expression(params.due_date or params.date_expression) or _extract_date(message, ref_iso)

    if act == ActivityId.ACT_11:
        sku, prod_info, err = _resolve_prod(require_inv=True)
        if err or sku is None:
            return err or "Which product SKU should I create a replenishment task for?"
        if _has_negative_number(message) or 0 in _extract_ints(message):
            return f"Please specify a positive integer replenishment quantity (1–{MAX_QTY}) for {sku}."
        owner, owner_label, staff_err = _resolve_emp(default_id="STF-001")
        if staff_err or owner is None:
            return staff_err or "Which staff member should handle replenishment?"
        qty = _ground_int(params.quantity, message, allow_zero=False)
        qty_source = QuantitySource.MANAGER_PROVIDED
        if qty is None:
            target = prod_info.get("target_stock_level")
            avail = prod_info.get("available_qty")
            if target is not None and avail is not None and int(target) > int(avail):
                qty = int(target) - int(avail)
                qty_source = QuantitySource.TARGET_STOCK_CALCULATED
            else:
                return f"Please specify a positive integer replenishment quantity for {sku} (no valid target_stock_level above available stock)."
        payload = ReplenishmentInput(
            product_id=sku,
            quantity=qty,
            quantity_source=qty_source,
            owner_staff_id=owner,
            due_date=due,
            priority=params.priority or Severity.HIGH,
        ).model_dump(mode="json")
        return (
            "create_replenishment_task",
            payload,
            f"Assign replenishment of {qty}x {sku} ({qty_source.value}) to {owner_label}",
            validated_entities,
        )

    if act == ActivityId.ACT_12:
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU is this purchase requisition for?"
        qty = _ground_int(params.quantity, message, allow_zero=False)
        if qty is None or qty <= 0 or qty > MAX_QTY:
            return f"Please specify a positive integer purchase requisition quantity (1–{MAX_QTY}) for {sku}."
        reason = params.reason or message.strip()
        if len(reason) < 3:
            reason = f"Purchase requisition for {sku}"
        payload = PurchaseRequisitionInput(product_id=sku, quantity=qty, reason=reason).model_dump(mode="json")
        return ("create_purchase_requisition", payload, f"Raise purchase requisition for {qty}x {sku} (Pending Approval)", validated_entities)

    if act == ActivityId.ACT_13:
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU should be transferred?"
        qty = _ground_int(params.quantity, message, allow_zero=False)
        if qty is None or qty <= 0 or qty > MAX_QTY:
            return f"Please specify a positive integer transfer quantity (1–{MAX_QTY}) for {sku}."
        src = (params.source_location or "WH-002").upper()
        dst = (params.destination_location or store_id).upper()
        if src != "WH-002" or dst != store_id:
            return f"Stock transfers are only permitted from WH-002 to {store_id}."
        payload = StockTransferInput(
            source_location_id=src,
            destination_location_id=dst,
            product_id=sku,
            quantity=qty,
            reason=params.reason or "Store replenishment transfer",
        ).model_dump(mode="json")
        return ("create_stock_transfer_request", payload, f"Request transfer of {qty}x {sku} from {src} to {dst}", validated_entities)

    if act == ActivityId.ACT_14:
        sku = None
        cat = None
        if params.category:
            cat_res = resolver.resolve_category(category_ref=params.category, message=message, memory_ctx=memory_ctx)
            if cat_res.status != "resolved":
                return cat_res.clarification_prompt or "Which category should the stock count cover?"
            cat = cat_res.resolved_params["category"]
            validated_entities.extend(cat_res.validated_memory_items)
        else:
            sku, _, err = _resolve_prod()
            if err and params.product_ref:
                return err
            if sku is None:
                cat_res = resolver.resolve_category(message=message, memory_ctx=memory_ctx)
                cat = cat_res.resolved_params["category"] if cat_res.status == "resolved" else "Dairy"
        owner, _, staff_err = _resolve_emp(default_id="STF-001")
        if staff_err or owner is None:
            return staff_err or "Which staff member should perform the stock count?"
        payload = StockCountInput(product_id=sku, category=cat, owner_staff_id=owner, due_date=due or ref_iso).model_dump(mode="json")
        return ("create_stock_count_task", payload, f"Assign physical stock count for {sku or cat} to {owner}", validated_entities)

    if act == ActivityId.ACT_15:
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU has a stock mismatch to investigate?"
        phys = _ground_int(params.physical_count, message, index=0)
        sys_c = _ground_int(params.system_count, message, index=1)
        if phys is None or sys_c is None:
            return f"Please provide valid non-negative physical and system counts (0–{MAX_QTY}) for {sku}."
        payload = StockInvestigationInput(product_id=sku, physical_count=phys, system_count=sys_c, notes=params.notes or message.strip()).model_dump(mode="json")
        return ("create_stock_investigation", payload, f"Investigate stock mismatch for {sku} (physical={phys}, system={sys_c})", validated_entities)

    if act == ActivityId.ACT_16:
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU needs a disposal request?"
        qty = _ground_int(params.quantity, message, allow_zero=False)
        if qty is None or qty <= 0 or qty > MAX_QTY:
            return f"Please specify a positive integer disposal quantity (1–{MAX_QTY}) for {sku}."
        payload = DisposalRequestInput(product_id=sku, quantity=qty, reason=params.reason or message.strip()).model_dump(mode="json")
        return ("create_disposal_request", payload, f"Request disposal of {qty}x {sku} (Pending Approval)", validated_entities)

    if act == ActivityId.ACT_17:
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU is the merchandising task for?"
        owner, _, staff_err = _resolve_emp(default_id="STF-006")
        if staff_err or owner is None:
            return staff_err or "Which staff member should handle merchandising?"
        payload = MerchandisingTaskInput(product_id=sku, owner_staff_id=owner, due_date=due or ref_iso, notes=params.notes or message.strip()).model_dump(mode="json")
        return ("create_merchandising_task", payload, f"Assign shelf-refilling/merchandising for {sku} to {owner} (due {due or ref_iso})", validated_entities)

    if act == ActivityId.ACT_18:
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU has an incorrect shelf price label?"
        cur_p = _ground_float(params.current_label_price, message, index=0)
        exp_p = _ground_float(params.expected_price, message, index=1)
        if cur_p is None or exp_p is None:
            return f"Please provide valid non-negative current and expected prices (0–{MAX_AMOUNT}) for {sku}."
        payload = PriceCorrectionInput(product_id=sku, current_label_price=cur_p, expected_price=exp_p, reason=params.reason or "Incorrect shelf price label").model_dump(mode="json")
        return ("create_price_correction_request", payload, f"Request price label correction for {sku} ({cur_p} -> {exp_p})", validated_entities)

    if act == ActivityId.ACT_19:
        sku = None
        cat = None
        if params.category:
            cat_res = resolver.resolve_category(category_ref=params.category, message=message, memory_ctx=memory_ctx)
            if cat_res.status != "resolved":
                return cat_res.clarification_prompt or "Which category is this promotion for?"
            cat = cat_res.resolved_params["category"]
            validated_entities.extend(cat_res.validated_memory_items)
        else:
            sku, _, err = _resolve_prod()
            if err or sku is None:
                return err or "Which product SKU or category is this promotion/markdown request for?"
        payload = PromotionRequestInput(
            product_id=sku,
            category=cat,
            discount_description=params.discount_description or message.strip(),
            effective_dates=params.effective_dates or f"{ref_iso}..{ref_iso}",
            reason=params.reason or message.strip(),
        ).model_dump(mode="json")
        return ("create_promotion_request", payload, f"Raise promotion/markdown request for {sku or cat} (Pending Approval)", validated_entities)

    if act == ActivityId.ACT_20:
        d_res = resolver.resolve_delivery(delivery_ref=params.delivery_ref, message=message, memory_ctx=memory_ctx)
        if d_res.status != "resolved":
            return d_res.clarification_prompt or "Which delivery ID (DEL-xxx) should I follow up on?"
        validated_entities.extend(d_res.validated_memory_items)
        del_id = d_res.resolved_params["delivery_id"]
        payload = SupplierFollowupInput(delivery_id=del_id, message=params.notes or params.reason or message.strip()).model_dump(mode="json")
        return ("send_supplier_followup", payload, f"Send mock supplier follow-up for {del_id}", validated_entities)

    if act == ActivityId.ACT_21:
        d_res = resolver.resolve_delivery(delivery_ref=params.delivery_ref, message=message, memory_ctx=memory_ctx)
        if d_res.status != "resolved":
            return d_res.clarification_prompt or "Which delivery ID (DEL-xxx) has the discrepancy?"
        validated_entities.extend(d_res.validated_memory_items)
        del_id = d_res.resolved_params["delivery_id"]
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU has the goods-receipt discrepancy?"
        exp_q = _ground_int(params.expected_qty, message, index=0)
        rec_q = _ground_int(params.received_qty, message, index=1)
        if exp_q is None or rec_q is None:
            return "Please provide non-negative expected and received quantities."
        payload = GoodsReceiptDiscrepancyInput(
            delivery_id=del_id,
            product_id=sku,
            expected_qty=exp_q,
            received_qty=rec_q,
            issue_type=params.issue_type or "shortage",
            manager_notes=params.notes or message.strip(),
        ).model_dump(mode="json")
        return ("record_goods_receipt_discrepancy", payload, f"Record discrepancy on {del_id} for {sku} (expected {exp_q}, received {rec_q})", validated_entities)

    if act == ActivityId.ACT_22:
        owner, _, staff_err = _resolve_emp(default_id="STF-003")
        if staff_err or owner is None:
            return staff_err or "Which staff member should own this customer complaint?"
        prio = params.priority or _extract_priority(message)
        payload = CustomerComplaintInput(description=params.notes or params.reason or message.strip(), owner_staff_id=owner, priority=prio).model_dump(mode="json")
        return ("create_customer_complaint", payload, f"Create {prio.value} customer complaint ticket assigned to {owner}", validated_entities)

    if act == ActivityId.ACT_23:
        tx_res = resolver.resolve_transaction(transaction_ref=params.transaction_ref, message=message)
        if tx_res.status != "resolved":
            return tx_res.clarification_prompt or "Which transaction ID (TX-xxx) is this refund for?"
        sku, _, err = _resolve_prod()
        if err or sku is None:
            return err or "Which product SKU is this refund for?"
        amt = _ground_float(params.amount, message, positive=True)
        if amt is None or amt <= 0 or amt > MAX_AMOUNT:
            return f"Please provide a valid positive refund amount (<= {MAX_AMOUNT})."
        payload = RefundApprovalInput(
            transaction_id=tx_res.resolved_params["transaction_id"],
            product_id=sku,
            amount=amt,
            reason=params.reason or message.strip(),
        ).model_dump(mode="json")
        return ("create_refund_approval_request", payload, f"Raise refund approval for {tx_res.resolved_params['transaction_id']} ({sku}, amount {amt})", validated_entities)

    if act == ActivityId.ACT_24:
        staff_id, staff_name, staff_err = _resolve_emp(default_id=None)
        if staff_err or staff_id is None:
            return staff_err or "Which staff member (name or STF-xxx) is the roster change request for?"
        sdate = due or ref_iso
        payload = RosterChangeInput(staff_id=staff_id, shift_date=sdate, requested_change=params.notes or params.reason or message.strip()).model_dump(mode="json")
        return ("create_roster_change_request", payload, f"Create roster change request for {staff_name or staff_id} on {sdate}", validated_entities)

    if act == ActivityId.ACT_25:
        ctype = params.checklist_type or ("closing" if "closing" in message.lower() else "opening")
        owner, staff_name, staff_err = _resolve_emp(default_id="STF-003")
        if staff_err or owner is None:
            return staff_err or "Which staff member should be assigned the checklist?"
        sdate = due or ref_iso
        payload = ShiftChecklistInput(checklist_type=ctype, owner_staff_id=owner, shift_date=sdate).model_dump(mode="json")
        return ("assign_shift_checklist", payload, f"Assign {ctype} checklist to {staff_name or owner} for {sdate}", validated_entities)

    if act == ActivityId.ACT_26:
        prio = params.priority or _extract_priority(message)
        payload = MaintenanceTicketInput(issue=params.notes or params.reason or message.strip(), location_detail=params.location_detail or "Sales floor", priority=prio).model_dump(mode="json")
        return ("create_maintenance_ticket", payload, f"Create {prio.value} equipment maintenance ticket", validated_entities)

    if act == ActivityId.ACT_27:
        owner, staff_name, staff_err = _resolve_emp(default_id="STF-007")
        if staff_err or owner is None:
            return staff_err or "Which staff member should handle this safety incident?"
        payload = SafetyIncidentInput(description=params.notes or params.reason or message.strip(), owner_staff_id=owner, location_detail=params.location_detail or "Sales floor").model_dump(mode="json")
        return ("log_safety_incident", payload, f"Log safety/housekeeping incident assigned to {staff_name or owner}", validated_entities)

    if act == ActivityId.ACT_28:
        payload = AreaManagerSummaryInput(recipient=params.recipient or "Area Manager", notes=params.notes or message.strip()).model_dump(mode="json")
        return ("send_area_manager_summary", payload, "Send mock daily performance summary to Area Manager", validated_entities)

    if act == ActivityId.ACT_29:
        t_res = resolver.resolve_task(task_ref=params.task_ref, message=message, memory_ctx=memory_ctx)
        if t_res.status != "resolved":
            return t_res.clarification_prompt or "Which task ID (TSK-xxx) should I update?"
        validated_entities.extend(t_res.validated_memory_items)
        tid = t_res.resolved_params["task_id"]
        new_status = params.new_status or ("Closed" if any(w in message.lower() for w in ("close", "complete", "done")) else "In Progress")
        payload = UpdateOrCloseTaskInput(task_id=tid, new_status=new_status, completion_notes=params.notes or params.reason or message.strip()).model_dump(mode="json")
        return ("update_or_close_task", payload, f"Update {tid} to {new_status}", validated_entities)

    if act == ActivityId.ACT_30:
        t_res = resolver.resolve_task(task_ref=params.task_ref, message=message, memory_ctx=memory_ctx)
        if t_res.status != "resolved":
            return t_res.clarification_prompt or "Which overdue task ID (TSK-xxx) should I reschedule or escalate?"
        validated_entities.extend(t_res.validated_memory_items)
        tid = t_res.resolved_params["task_id"]
        task_act = params.task_action or ("escalate" if "escalate" in message.lower() else "reschedule")
        payload = RescheduleOrEscalateTaskInput(task_id=tid, action=task_act, new_due_date=due, reason=params.reason or params.notes or message.strip()).model_dump(mode="json")
        return ("reschedule_or_escalate_task", payload, f"{task_act.capitalize()} overdue task {tid} and notify owner", validated_entities)

    return "Please specify which store operational action you would like to perform."
