"""Execution Agent managing missing-input collection, preview, approval, and fail-closed execution."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from agents.memory import HybridMemoryContext
from agents.nl_action_parser import (
    build_execution_from_classification,
    parse_execution_intent,
    parse_execution_intent_with_entities,
)
from models.contracts import (
    ActionDecisionResponse,
    ActionPreviewDTO,
    ToolResult,
)
from models.domain import PendingActionStatus
from models.routing import IntentClassification
from observability import StageTimer, bind_trace_fields, log_event, record_stage_timing
from repositories.audit_and_actions import AuditRepository, PendingActionRepository

logger = logging.getLogger(__name__)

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
        bind_trace_fields(pending_action_id=pa.action_id, action_type=action_type)
        log_event(
            logger,
            logging.INFO,
            "execution.preview",
            f"Created pending preview {pa.action_id} ({action_type})",
            action_id=pa.action_id,
            action_type=action_type,
            session_id=session_id,
        )
        return {
            "session_id": session_id,
            "reply": f"Preview ready ({pa.action_id}): {preview_summary}. Please approve or reject.",
            "agent_used": "ExecutionAgent",
            "reference_date": self._ref_iso,
            "insight_data": None,
            "pending_action": dto.model_dump(),
        }

    def handle_request_with_entities(
        self,
        *,
        session_id: str,
        message: str,
        last_meta: dict[str, Any],
        memory_ctx: HybridMemoryContext | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Parse natural-language operational requests and return DB-validated entities."""
        parsed, validated_entities = parse_execution_intent_with_entities(
            conn=self._conn,
            store_id=self._store_id,
            ref_iso=self._ref_iso,
            message=message,
            last_meta=last_meta,
            memory_ctx=memory_ctx,
        )
        if isinstance(parsed, str):
            return (
                {
                    "session_id": session_id,
                    "reply": parsed,
                    "agent_used": "ExecutionAgent",
                    "reference_date": self._ref_iso,
                    "insight_data": None,
                    "pending_action": None,
                },
                [],
            )
        if parsed is not None:
            action_type, payload, summary = parsed
            return (
                self.create_preview(
                    session_id=session_id,
                    action_type=action_type,
                    payload=payload,
                    preview_summary=summary,
                ),
                validated_entities,
            )

        return (
            {
                "session_id": session_id,
                "reply": "I can help with store insights (01–10) or operational actions (11–30). Please include the action details.",
                "agent_used": "ExecutionAgent",
                "reference_date": self._ref_iso,
                "insight_data": None,
                "pending_action": None,
            },
            [],
        )

    def handle_request(
        self,
        *,
        session_id: str,
        message: str,
        last_meta: dict[str, Any],
        memory_ctx: HybridMemoryContext | None = None,
    ) -> dict[str, Any]:
        """Parse natural-language operational requests (Activities 11-30) into validated previews."""
        parsed = parse_execution_intent(
            conn=self._conn,
            store_id=self._store_id,
            ref_iso=self._ref_iso,
            message=message,
            last_meta=last_meta,
            memory_ctx=memory_ctx,
        )
        if isinstance(parsed, str):
            return {
                "session_id": session_id,
                "reply": parsed,
                "agent_used": "ExecutionAgent",
                "reference_date": self._ref_iso,
                "insight_data": None,
                "pending_action": None,
            }
        if parsed is not None:
            action_type, payload, summary = parsed
            return self.create_preview(
                session_id=session_id,
                action_type=action_type,
                payload=payload,
                preview_summary=summary,
            )

        return {
            "session_id": session_id,
            "reply": "I can help with store insights (01–10) or operational actions (11–30). Please include the action details.",
            "agent_used": "ExecutionAgent",
            "reference_date": self._ref_iso,
            "insight_data": None,
            "pending_action": None,
        }

    def handle_classified_intent(
        self,
        *,
        session_id: str,
        message: str,
        classification: IntentClassification,
        last_meta: dict[str, Any],
        memory_ctx: HybridMemoryContext | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Resolve & validate a model-classified execution intent (ACT-11..30) into preview or clarification."""
        resolved = build_execution_from_classification(
            conn=self._conn,
            store_id=self._store_id,
            actor_id=self._actor_id,
            ref_iso=self._ref_iso,
            message=message,
            classification=classification,
            last_meta=last_meta,
            memory_ctx=memory_ctx,
        )
        if isinstance(resolved, str):
            return (
                {
                    "session_id": session_id,
                    "reply": resolved,
                    "agent_used": "ExecutionAgent",
                    "reference_date": self._ref_iso,
                    "insight_data": None,
                    "pending_action": None,
                },
                [],
            )
        action_type, payload, summary, validated_entities = resolved
        resp = self.create_preview(
            session_id=session_id,
            action_type=action_type,
            payload=payload,
            preview_summary=summary,
        )
        return resp, validated_entities

    def approve_action(self, action_id: str, actor_id: str | None = None) -> ActionDecisionResponse:
        timer = StageTimer()
        bind_trace_fields(pending_action_id=action_id, actor_id=actor_id or self._actor_id)
        if actor_id is not None:
            existing = self._pending.get_action(action_id, self._store_id)
            if existing is not None and existing.actor_id != actor_id:
                log_event(
                    logger,
                    logging.WARNING,
                    "execution.approve.forbidden",
                    f"Actor {actor_id} unauthorized for action {action_id}",
                    action_id=action_id,
                )
                raise HTTPException(status_code=403, detail=f"Action {action_id} belongs to another actor")
        claim_status, action = self._pending.claim_for_execution(action_id, self._store_id)
        if claim_status == "not_found" or action is None:
            log_event(logger, logging.WARNING, "execution.approve.not_found", f"Action {action_id} not found", action_id=action_id)
            raise HTTPException(status_code=404, detail=f"Action {action_id} not found")
        bind_trace_fields(action_type=action.action_type, agent_used="ExecutionAgent")
        if claim_status == "rejected":
            log_event(logger, logging.WARNING, "execution.approve.conflict", f"Action {action_id} already rejected", action_id=action_id, claim_status=claim_status)
            raise HTTPException(status_code=409, detail=f"Action {action_id} was rejected and cannot execute")
        if claim_status == "in_flight":
            log_event(logger, logging.WARNING, "execution.approve.conflict", f"Action {action_id} already in progress", action_id=action_id, claim_status=claim_status)
            raise HTTPException(status_code=409, detail=f"Action {action_id} is already in progress")
        if claim_status in ("executed", "failed"):
            saved_outcome = json.loads(action.outcome_json) if action.outcome_json else {}
            record_stage_timing("execution_ms", timer.elapsed_ms)
            log_event(
                logger,
                logging.INFO,
                "execution.approve.replay",
                f"Idempotent replay for {action_id} (status={action.status.value})",
                action_id=action.action_id,
                action_type=action.action_type,
                status=action.status.value,
                reference_id=action.reference_id,
            )
            return ActionDecisionResponse(
                action_id=action.action_id,
                status=action.status,
                reference_id=action.reference_id,
                record=saved_outcome.get("record"),
                message=f"Idempotent replay: action {action_id} already {action.status.value}.",
            )

        # Claimed (`pending -> approved`): execute tool once and verify persistence (FR-041)
        audit_actor = actor_id or self._actor_id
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
                actor_id=audit_actor,
                event_type="action_executed",
                operation=action.action_type,
                inputs=payload,
                outcome="executed",
                action_id=action.action_id,
                reference_id=result.reference_id,
            )
            elapsed_ms = timer.elapsed_ms
            record_stage_timing("execution_ms", elapsed_ms)
            log_event(
                logger,
                logging.INFO,
                "execution.approve.executed",
                f"Executed action {done.action_id} -> {done.reference_id}",
                action_id=done.action_id,
                action_type=action.action_type,
                reference_id=done.reference_id,
                duration_ms=elapsed_ms,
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
                actor_id=audit_actor,
                event_type="action_failed",
                operation=action.action_type,
                inputs=payload,
                outcome=f"failed: {exc}",
                action_id=action.action_id,
            )
            elapsed_ms = timer.elapsed_ms
            record_stage_timing("execution_ms", elapsed_ms)
            log_event(
                logger,
                logging.ERROR,
                "execution.approve.failed",
                f"Action {action.action_id} failed safely ({type(exc).__name__})",
                exc_info=True,
                action_id=action.action_id,
                action_type=action.action_type,
                error_type=type(exc).__name__,
                duration_ms=elapsed_ms,
            )
            return ActionDecisionResponse(
                action_id=failed.action_id,
                status=PendingActionStatus.FAILED,
                reference_id=None,
                record=None,
                message=f"Execution failed safely: {exc}",
            )

    def reject_action(self, action_id: str, actor_id: str | None = None) -> ActionDecisionResponse:
        audit_actor = actor_id or self._actor_id
        bind_trace_fields(pending_action_id=action_id, actor_id=audit_actor, agent_used="ExecutionAgent")
        if actor_id is not None:
            existing = self._pending.get_action(action_id, self._store_id)
            if existing is not None and existing.actor_id != actor_id:
                raise HTTPException(status_code=403, detail=f"Action {action_id} belongs to another actor")
        status_code, action = self._pending.reject_action(action_id, self._store_id)
        if status_code == "not_found" or action is None:
            raise HTTPException(status_code=404, detail=f"Action {action_id} not found")
        bind_trace_fields(action_type=action.action_type)
        if status_code == "conflict":
            raise HTTPException(status_code=409, detail=f"Action {action_id} is {action.status.value} and cannot be rejected")
        if status_code == "rejected":
            self._audit.log_event(
                store_id=self._store_id,
                actor_id=audit_actor,
                event_type="action_rejected",
                operation=action.action_type,
                inputs=json.loads(action.validated_payload_json),
                outcome="rejected",
                action_id=action.action_id,
            )
        log_event(
            logger,
            logging.INFO,
            "execution.reject",
            f"Action {action.action_id} status={action.status.value}",
            action_id=action.action_id,
            action_type=action.action_type,
            status=action.status.value,
        )
        return ActionDecisionResponse(
            action_id=action.action_id,
            status=action.status,
            reference_id=None,
            record=None,
            message=f"Action {action.action_id} is {action.status.value}; operational data unchanged.",
        )
