"""Pydantic v2 domain models matching specs/001-store-manager-copilot/data-model.md."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class StoreRole(str, Enum):
    PRIMARY = "primary"
    DESIGNATED_SECONDARY = "designated_secondary"


class TxType(str, Enum):
    PURCHASE = "purchase"
    RETURN = "return"


class DeliveryStatus(str, Enum):
    PENDING = "Pending"
    IN_TRANSIT = "In Transit"
    DELAYED = "Delayed"
    AT_RISK = "At Risk"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"
    DISCREPANCY_REPORTED = "Discrepancy Reported"


class Severity(str, Enum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class AvailabilityStatus(str, Enum):
    CONFIRMED_AVAILABLE = "confirmed_available"
    LEAVE = "leave"
    ABSENT = "absent"
    UNAVAILABLE = "unavailable"


class TaskRecordType(str, Enum):
    REPLENISHMENT = "replenishment"
    STOCK_COUNT = "stock_count"
    STOCK_INVESTIGATION = "stock_investigation"
    MERCHANDISING = "merchandising"
    CUSTOMER_COMPLAINT = "customer_complaint"
    CHECKLIST = "checklist"
    MAINTENANCE = "maintenance"
    SAFETY_INCIDENT = "safety_incident"


class TaskStatus(str, Enum):
    OPEN = "Open"
    IN_PROGRESS = "In Progress"
    ESCALATED = "Escalated"
    CLOSED = "Closed"


class QuantitySource(str, Enum):
    MANAGER_PROVIDED = "manager_provided"
    TARGET_STOCK_CALCULATED = "target_stock_calculated"


class OperationalRequestType(str, Enum):
    PURCHASE_REQUISITION = "purchase_requisition"
    STOCK_TRANSFER = "stock_transfer"
    DISPOSAL = "disposal"
    PRICE_LABEL_CORRECTION = "price_label_correction"
    MARKDOWN_PROMOTION = "markdown_promotion"
    REFUND_RETURN = "refund_return"
    ROSTER_CHANGE = "roster_change"


class OperationalRequestStatus(str, Enum):
    PENDING_APPROVAL = "Pending Approval"


class PendingActionStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class NotificationType(str, Enum):
    SUPPLIER_FOLLOWUP = "supplier_followup"
    AREA_MANAGER_SUMMARY = "area_manager_summary"
    TASK_ESCALATION = "task_escalation"


class Store(BaseModel):
    store_id: str
    name: str
    role: StoreRole


class Product(BaseModel):
    product_id: str
    name: str
    category: str
    unit_price: float = Field(ge=0)
    is_active: bool = True


class InventoryBalance(BaseModel):
    store_id: str
    product_id: str
    available_qty: int = Field(ge=0)
    reorder_level: int = Field(ge=0)
    target_stock_level: int | None = Field(default=None, ge=0)
    stock_age_days: int = Field(default=0, ge=0)


class POSTransaction(BaseModel):
    transaction_id: str
    store_id: str
    tx_date: str
    tx_type: TxType
    product_id: str | None = None
    quantity: int = Field(gt=0)
    amount: float = Field(ge=0)


class DailySalesTarget(BaseModel):
    store_id: str
    target_date: str
    target_amount: float = Field(ge=0)


class ExpectedDelivery(BaseModel):
    delivery_id: str
    store_id: str
    supplier_name: str
    product_id: str
    expected_qty: int = Field(gt=0)
    expected_date: str
    status: DeliveryStatus
    severity: Severity | None = None
    arrival_confirmed: bool = False


class GoodsReceiptDiscrepancy(BaseModel):
    discrepancy_id: str
    delivery_id: str
    store_id: str
    product_id: str
    expected_qty: int = Field(ge=0)
    received_qty: int = Field(ge=0)
    difference: int
    issue_type: str
    manager_notes: str
    reporting_manager: str
    reference_date: str
    created_at: str


class StaffMember(BaseModel):
    staff_id: str
    store_id: str
    name: str
    role: str


class ShiftSchedule(BaseModel):
    shift_id: str
    store_id: str
    shift_date: str
    shift_window: str
    required_coverage: int | None = Field(default=None, ge=0)


class TaskOrTicket(BaseModel):
    task_id: str
    store_id: str
    record_type: TaskRecordType
    title: str
    description: str
    product_id: str | None = None
    quantity: int | None = Field(default=None, gt=0)
    quantity_source: QuantitySource | None = None
    owner_staff_id: str | None = None
    priority: Severity | None = None
    due_date: str | None = None
    location_detail: str | None = None
    status: TaskStatus = TaskStatus.OPEN
    completion_notes: str | None = None
    created_at: str
    updated_at: str


class OperationalRequest(BaseModel):
    request_id: str
    store_id: str
    request_type: OperationalRequestType
    source_location_id: str | None = None
    destination_location_id: str | None = None
    product_id: str | None = None
    transaction_id: str | None = None
    staff_id: str | None = None
    quantity: int | None = Field(default=None, gt=0)
    reason: str
    payload_json: str
    status: OperationalRequestStatus = OperationalRequestStatus.PENDING_APPROVAL
    created_at: str


class PendingAction(BaseModel):
    action_id: str
    store_id: str
    actor_id: str
    action_type: str
    validated_payload_json: str
    preview_summary: str
    status: PendingActionStatus
    reference_id: str | None = None
    outcome_json: str | None = None
    created_at: str
    updated_at: str


class MockNotification(BaseModel):
    notification_id: str
    store_id: str
    notification_type: NotificationType
    recipient: str
    subject: str
    body: str
    related_ref_id: str | None = None
    created_at: str


class AuditLogEntry(BaseModel):
    event_id: str
    timestamp: str
    store_id: str
    actor_id: str
    action_id: str | None = None
    event_type: str
    operation: str
    inputs_json: str
    outcome: str
    reference_id: str | None = None
