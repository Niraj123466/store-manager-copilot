"""Coordinator routing read-only insights, follow-ups, and execution requests (FR-031, FR-033)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from agents.insights_agent import InsightsAgent
from db.connection import immediate_transaction
from repositories.audit_and_actions import AuditRepository


def _detect_insight_activity(message: str) -> tuple[str | None, dict[str, Any]]:
    m = message.lower()
    # Do not hijack explicit execution/write commands that mention words like "today", "priority", or "low stock".
    write_markers = (
        "replenish",
        "requisition",
        "transfer",
        "stock count",
        "stock-count",
        "cycle count",
        "mismatch",
        "investigat",
        "dispos",
        "shelf-refill",
        "shelf refill",
        "merchandising",
        "price label",
        "price correction",
        "promotion",
        "markdown",
        "discrepancy",
        "supplier follow",
        "complaint",
        "refund",
        "roster",
        "checklist",
        "maintenance",
        "safety",
        "incident",
        "area manager",
        "close task",
        "update task",
        "reschedule",
        "escalate",
    )
    if any(tok in m for tok in write_markers):
        return (None, {})
    if "yesterday" in m and ("sales" in m or "target" in m):
        return ("ACT-01", {})
    if "seven days" in m or "7 days" in m or "trend" in m:
        return ("ACT-02", {})
    if "best" in m or "worst" in m or "rank" in m or "selling" in m:
        metric = "units_sold" if "quantity" in m or "units" in m else "net_sales"
        return ("ACT-03", {"metric": metric})
    if "basket" in m or "transaction count" in m:
        return ("ACT-04", {})
    if "out of stock" in m or "low stock" in m or "low on stock" in m or "reorder" in m:
        return ("ACT-05", {})
    if "overstock" in m or "slow-moving" in m or "slow moving" in m:
        return ("ACT-06", {})
    if "deliver" in m and ("overdue" in m or "at risk" in m or "risk" in m):
        return ("ACT-07", {})
    if "return" in m and ("high" in m or "rate" in m or "exception" in m):
        return ("ACT-08", {})
    if "understaffed" in m or ("shift" in m and "coverage" in m):
        return ("ACT-09", {})
    if "address first" in m or "priorit" in m or "today" in m:
        return ("ACT-10", {})
    return (None, {})


class Coordinator:
    """Routes requests between InsightsAgent and ExecutionAgent while preserving conversation turns."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        insights_agent: InsightsAgent,
        audit_repo: AuditRepository,
        store_id: str,
        actor_id: str,
        reference_date_iso: str,
        execution_agent: Any | None = None,
    ) -> None:
        self._conn = conn
        self._insights = insights_agent
        self._audit = audit_repo
        self._store_id = store_id
        self._actor_id = actor_id
        self._ref_iso = reference_date_iso
        self._execution = execution_agent

    def ensure_session_owner(self, session_id: str, actor_id: str | None = None) -> None:
        owner = actor_id or self._actor_id
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with immediate_transaction(self._conn):
            row = self._conn.execute(
                "SELECT store_id, actor_id FROM session_owners WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO session_owners (session_id, store_id, actor_id, created_at) VALUES (?, ?, ?, ?)",
                    (session_id, self._store_id, owner, now),
                )
            elif row["store_id"] != self._store_id or row["actor_id"] != owner:
                raise HTTPException(status_code=403, detail="Session belongs to another actor or store")

    def _save_turn(self, session_id: str, role: str, content: str, metadata: dict[str, Any]) -> None:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with immediate_transaction(self._conn):
            self._conn.execute(
                """INSERT INTO conversation_turns (session_id, role, content, metadata_json, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (session_id, role, content, json.dumps(metadata, sort_keys=True), now),
            )

    def _get_last_assistant_metadata(self, session_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            """SELECT metadata_json FROM conversation_turns
               WHERE session_id = ? AND role = 'assistant'
               ORDER BY turn_id DESC LIMIT 1""",
            (session_id,),
        ).fetchone()
        return json.loads(row["metadata_json"]) if row else {}

    def handle_message(self, session_id: str, message: str, actor_id: str | None = None) -> dict[str, Any]:
        self.ensure_session_owner(session_id, actor_id=actor_id)
        last_meta = self._get_last_assistant_metadata(session_id)
        self._save_turn(session_id, "user", message, {})

        # Follow-up resolution (FR-033)
        m_lower = message.lower()
        if ("lowest stock" in m_lower or "those" in m_lower) and last_meta.get("activity") == "ACT-05":
            prev = last_meta.get("insight_data", {})
            combined = prev.get("out_of_stock", []) + prev.get("below_reorder_level", [])
            if combined:
                lowest = min(combined, key=lambda item: (int(item["available_qty"]), item["product_id"]))
                reply = f"Lowest stock from those items is {lowest['name']} ({lowest['product_id']}) with {lowest['available_qty']} units available."
                resp = {
                    "session_id": session_id,
                    "reply": reply,
                    "agent_used": "InsightsAgent",
                    "reference_date": self._ref_iso,
                    "insight_data": {"follow_up_item": lowest},
                    "pending_action": None,
                }
                self._save_turn(session_id, "assistant", reply, {"activity": "ACT-05-followup", "insight_data": resp["insight_data"]})
                return resp

        activity, params = _detect_insight_activity(message)
        if activity is not None:
            reply, data = self._insights.handle(activity, params)
            self._audit.log_event(
                store_id=self._store_id,
                actor_id=actor_id or self._actor_id,
                event_type="insight_query",
                operation=activity,
                inputs={"session_id": session_id, "params": params},
                outcome="success",
            )
            self._save_turn(session_id, "assistant", reply, {"activity": activity, "insight_data": data})
            return {
                "session_id": session_id,
                "reply": reply,
                "agent_used": "InsightsAgent",
                "reference_date": self._ref_iso,
                "insight_data": data,
                "pending_action": None,
            }

        if self._execution is not None:
            return self._execution.handle_request(session_id=session_id, message=message, last_meta=last_meta)

        reply = "ExecutionAgent is not yet attached in this batch."
        self._save_turn(session_id, "assistant", reply, {})
        return {
            "session_id": session_id,
            "reply": reply,
            "agent_used": "Coordinator",
            "reference_date": self._ref_iso,
            "insight_data": None,
            "pending_action": None,
        }

    def handle_message_stream(
        self, session_id: str, message: str, actor_id: str | None = None
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Stream SSE-ready (event, payload) tuples for chat responses."""
        self.ensure_session_owner(session_id, actor_id=actor_id)
        last_meta = self._get_last_assistant_metadata(session_id)
        activity, params = _detect_insight_activity(message)
        m_lower = message.lower()
        is_followup = ("lowest stock" in m_lower or "those" in m_lower) and last_meta.get("activity") == "ACT-05"

        if activity is not None and not is_followup:
            self._save_turn(session_id, "user", message, {})
            stream, data = self._insights.handle_stream(activity, params)
            chunks: list[str] = []
            for delta in stream:
                chunks.append(delta)
                yield ("chunk", {"delta": delta})
            reply = "".join(chunks)
            self._audit.log_event(
                store_id=self._store_id,
                actor_id=actor_id or self._actor_id,
                event_type="insight_query",
                operation=activity,
                inputs={"session_id": session_id, "params": params},
                outcome="success",
            )
            self._save_turn(session_id, "assistant", reply, {"activity": activity, "insight_data": data})
            yield (
                "done",
                {
                    "session_id": session_id,
                    "reply": reply,
                    "agent_used": "InsightsAgent",
                    "reference_date": self._ref_iso,
                    "insight_data": data,
                    "pending_action": None,
                },
            )
            return

        resp = self.handle_message(session_id, message, actor_id=actor_id)
        if resp.get("reply"):
            yield ("chunk", {"delta": resp["reply"]})
        yield ("done", resp)

