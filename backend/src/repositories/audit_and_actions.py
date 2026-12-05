"""Append-only audit logging and atomic PendingAction idempotency repositories."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any

from db.connection import immediate_transaction
from models.domain import AuditLogEntry, PendingAction, PendingActionStatus

_SECRET_KEYS = {"api_key", "gemini_api_key", "token", "secret", "password", "authorization"}


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _redact_secrets(value: Any) -> Any:
    """Recursively redact sensitive keys before writing audit records (NFR-001)."""
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if k.lower() in _SECRET_KEYS else _redact_secrets(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_secrets(item) for item in value]
    return value


def _row_to_pending_action(row: sqlite3.Row) -> PendingAction:
    return PendingAction(
        action_id=row["action_id"],
        store_id=row["store_id"],
        actor_id=row["actor_id"],
        action_type=row["action_type"],
        validated_payload_json=row["validated_payload_json"],
        preview_summary=row["preview_summary"],
        status=PendingActionStatus(row["status"]),
        reference_id=row["reference_id"],
        outcome_json=row["outcome_json"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class AuditRepository:
    """Append-only audit log repository (FR-035, NFR-001)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def log_event(
        self,
        *,
        store_id: str,
        actor_id: str,
        event_type: str,
        operation: str,
        inputs: dict[str, Any],
        outcome: str,
        action_id: str | None = None,
        reference_id: str | None = None,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            event_id=f"EVT-{uuid.uuid4().hex[:12].upper()}",
            timestamp=_utc_now_iso(),
            store_id=store_id,
            actor_id=actor_id,
            action_id=action_id,
            event_type=event_type,
            operation=operation,
            inputs_json=json.dumps(_redact_secrets(inputs), sort_keys=True),
            outcome=outcome,
            reference_id=reference_id,
        )
        with immediate_transaction(self._conn):
            self._conn.execute(
                """INSERT INTO audit_logs
                   (event_id, timestamp, store_id, actor_id, action_id, event_type, operation,
                    inputs_json, outcome, reference_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    entry.event_id,
                    entry.timestamp,
                    entry.store_id,
                    entry.actor_id,
                    entry.action_id,
                    entry.event_type,
                    entry.operation,
                    entry.inputs_json,
                    entry.outcome,
                    entry.reference_id,
                ),
            )
        return entry

    def list_events(self, store_id: str, limit: int = 100, offset: int = 0) -> list[AuditLogEntry]:
        rows = self._conn.execute(
            "SELECT * FROM audit_logs WHERE store_id = ? ORDER BY rowid ASC LIMIT ? OFFSET ?",
            (store_id, limit, offset),
        ).fetchall()
        return [
            AuditLogEntry(
                event_id=r["event_id"],
                timestamp=r["timestamp"],
                store_id=r["store_id"],
                actor_id=r["actor_id"],
                action_id=r["action_id"],
                event_type=r["event_type"],
                operation=r["operation"],
                inputs_json=r["inputs_json"],
                outcome=r["outcome"],
                reference_id=r["reference_id"],
            )
            for r in rows
        ]


class PendingActionRepository:
    """Atomic state-machine and action_id idempotency store (FR-036, CL-07, PLAN-01)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create_pending(
        self,
        *,
        store_id: str,
        actor_id: str,
        action_type: str,
        payload: dict[str, Any],
        preview_summary: str,
        action_id: str | None = None,
    ) -> PendingAction:
        now = _utc_now_iso()
        aid = action_id or f"ACT-{uuid.uuid4().hex[:12].upper()}"
        payload_json = json.dumps(payload, sort_keys=True)
        with immediate_transaction(self._conn):
            self._conn.execute(
                """INSERT INTO pending_actions
                   (action_id, store_id, actor_id, action_type, validated_payload_json,
                    preview_summary, status, reference_id, outcome_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, ?, ?)""",
                (aid, store_id, actor_id, action_type, payload_json, preview_summary, now, now),
            )
        row = self._conn.execute(
            "SELECT * FROM pending_actions WHERE action_id = ?", (aid,)
        ).fetchone()
        return _row_to_pending_action(row)

    def get_action(self, action_id: str, store_id: str) -> PendingAction | None:
        row = self._conn.execute(
            "SELECT * FROM pending_actions WHERE action_id = ? AND store_id = ?",
            (action_id, store_id),
        ).fetchone()
        return _row_to_pending_action(row) if row else None

    def claim_for_execution(self, action_id: str, store_id: str) -> tuple[str, PendingAction | None]:
        """Atomically claim a pending action (`pending -> approved`) to block concurrent double-execution."""
        now = _utc_now_iso()
        with immediate_transaction(self._conn):
            cur = self._conn.execute(
                """UPDATE pending_actions
                   SET status = 'approved', updated_at = ?
                   WHERE action_id = ? AND store_id = ? AND status = 'pending'""",
                (now, action_id, store_id),
            )
            row = self._conn.execute(
                "SELECT * FROM pending_actions WHERE action_id = ? AND store_id = ?",
                (action_id, store_id),
            ).fetchone()
            if row is None:
                return ("not_found", None)
            action = _row_to_pending_action(row)
            if cur.rowcount == 1:
                return ("claimed", action)
            if action.status == PendingActionStatus.APPROVED:
                return ("in_flight", action)
            return (action.status.value, action)

    def mark_executed(
        self, action_id: str, store_id: str, reference_id: str, outcome: dict[str, Any]
    ) -> PendingAction:
        now = _utc_now_iso()
        outcome_json = json.dumps(outcome, sort_keys=True)
        with immediate_transaction(self._conn):
            self._conn.execute(
                """UPDATE pending_actions
                   SET status = 'executed', reference_id = ?, outcome_json = ?, updated_at = ?
                   WHERE action_id = ? AND store_id = ? AND status = 'approved'""",
                (reference_id, outcome_json, now, action_id, store_id),
            )
        action = self.get_action(action_id, store_id)
        if action is None:
            raise RuntimeError(f"PendingAction {action_id} disappeared after mark_executed")
        return action

    def mark_failed(self, action_id: str, store_id: str, outcome: dict[str, Any]) -> PendingAction:
        now = _utc_now_iso()
        outcome_json = json.dumps(outcome, sort_keys=True)
        with immediate_transaction(self._conn):
            self._conn.execute(
                """UPDATE pending_actions
                   SET status = 'failed', outcome_json = ?, updated_at = ?
                   WHERE action_id = ? AND store_id = ? AND status = 'approved'""",
                (outcome_json, now, action_id, store_id),
            )
        action = self.get_action(action_id, store_id)
        if action is None:
            raise RuntimeError(f"PendingAction {action_id} disappeared after mark_failed")
        return action

    def reject_action(self, action_id: str, store_id: str) -> tuple[str, PendingAction | None]:
        """Transition `pending -> rejected`; idempotent on `rejected`; conflict on other states."""
        now = _utc_now_iso()
        with immediate_transaction(self._conn):
            row = self._conn.execute(
                "SELECT * FROM pending_actions WHERE action_id = ? AND store_id = ?",
                (action_id, store_id),
            ).fetchone()
            if row is None:
                return ("not_found", None)
            action = _row_to_pending_action(row)
            if action.status == PendingActionStatus.PENDING:
                self._conn.execute(
                    """UPDATE pending_actions
                       SET status = 'rejected', updated_at = ?
                       WHERE action_id = ? AND store_id = ? AND status = 'pending'""",
                    (now, action_id, store_id),
                )
                updated = self._conn.execute(
                    "SELECT * FROM pending_actions WHERE action_id = ? AND store_id = ?",
                    (action_id, store_id),
                ).fetchone()
                return ("rejected", _row_to_pending_action(updated))
            if action.status == PendingActionStatus.REJECTED:
                return ("already_rejected", action)
            return ("conflict", action)

