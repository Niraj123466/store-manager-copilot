"""Execution Agent managing missing-input collection, preview, approval, and fail-closed execution."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from models.contracts import (
    ActionDecisionResponse,
    ActionPreviewDTO,
    ReplenishmentInput,
    ToolResult,
)
from models.domain import PendingActionStatus, QuantitySource
from repositories.audit_and_actions import AuditRepository, PendingActionRepository

ToolDispatcher = Callable[[str, dict[str, Any], str], ToolResult]
RecordLookup = Callable[[str], dict[str, Any] | None]


class ExecutionAgent:
    """Prepares validated previews and executes tools only upon explicit manager approval."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        pending_repo: PendingActionRepository,
        audit_repo: AuditRepository,
        store_id: str,
        actor_id: str,
        reference_date_iso: str,
        tool_dispatcher: ToolDispatcher,
        record_lookup: RecordLookup,
    ) -> None:
        self._conn = conn
        self._pending = pending_repo
        self._audit = audit_repo
        self._store_id = store_id
        self._actor_id = actor_id
        self._ref_iso = reference_date_iso
        self._dispatch = tool_dispatcher
        self._lookup = record_lookup

    def create_preview(
        self,
        *,
        session_id: str,
        action_type: str,
        payload: dict[str, Any],
        preview_summary: str,
    ) -> dict[str, Any]:
        pa = self._pending.create_pending(
            store_id=self._store_id,
            actor_id=self._actor_id,
            action_type=action_type,
            payload=payload,
            preview_summary=preview_summary,
        )
        self._audit.log_event(
            store_id=self._store_id,
            actor_id=self._actor_id,
            event_type="action_preview",
            operation=action_type,
            inputs={"session_id": session_id, "payload": payload},
            outcome="pending_created",
            action_id=pa.action_id,
        )
        dto = ActionPreviewDTO(
            action_id=pa.action_id,
            action_type=pa.action_type,
            store_id=pa.store_id,
            preview_summary=pa.preview_summary,
            payload=payload,
            status=pa.status,
        )
        return {
            "session_id": session_id,
            "reply": f"Preview ready ({pa.action_id}): {preview_summary}. Please approve or reject.",
            "agent_used": "ExecutionAgent",
            "reference_date": self._ref_iso,
            "insight_data": None,
            "pending_action": dto.model_dump(),
        }

    def handle_request(
        self, *, session_id: str, message: str, last_meta: dict[str, Any]
    ) -> dict[str, Any]:
        """Basic natural-language extraction for execution requests; expanded across Batches 6-8."""
        m = message.lower()
        if "replenish" in m:
            # Extract SKU if mentioned (defaulting only when unambiguous in message)
            sku = next((tok.upper() for tok in message.replace(",", " ").split() if tok.upper().startswith("SKU-")), None)
            if not sku:
                return {
                    "session_id": session_id,
                    "reply": "Which product SKU should I create a replenishment task for?",
                    "agent_used": "ExecutionAgent",
                    "reference_date": self._ref_iso,
                    "insight_data": None,
                    "pending_action": None,
                }
            # Check CL-11 target_stock_level if quantity not explicitly provided
            row = self._conn.execute(
                "SELECT available_qty, target_stock_level FROM inventory_balances WHERE store_id = ? AND product_id = ?",
                (self._store_id, sku),
            ).fetchone()
            if row is None:
                return {
                    "session_id": session_id,
                    "reply": f"Product {sku} was not found in {self._store_id}.",
                    "agent_used": "ExecutionAgent",
                    "reference_date": self._ref_iso,
                    "insight_data": None,
                    "pending_action": None,
                }
            qty = None
            qty_source = QuantitySource.MANAGER_PROVIDED
            for tok in message.split():
                if tok.isdigit() and int(tok) > 0:
                    qty = int(tok)
                    break
            if qty is None:
                target = row["target_stock_level"]
                avail = row["available_qty"]
                if target is not None and int(target) > int(avail):
                    qty = int(target) - int(avail)
                    qty_source = QuantitySource.TARGET_STOCK_CALCULATED
                else:
                    return {
                        "session_id": session_id,
                        "reply": f"Please specify a positive integer replenishment quantity for {sku} (no valid target_stock_level above available stock).",
                        "agent_used": "ExecutionAgent",
                        "reference_date": self._ref_iso,
                        "insight_data": None,
                        "pending_action": None,
                    }
            validated = ReplenishmentInput(
                product_id=sku,
                quantity=qty,
                quantity_source=qty_source,
                owner_staff_id="STF-001",
            )
            return self.create_preview(
                session_id=session_id,
                action_type="create_replenishment_task",
                payload=validated.model_dump(mode="json"),
                preview_summary=f"Assign replenishment of {qty}x {sku} ({qty_source.value}) to STF-001",
            )

        return {
            "session_id": session_id,
            "reply": "I can help with store insights (01–10) or operational actions (11–30). Please include the action details.",
            "agent_used": "ExecutionAgent",
            "reference_date": self._ref_iso,
            "insight_data": None,
            "pending_action": None,
        }

    def approve_action(self, action_id: str) -> ActionDecisionResponse:
        claim_status, action = self._pending.claim_for_execution(action_id, self._store_id)
        if claim_status == "not_found" or action is None:
            raise HTTPException(status_code=404, detail=f"Action {action_id} not found")
        if claim_status == "rejected":
            raise HTTPException(status_code=409, detail=f"Action {action_id} was rejected and cannot execute")
        if claim_status == "in_flight":
            raise HTTPException(status_code=409, detail=f"Action {action_id} is already in progress")
        if claim_status in ("executed", "failed"):
            saved_outcome = json.loads(action.outcome_json) if action.outcome_json else {}
            return ActionDecisionResponse(
                action_id=action.action_id,
                status=action.status,
                reference_id=action.reference_id,
                record=saved_outcome.get("record"),
                message=f"Idempotent replay: action {action_id} already {action.status.value}.",
            )

        # Claimed (`pending -> approved`): execute tool once and verify persistence (FR-041)
        payload = json.loads(action.validated_payload_json)
        try:
            result = self._dispatch(action.action_type, payload, action.action_id)
            if not result.ok or not result.reference_id:
                raise RuntimeError(result.error or "Tool execution returned failure without reference_id")
            verified = self._lookup(result.reference_id)
            if verified is None:
                raise RuntimeError(f"Post-write verification failed for reference_id={result.reference_id}")
            outcome = {"ok": True, "reference_id": result.reference_id, "record": verified}
            done = self._pending.mark_executed(action.action_id, self._store_id, result.reference_id, outcome)
            self._audit.log_event(
                store_id=self._store_id,
                actor_id=self._actor_id,
                event_type="action_executed",
                operation=action.action_type,
                inputs=payload,
                outcome="executed",
                action_id=action.action_id,
                reference_id=result.reference_id,
            )
            return ActionDecisionResponse(
                action_id=done.action_id,
                status=done.status,
                reference_id=done.reference_id,
                record=verified,
                message=f"Executed and verified {done.reference_id}.",
            )
        except Exception as exc:  # noqa: BLE001 - fail-closed execution boundary (FR-041)
            err_outcome = {"ok": False, "error": str(exc)}
            failed = self._pending.mark_failed(action.action_id, self._store_id, err_outcome)
            self._audit.log_event(
                store_id=self._store_id,
                actor_id=self._actor_id,
                event_type="action_failed",
                operation=action.action_type,
                inputs=payload,
                outcome=f"failed: {exc}",
                action_id=action.action_id,
            )
            return ActionDecisionResponse(
                action_id=failed.action_id,
                status=PendingActionStatus.FAILED,
                reference_id=None,
                record=None,
                message=f"Execution failed safely: {exc}",
            )

    def reject_action(self, action_id: str) -> ActionDecisionResponse:
        status_code, action = self._pending.reject_action(action_id, self._store_id)
        if status_code == "not_found" or action is None:
            raise HTTPException(status_code=404, detail=f"Action {action_id} not found")
        if status_code == "conflict":
            raise HTTPException(status_code=409, detail=f"Action {action_id} is {action.status.value} and cannot be rejected")
        if status_code == "rejected":
            self._audit.log_event(
                store_id=self._store_id,
                actor_id=self._actor_id,
                event_type="action_rejected",
                operation=action.action_type,
                inputs=json.loads(action.validated_payload_json),
                outcome="rejected",
                action_id=action.action_id,
            )
        return ActionDecisionResponse(
            action_id=action.action_id,
            status=action.status,
            reference_id=None,
            record=None,
            message=f"Action {action.action_id} is {action.status.value}; operational data unchanged.",
        )
