"""Validated execution write tools for ExecutionAgent (FR-011..FR-030, FR-040)."""

from __future__ import annotations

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
    ShiftChecklistInput,
    StockCountInput,
    StockInvestigationInput,
    StockTransferInput,
    SupplierFollowupInput,
    ToolResult,
    UpdateOrCloseTaskInput,
)
from repositories.write_repos import WriteStoreRepository


class ExecutionToolkit:
    """Dispatches validated execution tools using trusted server-side store_id, actor_id, and reference_date."""

    def __init__(
        self,
        write_repo: WriteStoreRepository,
        store_id: str,
        actor_id: str,
        reference_date_iso: str,
    ) -> None:
        self._repo = write_repo
        self._store_id = store_id
        self._actor_id = actor_id
        self._ref_iso = reference_date_iso

    def dispatch(self, action_type: str, payload: dict[str, Any], action_id: str) -> ToolResult:
        try:
            if action_type == "create_replenishment_task":
                data = ReplenishmentInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="replenishment",
                    title=f"Replenish {data.quantity}x {data.product_id}",
                    description=f"Replenishment ({data.quantity_source.value}) for {data.product_id}",
                    product_id=data.product_id,
                    quantity=data.quantity,
                    quantity_source=data.quantity_source.value,
                    owner_staff_id=data.owner_staff_id,
                    priority=data.priority.value,
                    due_date=data.due_date,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "create_purchase_requisition":
                data = PurchaseRequisitionInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="purchase_requisition",
                    reason=data.reason,
                    payload=data.model_dump(mode="json"),
                    product_id=data.product_id,
                    quantity=data.quantity,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "create_stock_transfer_request":
                data = StockTransferInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="stock_transfer",
                    reason=data.reason,
                    payload=data.model_dump(mode="json"),
                    source_location_id=data.source_location_id,
                    destination_location_id=data.destination_location_id,
                    product_id=data.product_id,
                    quantity=data.quantity,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "create_stock_count_task":
                data = StockCountInput(**payload)
                target = data.product_id or data.category or "Store inventory"
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="stock_count",
                    title=f"Physical stock count: {target}",
                    description=f"Verify physical stock count for {target}",
                    product_id=data.product_id,
                    owner_staff_id=data.owner_staff_id,
                    priority="Medium",
                    due_date=data.due_date,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "create_stock_investigation":
                data = StockInvestigationInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="stock_investigation",
                    title=f"Stock mismatch investigation: {data.product_id}",
                    description=f"Physical={data.physical_count}, System={data.system_count}. {data.notes}",
                    product_id=data.product_id,
                    priority="High",
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "create_disposal_request":
                data = DisposalRequestInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="disposal",
                    reason=data.reason,
                    payload=data.model_dump(mode="json"),
                    product_id=data.product_id,
                    quantity=data.quantity,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "create_merchandising_task":
                data = MerchandisingTaskInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="merchandising",
                    title=f"Shelf refill / merchandising: {data.product_id}",
                    description=data.notes,
                    product_id=data.product_id,
                    owner_staff_id=data.owner_staff_id,
                    priority="Medium",
                    due_date=data.due_date,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "create_price_correction_request":
                data = PriceCorrectionInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="price_label_correction",
                    reason=data.reason,
                    payload=data.model_dump(mode="json"),
                    product_id=data.product_id,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "record_goods_receipt_discrepancy":
                data = GoodsReceiptDiscrepancyInput(**payload)
                rec = self._repo.record_goods_receipt_discrepancy(
                    store_id=self._store_id,
                    delivery_id=data.delivery_id,
                    product_id=data.product_id,
                    expected_qty=data.expected_qty,
                    received_qty=data.received_qty,
                    issue_type=data.issue_type,
                    manager_notes=data.manager_notes,
                    reporting_manager=self._actor_id,
                    reference_date=self._ref_iso,
                )
                return ToolResult(
                    ok=True,
                    reference_id=rec["discrepancy_id"],
                    status=rec["delivery_status"],
                    record=rec,
                )

            if action_type == "create_promotion_request":
                data = PromotionRequestInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="markdown_promotion",
                    reason=data.reason,
                    payload=data.model_dump(mode="json"),
                    product_id=data.product_id,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "send_supplier_followup":
                data = SupplierFollowupInput(**payload)
                rec = self._repo.create_mock_notification(
                    store_id=self._store_id,
                    notification_type="supplier_followup",
                    recipient=f"Supplier ({data.delivery_id})",
                    subject=f"Follow-up for delayed delivery {data.delivery_id}",
                    body=data.message,
                    related_ref_id=data.delivery_id,
                )
                return ToolResult(ok=True, reference_id=rec["notification_id"], status="Sent (Mock)", record=rec)

            if action_type == "create_customer_complaint":
                data = CustomerComplaintInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="customer_complaint",
                    title="Customer complaint",
                    description=data.description,
                    owner_staff_id=data.owner_staff_id,
                    priority=data.priority.value,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "create_refund_approval_request":
                data = RefundApprovalInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="refund_return",
                    reason=data.reason,
                    payload=data.model_dump(mode="json"),
                    product_id=data.product_id,
                    transaction_id=data.transaction_id,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "create_roster_change_request":
                data = RosterChangeInput(**payload)
                rec = self._repo.create_operational_request(
                    store_id=self._store_id,
                    request_type="roster_change",
                    reason=data.requested_change,
                    payload=data.model_dump(mode="json"),
                    staff_id=data.staff_id,
                )
                return ToolResult(ok=True, reference_id=rec["request_id"], status=rec["status"], record=rec)

            if action_type == "assign_shift_checklist":
                data = ShiftChecklistInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="checklist",
                    title=f"{data.checklist_type.title()} checklist ({data.shift_date})",
                    description=f"Complete {data.checklist_type} store checklist for {data.shift_date}",
                    owner_staff_id=data.owner_staff_id,
                    priority="Medium",
                    due_date=data.shift_date,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "create_maintenance_ticket":
                data = MaintenanceTicketInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="maintenance",
                    title=f"Maintenance: {data.location_detail}",
                    description=data.issue,
                    priority=data.priority.value,
                    location_detail=data.location_detail,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "log_safety_incident":
                data = SafetyIncidentInput(**payload)
                rec = self._repo.create_task_or_ticket(
                    store_id=self._store_id,
                    record_type="safety_incident",
                    title=f"Safety/Housekeeping incident: {data.location_detail}",
                    description=data.description,
                    owner_staff_id=data.owner_staff_id,
                    priority="Critical",
                    location_detail=data.location_detail,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "send_area_manager_summary":
                data = AreaManagerSummaryInput(**payload)
                rec = self._repo.create_mock_notification(
                    store_id=self._store_id,
                    notification_type="area_manager_summary",
                    recipient=data.recipient,
                    subject=f"Daily Performance Summary ({self._store_id}, {self._ref_iso})",
                    body=data.notes or f"Deterministic daily summary for {self._store_id} as of {self._ref_iso}.",
                )
                return ToolResult(ok=True, reference_id=rec["notification_id"], status="Sent (Mock)", record=rec)

            if action_type == "update_or_close_task":
                data = UpdateOrCloseTaskInput(**payload)
                rec = self._repo.update_or_close_task(
                    store_id=self._store_id,
                    task_id=data.task_id,
                    new_status=data.new_status,
                    completion_notes=data.completion_notes,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            if action_type == "reschedule_or_escalate_task":
                data = RescheduleOrEscalateTaskInput(**payload)
                rec = self._repo.reschedule_or_escalate_task(
                    store_id=self._store_id,
                    task_id=data.task_id,
                    action=data.action,
                    new_due_date=data.new_due_date,
                    reason=data.reason,
                )
                return ToolResult(ok=True, reference_id=rec["task_id"], status=rec["status"], record=rec)

            return ToolResult(ok=False, error=f"Unsupported execution action_type: {action_type!r}")
        except Exception as exc:  # noqa: BLE001 - fail-closed tool boundary (FR-041)
            return ToolResult(ok=False, error=str(exc))

