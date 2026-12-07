"""Closed, versioned structured intent-classification contracts (FR-042, NFR-002)."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models.domain import Severity


class IntentType(str, Enum):
    INSIGHT = "insight"
    EXECUTION = "execution"
    CLARIFICATION_NEEDED = "clarification_needed"
    OUT_OF_SCOPE = "out_of_scope"
    PROMPT_INJECTION = "prompt_injection"


class ResponseLanguage(str, Enum):
    EN = "en"
    HI = "hi"
    MR = "mr"
    EN_HI = "en-hi"
    EN_MR = "en-mr"


class ActivityId(str, Enum):
    ACT_01 = "ACT-01"
    ACT_02 = "ACT-02"
    ACT_03 = "ACT-03"
    ACT_04 = "ACT-04"
    ACT_05 = "ACT-05"
    ACT_06 = "ACT-06"
    ACT_07 = "ACT-07"
    ACT_08 = "ACT-08"
    ACT_09 = "ACT-09"
    ACT_10 = "ACT-10"
    ACT_11 = "ACT-11"
    ACT_12 = "ACT-12"
    ACT_13 = "ACT-13"
    ACT_14 = "ACT-14"
    ACT_15 = "ACT-15"
    ACT_16 = "ACT-16"
    ACT_17 = "ACT-17"
    ACT_18 = "ACT-18"
    ACT_19 = "ACT-19"
    ACT_20 = "ACT-20"
    ACT_21 = "ACT-21"
    ACT_22 = "ACT-22"
    ACT_23 = "ACT-23"
    ACT_24 = "ACT-24"
    ACT_25 = "ACT-25"
    ACT_26 = "ACT-26"
    ACT_27 = "ACT-27"
    ACT_28 = "ACT-28"
    ACT_29 = "ACT-29"
    ACT_30 = "ACT-30"


INSIGHT_ACTIVITIES: frozenset[ActivityId] = frozenset(
    getattr(ActivityId, f"ACT_{i:02d}") for i in range(1, 11)
)
EXECUTION_ACTIVITIES: frozenset[ActivityId] = frozenset(
    getattr(ActivityId, f"ACT_{i:02d}") for i in range(11, 31)
)


class CandidateParams(BaseModel):
    """Strictly bounded candidate parameters; treated as untrusted until resolved by Python."""

    model_config = ConfigDict(extra="forbid")

    product_ref: str | None = Field(default=None, min_length=1, max_length=120)
    staff_ref: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    delivery_ref: str | None = Field(default=None, min_length=1, max_length=64)
    transaction_ref: str | None = Field(default=None, min_length=1, max_length=64)
    task_ref: str | None = Field(default=None, min_length=1, max_length=64)
    action_ref: str | None = Field(default=None, min_length=1, max_length=64)

    date_expression: str | None = Field(default=None, min_length=1, max_length=120)
    start_date: str | None = Field(default=None, min_length=8, max_length=32)
    end_date: str | None = Field(default=None, min_length=8, max_length=32)
    due_date: str | None = Field(default=None, min_length=1, max_length=64)
    lookahead_days: int | None = Field(default=None, ge=1, le=31)
    metric: str | None = Field(default=None, min_length=1, max_length=32)

    quantity: int | None = Field(default=None, ge=1, le=100_000)
    amount: float | None = Field(default=None, gt=0.0, le=100_000.0)
    expected_qty: int | None = Field(default=None, ge=0, le=100_000)
    received_qty: int | None = Field(default=None, ge=0, le=100_000)
    physical_count: int | None = Field(default=None, ge=0, le=100_000)
    system_count: int | None = Field(default=None, ge=0, le=100_000)
    current_label_price: float | None = Field(default=None, ge=0.0, le=100_000.0)
    expected_price: float | None = Field(default=None, ge=0.0, le=100_000.0)

    priority: Severity | None = None
    checklist_type: str | None = Field(default=None, min_length=1, max_length=32)
    task_action: str | None = Field(default=None, min_length=1, max_length=32)
    new_status: str | None = Field(default=None, min_length=1, max_length=32)
    source_location: str | None = Field(default=None, min_length=1, max_length=64)
    destination_location: str | None = Field(default=None, min_length=1, max_length=64)
    issue_type: str | None = Field(default=None, min_length=2, max_length=64)
    discount_description: str | None = Field(default=None, min_length=3, max_length=500)
    effective_dates: str | None = Field(default=None, min_length=3, max_length=120)
    recipient: str | None = Field(default=None, min_length=2, max_length=120)
    location_detail: str | None = Field(default=None, min_length=2, max_length=120)
    reason: str | None = Field(default=None, min_length=2, max_length=500)
    notes: str | None = Field(default=None, min_length=2, max_length=500)


ALLOWED_PARAMS_BY_ACTIVITY: dict[ActivityId, frozenset[str]] = {
    ActivityId.ACT_01: frozenset({"date_expression", "start_date", "end_date"}),
    ActivityId.ACT_02: frozenset({"date_expression", "start_date", "end_date"}),
    ActivityId.ACT_03: frozenset({"metric", "date_expression", "start_date", "end_date", "category"}),
    ActivityId.ACT_04: frozenset({"date_expression", "start_date", "end_date"}),
    ActivityId.ACT_05: frozenset({"category", "product_ref"}),
    ActivityId.ACT_06: frozenset({"category", "product_ref"}),
    ActivityId.ACT_07: frozenset({"delivery_ref"}),
    ActivityId.ACT_08: frozenset({"category", "product_ref"}),
    ActivityId.ACT_09: frozenset({"date_expression", "start_date", "end_date", "lookahead_days"}),
    ActivityId.ACT_10: frozenset({"date_expression"}),
    ActivityId.ACT_11: frozenset({"product_ref", "quantity", "staff_ref", "due_date", "priority", "notes", "action_ref"}),
    ActivityId.ACT_12: frozenset({"product_ref", "quantity", "reason", "action_ref"}),
    ActivityId.ACT_13: frozenset({"product_ref", "quantity", "source_location", "destination_location", "reason", "action_ref"}),
    ActivityId.ACT_14: frozenset({"product_ref", "category", "staff_ref", "due_date", "action_ref"}),
    ActivityId.ACT_15: frozenset({"product_ref", "physical_count", "system_count", "notes", "action_ref"}),
    ActivityId.ACT_16: frozenset({"product_ref", "quantity", "reason", "action_ref"}),
    ActivityId.ACT_17: frozenset({"product_ref", "staff_ref", "due_date", "notes", "action_ref"}),
    ActivityId.ACT_18: frozenset({"product_ref", "current_label_price", "expected_price", "reason", "action_ref"}),
    ActivityId.ACT_19: frozenset({"product_ref", "category", "discount_description", "effective_dates", "reason", "action_ref"}),
    ActivityId.ACT_20: frozenset({"delivery_ref", "notes", "reason", "action_ref"}),
    ActivityId.ACT_21: frozenset({"delivery_ref", "product_ref", "expected_qty", "received_qty", "issue_type", "notes", "action_ref"}),
    ActivityId.ACT_22: frozenset({"notes", "reason", "staff_ref", "priority", "action_ref"}),
    ActivityId.ACT_23: frozenset({"transaction_ref", "product_ref", "amount", "reason", "action_ref"}),
    ActivityId.ACT_24: frozenset({"staff_ref", "due_date", "date_expression", "notes", "reason", "action_ref"}),
    ActivityId.ACT_25: frozenset({"checklist_type", "staff_ref", "due_date", "date_expression", "action_ref"}),
    ActivityId.ACT_26: frozenset({"notes", "reason", "location_detail", "priority", "action_ref"}),
    ActivityId.ACT_27: frozenset({"notes", "reason", "staff_ref", "location_detail", "priority", "action_ref"}),
    ActivityId.ACT_28: frozenset({"recipient", "notes", "action_ref"}),
    ActivityId.ACT_29: frozenset({"task_ref", "new_status", "notes", "reason", "action_ref"}),
    ActivityId.ACT_30: frozenset({"task_ref", "task_action", "due_date", "date_expression", "reason", "notes", "action_ref"}),
}


class IntentClassification(BaseModel):
    """Closed, versioned candidate interpretation returned by intent classification."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    intent_type: IntentType
    activity_id: ActivityId | None = None
    extracted_params: CandidateParams | None = None
    unresolved_references: list[str] = Field(default_factory=list, max_length=10)
    missing_fields: list[str] = Field(default_factory=list, max_length=10)
    clarification_question: str | None = Field(default=None, max_length=500)
    response_language: ResponseLanguage = ResponseLanguage.EN

    @model_validator(mode="after")
    def _validate_consistency_and_activity_params(self) -> IntentClassification:
        for ref in self.unresolved_references:
            if len(ref) > 100:
                raise ValueError("unresolved_references items must be <= 100 characters")
        for fld in self.missing_fields:
            if len(fld) > 64:
                raise ValueError("missing_fields items must be <= 64 characters")

        if self.intent_type == IntentType.INSIGHT:
            if self.activity_id not in INSIGHT_ACTIVITIES:
                raise ValueError(f"insight intent requires ACT-01..ACT-10, got {self.activity_id}")
        elif self.intent_type == IntentType.EXECUTION:
            if self.activity_id not in EXECUTION_ACTIVITIES:
                raise ValueError(f"execution intent requires ACT-11..ACT-30, got {self.activity_id}")
        else:
            if self.activity_id is not None:
                raise ValueError(f"{self.intent_type.value} intent must have activity_id=None")
            if self.extracted_params is not None and self.extracted_params.model_dump(exclude_none=True):
                raise ValueError(f"{self.intent_type.value} intent must not include extracted_params")
            return self

        if self.extracted_params is None:
            return self

        provided = self.extracted_params.model_dump(exclude_none=True)
        allowed = ALLOWED_PARAMS_BY_ACTIVITY[self.activity_id]
        disallowed = set(provided) - allowed
        if disallowed:
            raise ValueError(
                f"Unexpected parameters {sorted(disallowed)} for activity {self.activity_id.value}"
            )

        literal_rules: dict[ActivityId, tuple[str, frozenset[str]]] = {
            ActivityId.ACT_03: ("metric", frozenset({"net_sales", "units_sold"})),
            ActivityId.ACT_25: ("checklist_type", frozenset({"opening", "closing"})),
            ActivityId.ACT_29: ("new_status", frozenset({"In Progress", "Closed"})),
            ActivityId.ACT_30: ("task_action", frozenset({"reschedule", "escalate"})),
        }
        rule = literal_rules.get(self.activity_id)
        if rule is not None:
            field_name, allowed_values = rule
            if field_name in provided and provided[field_name] not in allowed_values:
                raise ValueError(
                    f"{self.activity_id.value} {field_name} must be one of {sorted(allowed_values)}"
                )

        return self
