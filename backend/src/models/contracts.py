"""Pydantic v2 API and structured tool input/output contracts (FR-040)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.domain import PendingActionStatus, QuantitySource, Severity


class HealthResponse(BaseModel):
    status: str = "ok"
    store_id: str
    reference_date: str


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)

    @field_validator("message")
    @classmethod
    def _reject_blank_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank or whitespace-only")
        return value


class ActionPreviewDTO(BaseModel):
    action_id: str
    action_type: str
    store_id: str
    preview_summary: str
    payload: dict[str, Any]
    status: PendingActionStatus = PendingActionStatus.PENDING


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    agent_used: str
    reference_date: str
    insight_data: dict[str, Any] | None = None
    pending_action: ActionPreviewDTO | None = None


class ActionDecisionResponse(BaseModel):
    action_id: str
    status: PendingActionStatus
    reference_id: str | None = None
    record: dict[str, Any] | None = None
    message: str


class ToolResult(BaseModel):
    ok: bool
    reference_id: str | None = None
    status: str | None = None
    record: dict[str, Any] | None = None
    error: str | None = None


# --- Execution Tool Input Contracts (validated before preview & execution) ---


class ReplenishmentInput(BaseModel):
    product_id: str = Field(min_length=1)
    quantity: int = Field(gt=0, le=100_000)
    quantity_source: QuantitySource
    owner_staff_id: str = Field(min_length=1)
    due_date: str | None = None
    priority: Severity = Severity.HIGH


class PurchaseRequisitionInput(BaseModel):
    product_id: str = Field(min_length=1)
    quantity: int = Field(gt=0, le=100_000)
    reason: str = Field(min_length=3)


class StockTransferInput(BaseModel):
    source_location_id: str = Field(min_length=1)
    destination_location_id: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    quantity: int = Field(gt=0, le=100_000)
    reason: str = Field(default="Store replenishment transfer", min_length=3)


class StockCountInput(BaseModel):
    product_id: str | None = None
    category: str | None = None
    owner_staff_id: str = Field(min_length=1)
    due_date: str | None = None


class StockInvestigationInput(BaseModel):
    product_id: str = Field(min_length=1)
    physical_count: int = Field(ge=0, le=100_000)
    system_count: int = Field(ge=0, le=100_000)
    notes: str = Field(min_length=3)


class DisposalRequestInput(BaseModel):
    product_id: str = Field(min_length=1)
    quantity: int = Field(gt=0, le=100_000)
    reason: str = Field(min_length=3)


class MerchandisingTaskInput(BaseModel):
    product_id: str = Field(min_length=1)
    owner_staff_id: str = Field(min_length=1)
    due_date: str = Field(min_length=8)
    notes: str = Field(default="Shelf refilling and facing", min_length=3)


class PriceCorrectionInput(BaseModel):
    product_id: str = Field(min_length=1)
    current_label_price: float = Field(ge=0, le=100_000.0)
    expected_price: float = Field(ge=0, le=100_000.0)
    reason: str = Field(default="Incorrect shelf price label", min_length=3)


class PromotionRequestInput(BaseModel):
    product_id: str | None = None
    category: str | None = None
    discount_description: str = Field(min_length=3)
    effective_dates: str = Field(min_length=3)
    reason: str = Field(min_length=3)


class SupplierFollowupInput(BaseModel):
    delivery_id: str = Field(min_length=1)
    message: str = Field(min_length=3)


class GoodsReceiptDiscrepancyInput(BaseModel):
    delivery_id: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    expected_qty: int = Field(ge=0, le=100_000)
    received_qty: int = Field(ge=0, le=100_000)
    issue_type: str = Field(min_length=2)
    manager_notes: str = Field(min_length=2)


class CustomerComplaintInput(BaseModel):
    description: str = Field(min_length=3)
    owner_staff_id: str = Field(min_length=1)
    priority: Severity = Severity.HIGH


class RefundApprovalInput(BaseModel):
    transaction_id: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    amount: float = Field(gt=0, le=100_000.0)
    reason: str = Field(min_length=3)


class RosterChangeInput(BaseModel):
    staff_id: str = Field(min_length=1)
    shift_date: str = Field(min_length=8)
    requested_change: str = Field(min_length=3)


class ShiftChecklistInput(BaseModel):
    checklist_type: str = Field(pattern="^(opening|closing)$")
    owner_staff_id: str = Field(min_length=1)
    shift_date: str = Field(min_length=8)


class MaintenanceTicketInput(BaseModel):
    issue: str = Field(min_length=3)
    location_detail: str = Field(min_length=2)
    priority: Severity = Severity.HIGH


class SafetyIncidentInput(BaseModel):
    description: str = Field(min_length=3)
    owner_staff_id: str = Field(min_length=1)
    location_detail: str = Field(default="Sales floor", min_length=2)


class AreaManagerSummaryInput(BaseModel):
    recipient: str = Field(default="Area Manager", min_length=2)
    notes: str = Field(default="", max_length=1000)


class UpdateOrCloseTaskInput(BaseModel):
    task_id: str = Field(min_length=1)
    new_status: str = Field(pattern="^(In Progress|Closed)$")
    completion_notes: str = Field(min_length=3)


class RescheduleOrEscalateTaskInput(BaseModel):
    task_id: str = Field(min_length=1)
    action: str = Field(pattern="^(reschedule|escalate)$")
    new_due_date: str | None = None
    reason: str = Field(min_length=3)
