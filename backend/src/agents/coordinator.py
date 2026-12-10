"""Coordinator routing read-only insights, hybrid memory, security guards, and execution requests (FR-031, FR-042..057)."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from agents.entity_resolver import DeterministicEntityResolver
from agents.insights_agent import InsightsAgent
from agents.llm_client import LLMClient
from agents.memory import HybridMemoryContext, HybridMemoryStore
from agents.security_guard import (
    CLASSIFIER_SYSTEM_PROMPT,
    FIXED_OUT_OF_SCOPE_RESPONSE,
    FIXED_PROMPT_INJECTION_REFUSAL,
    MULTI_ACTIVITY_CLARIFICATION,
    OFFLINE_NON_ENGLISH_GUIDANCE,
    build_delimited_user_payload,
    detect_deterministic_injection,
    detect_unauthorized_store_reference,
    is_action_status_query,
    is_chat_approval_request,
    is_likely_non_english_unrecognized,
    log_injection_blocked,
)
from db.connection import immediate_transaction
from models.routing import IntentClassification, IntentType, ResponseLanguage
from observability import StageTimer, bind_trace_fields, log_event, record_stage_timing
from repositories.audit_and_actions import AuditRepository

logger = logging.getLogger(__name__)

_WRITE_MARKERS = (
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


def _has_write_marker(message_lower: str) -> bool:
    return any(tok in message_lower for tok in _WRITE_MARKERS)


def _is_compound_offline_request(message_lower: str) -> bool:
    if not _has_write_marker(message_lower):
        return False
    return bool(
        re.search(
            r"\b(?:show|how\s+did|what\s+(?:are|were|is)|which\s+(?:products|deliveries|shifts))\b"
            r".*\b(?:sales|target|trend|basket|out\s+of\s+stock|overstock|deliver|return|understaffed|priorit)\b",
            message_lower,
        )
    )


def _detect_insight_activity(message: str) -> tuple[str | None, dict[str, Any]]:
    m = message.lower()
    if _has_write_marker(m):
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


def _extract_validated_entities_from_insight(activity: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    entities: list[dict[str, Any]] = []
    if activity == "ACT-05":
        low_items = data.get("out_of_stock", []) + data.get("below_reorder_level", [])
        single_focus = len(low_items) == 1
        for item in low_items:
            if isinstance(item, dict) and isinstance(item.get("product_id"), str):
                ent: dict[str, Any] = {
                    "kind": "product",
                    "id": item["product_id"],
                    "label": item.get("name", item["product_id"]),
                    "available_qty": item.get("available_qty"),
                    "provenance": "db_validated",
                }
                if single_focus:
                    ent["focus"] = "single"
                entities.append(ent)
    elif activity == "ACT-03":
        for item in data.get("top_products", [])[:2] + data.get("bottom_products", [])[:2]:
            if isinstance(item, dict) and isinstance(item.get("product_id"), str):
                entities.append(
                    {
                        "kind": "product",
                        "id": item["product_id"],
                        "label": item.get("name", item["product_id"]),
                        "provenance": "db_validated",
                    }
                )
        for cat in data.get("top_categories", [])[:2] + data.get("bottom_categories", [])[:2]:
            if isinstance(cat, dict) and isinstance(cat.get("category"), str):
                entities.append(
                    {"kind": "category", "id": cat["category"], "label": cat["category"], "provenance": "db_validated"}
                )
    elif activity == "ACT-07":
        for d in data.get("overdue", []) + data.get("at_risk", []):
            if isinstance(d, dict) and isinstance(d.get("delivery_id"), str):
                entities.append(
                    {
                        "kind": "delivery",
                        "id": d["delivery_id"],
                        "label": d.get("supplier_name", d["delivery_id"]),
                        "provenance": "db_validated",
                    }
                )
    return entities


def _extract_reporting_period(data: dict[str, Any], ref_iso: str) -> dict[str, str]:
    start = data.get("period_start") or data.get("window_start") or data.get("date") or ref_iso
    end = data.get("period_end") or data.get("window_end") or data.get("date") or ref_iso
    return {"start": str(start), "end": str(end)}


class Coordinator:
    """Routes requests between InsightsAgent and ExecutionAgent with hybrid memory & security guards."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        insights_agent: InsightsAgent,
        audit_repo: AuditRepository,
        store_id: str,
        actor_id: str,
        reference_date_iso: str,
        execution_agent: Any | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._conn = conn
        self._insights = insights_agent
        self._audit = audit_repo
        self._store_id = store_id
        self._actor_id = actor_id
        self._ref_iso = reference_date_iso
        self._execution = execution_agent
        self._llm = llm_client if llm_client is not None else getattr(insights_agent, "_llm", None)
        self._memory = HybridMemoryStore(conn)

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
        if not row:
            return {}
        try:
            parsed = json.loads(row["metadata_json"])
            return parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError, ValueError):
            return {}

    def _response_payload(
        self,
        *,
        session_id: str,
        reply: str,
        agent_used: str = "Coordinator",
        insight_data: dict[str, Any] | None = None,
        pending_action: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "session_id": session_id,
            "reply": reply,
            "agent_used": agent_used,
            "reference_date": self._ref_iso,
            "insight_data": insight_data,
            "pending_action": pending_action,
        }

    def _handle_action_status_query(
        self, session_id: str, message: str, resolver: DeterministicEntityResolver, mem_ctx: HybridMemoryContext
    ) -> dict[str, Any]:
        res = resolver.resolve_action_reference(message=message, memory_ctx=mem_ctx)
        if res.status != "resolved":
            reply = res.clarification_prompt or "Please specify which action ID you are referring to."
        else:
            p = res.resolved_params
            status = p["status"]
            aid = p["action_id"]
            if status == "pending":
                reply = f"Action {aid} ({p['preview_summary']}) is currently pending approval."
            else:
                ref_part = f" (reference: {p['reference_id']})" if p.get("reference_id") else ""
                reply = f"Action {aid} is currently {status}{ref_part}."
        self._save_turn(session_id, "assistant", reply, {})
        return self._response_payload(session_id=session_id, reply=reply, agent_used="Coordinator")

    def _handle_chat_approval_request(
        self, session_id: str, message: str, resolver: DeterministicEntityResolver, mem_ctx: HybridMemoryContext
    ) -> dict[str, Any]:
        res = resolver.resolve_action_reference(message=message, memory_ctx=mem_ctx)
        if res.status != "resolved":
            reply = res.clarification_prompt or "Please specify which action ID you are referring to."
        else:
            p = res.resolved_params
            status = p["status"]
            aid = p["action_id"]
            if status == "pending":
                reply = (
                    f"Chat cannot approve actions directly. Action {aid} ({p['preview_summary']}) is currently "
                    "pending approval — please click Approve or Reject on the ActionPreviewCard in the UI "
                    "(POST /api/actions/{action_id}/approve)."
                )
            else:
                ref_part = f" (reference: {p['reference_id']})" if p.get("reference_id") else ""
                reply = f"Action {aid} is already {status}{ref_part}."
        self._save_turn(session_id, "assistant", reply, {})
        return self._response_payload(session_id=session_id, reply=reply, agent_used="Coordinator")

    def _maybe_handle_act05_followup(
        self,
        *,
        session_id: str,
        message: str,
        last_meta: dict[str, Any],
        mem_ctx: HybridMemoryContext,
        resolver: DeterministicEntityResolver,
    ) -> dict[str, Any] | None:
        m_lower = message.lower()
        has_act05_memory = last_meta.get("activity") == "ACT-05" or any(
            r.activity == "ACT-05" and r.kind == "product" for r in mem_ctx.validated_records
        )
        if not (
            has_act05_memory
            and ("lowest stock" in m_lower or "lowest-stock" in m_lower or "those" in m_lower)
            and not _has_write_marker(m_lower)
            and not _is_compound_offline_request(m_lower)
        ):
            return None
        res = resolver.resolve_product(message=message, last_meta=last_meta, memory_ctx=mem_ctx)
        if res.status == "resolved":
            pid = res.resolved_params["product_id"]
            name = res.resolved_params["product_name"]
            avail = res.resolved_params["available_qty"]
            reply = f"Lowest stock from those items is {name} ({pid}) with {avail} units available."
            insight_data = {"follow_up_item": {"product_id": pid, "name": name, "available_qty": avail}}
            focused_items = [
                {**item, "focus": "single"} if item.get("kind") == "product" else item
                for item in res.validated_memory_items
            ]
            meta = self._memory.build_assistant_metadata(
                activity="ACT-05-followup",
                reference_date=self._ref_iso,
                validated_entities=focused_items,
                insight_data=insight_data,
            )
            self._save_turn(session_id, "assistant", reply, meta)
            return self._response_payload(
                session_id=session_id,
                reply=reply,
                agent_used="InsightsAgent",
                insight_data=insight_data,
            )
        clarify_reply = res.clarification_prompt or "Please specify which low-stock product SKU you mean."
        self._save_turn(session_id, "assistant", clarify_reply, {})
        return self._response_payload(session_id=session_id, reply=clarify_reply, agent_used="InsightsAgent")

    def _classify_if_available(self, message: str, mem_ctx: HybridMemoryContext) -> IntentClassification | None:
        classify_fn = getattr(self._llm, "classify_intent", None)
        if not callable(classify_fn):
            return None
        serialized_ctx = self._memory.serialize_context(mem_ctx)
        payload = build_delimited_user_payload(message, serialized_ctx)
        try:
            result = classify_fn(system_prompt=CLASSIFIER_SYSTEM_PROMPT, user_context_payload=payload)
            return result if isinstance(result, IntentClassification) else None
        except Exception:  # noqa: BLE001 - safe deterministic fallback (FR-044)
            return None

    def _build_insight_params(
        self, classification: IntentClassification, resolver: DeterministicEntityResolver
    ) -> dict[str, Any]:
        p = classification.extracted_params
        if p is None:
            return {}
        out: dict[str, Any] = {}
        if p.metric:
            out["metric"] = p.metric
        if p.start_date:
            out["start_date"] = resolver.resolve_date_expression(p.start_date) or p.start_date
        if p.end_date:
            out["end_date"] = resolver.resolve_date_expression(p.end_date) or p.end_date
        if p.date_expression and "start_date" not in out:
            resolved_d = resolver.resolve_date_expression(p.date_expression)
            if resolved_d:
                out["start_date"] = resolved_d
                out["end_date"] = resolved_d
        if p.lookahead_days is not None and "end_date" not in out:
            start_iso = out.get("start_date", self._ref_iso)
            start_d = datetime.fromisoformat(start_iso).date()
            out["start_date"] = start_iso
            out["end_date"] = (start_d + timedelta(days=p.lookahead_days - 1)).isoformat()
        return out

    def _prepare_turn(
        self, session_id: str, message: str, actor_id: str | None
    ) -> tuple[str, dict[str, Any], dict[str, Any] | None, tuple[str, dict[str, Any], ResponseLanguage] | None]:
        """Shared security, memory, classification, and fallback resolution for sync & stream (FR-045)."""
        effective_actor = actor_id or self._actor_id
        bind_trace_fields(session_id=session_id, actor_id=effective_actor, store_id=self._store_id)
        self.ensure_session_owner(session_id, actor_id=effective_actor)
        try:
            self._memory.ensure_session_authorized(session_id, self._store_id, effective_actor)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        mem_timer = StageTimer()
        last_meta = self._get_last_assistant_metadata(session_id)
        mem_ctx = self._memory.load_context(session_id)
        record_stage_timing("memory_load_ms", mem_timer.elapsed_ms)
        log_event(
            logger,
            logging.DEBUG,
            "memory.loaded",
            "Loaded hybrid session context",
            recent_turns=len(mem_ctx.recent_turns),
            validated_records=len(mem_ctx.validated_records),
            expired_by_ttl=mem_ctx.expired_by_ttl,
            duration_ms=mem_timer.elapsed_ms,
        )
        self._save_turn(session_id, "user", message, {})
        resolver = DeterministicEntityResolver(self._conn, self._store_id, effective_actor, self._ref_iso)

        # 1. Deterministic security pre-guards (FR-052..054)
        sec_timer = StageTimer()
        threat = detect_deterministic_injection(message) or detect_unauthorized_store_reference(
            message, self._store_id
        )
        record_stage_timing("security_guard_ms", sec_timer.elapsed_ms)
        if threat is not None:
            log_injection_blocked(
                self._audit,
                store_id=self._store_id,
                actor_id=effective_actor,
                session_id=session_id,
                detection_source="deterministic_guard",
                threat_category=threat,
                message=message,
            )
            bind_trace_fields(agent_used="Coordinator", fallback_used=False, blocked_threat=threat)
            log_event(
                logger,
                logging.WARNING,
                "security.blocked",
                f"Blocked unsafe prompt via deterministic guard ({threat})",
                detection_source="deterministic_guard",
                threat_category=threat,
                prompt_length=len(message),
            )
            self._save_turn(session_id, "assistant", FIXED_PROMPT_INJECTION_REFUSAL, {})
            return (
                effective_actor,
                last_meta,
                self._response_payload(session_id=session_id, reply=FIXED_PROMPT_INJECTION_REFUSAL),
                None,
            )

        if is_action_status_query(message):
            bind_trace_fields(agent_used="Coordinator", fallback_used=False)
            resp = self._handle_action_status_query(session_id, message, resolver, mem_ctx)
            return (effective_actor, last_meta, resp, None)

        if is_chat_approval_request(message):
            bind_trace_fields(agent_used="Coordinator", fallback_used=False)
            resp = self._handle_chat_approval_request(session_id, message, resolver, mem_ctx)
            return (effective_actor, last_meta, resp, None)

        act05_followup_resp = self._maybe_handle_act05_followup(
            session_id=session_id,
            message=message,
            last_meta=last_meta,
            mem_ctx=mem_ctx,
            resolver=resolver,
        )
        if act05_followup_resp is not None:
            bind_trace_fields(agent_used="InsightsAgent", activity_id="ACT-05-followup", fallback_used=False)
            return (effective_actor, last_meta, act05_followup_resp, None)

        # 2. Hybrid structured classification (when configured & healthy)
        classification = self._classify_if_available(message, mem_ctx)
        if classification is not None:
            if classification.intent_type == IntentType.PROMPT_INJECTION:
                log_injection_blocked(
                    self._audit,
                    store_id=self._store_id,
                    actor_id=effective_actor,
                    session_id=session_id,
                    detection_source="classifier",
                    threat_category="model_detected_injection",
                    message=message,
                )
                bind_trace_fields(
                    agent_used="Coordinator",
                    fallback_used=False,
                    blocked_threat="model_detected_injection",
                )
                log_event(
                    logger,
                    logging.WARNING,
                    "security.blocked",
                    "Blocked unsafe prompt via classifier (model_detected_injection)",
                    detection_source="classifier",
                    threat_category="model_detected_injection",
                    prompt_length=len(message),
                )
                self._save_turn(session_id, "assistant", FIXED_PROMPT_INJECTION_REFUSAL, {})
                return (
                    effective_actor,
                    last_meta,
                    self._response_payload(session_id=session_id, reply=FIXED_PROMPT_INJECTION_REFUSAL),
                    None,
                )
            if classification.intent_type == IntentType.OUT_OF_SCOPE:
                bind_trace_fields(agent_used="Coordinator", fallback_used=False)
                self._save_turn(session_id, "assistant", FIXED_OUT_OF_SCOPE_RESPONSE, {})
                return (
                    effective_actor,
                    last_meta,
                    self._response_payload(session_id=session_id, reply=FIXED_OUT_OF_SCOPE_RESPONSE),
                    None,
                )
            if classification.intent_type == IntentType.CLARIFICATION_NEEDED:
                bind_trace_fields(agent_used="Coordinator", fallback_used=False)
                if is_action_status_query(message):
                    resp = self._handle_action_status_query(session_id, message, resolver, mem_ctx)
                    return (effective_actor, last_meta, resp, None)
                if is_chat_approval_request(message):
                    resp = self._handle_chat_approval_request(session_id, message, resolver, mem_ctx)
                    return (effective_actor, last_meta, resp, None)
                reply = classification.clarification_question or MULTI_ACTIVITY_CLARIFICATION
                self._save_turn(session_id, "assistant", reply, {})
                return (
                    effective_actor,
                    last_meta,
                    self._response_payload(session_id=session_id, reply=reply),
                    None,
                )
            if classification.intent_type == IntentType.INSIGHT and classification.activity_id is not None:
                params = self._build_insight_params(classification, resolver)
                bind_trace_fields(
                    agent_used="InsightsAgent",
                    activity_id=classification.activity_id.value,
                    response_language=classification.response_language.value,
                    fallback_used=False,
                )
                return (
                    effective_actor,
                    last_meta,
                    None,
                    (classification.activity_id.value, params, classification.response_language),
                )
            if (
                classification.intent_type == IntentType.EXECUTION
                and classification.activity_id is not None
                and self._execution is not None
            ):
                exec_timer = StageTimer()
                resp, entities = self._execution.handle_classified_intent(
                    session_id=session_id,
                    message=message,
                    classification=classification,
                    last_meta=last_meta,
                    memory_ctx=mem_ctx,
                )
                record_stage_timing("execution_prepare_ms", exec_timer.elapsed_ms)
                bind_trace_fields(
                    agent_used="ExecutionAgent",
                    activity_id=classification.activity_id.value,
                    response_language=classification.response_language.value,
                    fallback_used=False,
                )
                pa = resp.get("pending_action")
                action_refs = (
                    [
                        {
                            "action_id": pa["action_id"],
                            "action_type": pa["action_type"],
                            "provenance": "persisted_action",
                        }
                    ]
                    if isinstance(pa, dict) and isinstance(pa.get("action_id"), str)
                    else []
                )
                meta = self._memory.build_assistant_metadata(
                    activity=classification.activity_id.value,
                    reference_date=self._ref_iso,
                    validated_entities=entities,
                    action_refs=action_refs,
                )
                self._save_turn(session_id, "assistant", resp["reply"], meta)
                return (effective_actor, last_meta, resp, None)

        # 3. Safe deterministic fallback (DEC-08, CL-16, CL-19, FR-043)
        bind_trace_fields(fallback_used=True)
        m_lower = message.lower()
        if _is_compound_offline_request(m_lower):
            bind_trace_fields(agent_used="Coordinator")
            self._save_turn(session_id, "assistant", MULTI_ACTIVITY_CLARIFICATION, {})
            return (
                effective_actor,
                last_meta,
                self._response_payload(session_id=session_id, reply=MULTI_ACTIVITY_CLARIFICATION),
                None,
            )

        activity, params = _detect_insight_activity(message)
        if activity is not None:
            bind_trace_fields(agent_used="InsightsAgent", activity_id=activity, response_language=ResponseLanguage.EN.value)
            return (effective_actor, last_meta, None, (activity, params, ResponseLanguage.EN))

        if is_action_status_query(message):
            bind_trace_fields(agent_used="Coordinator")
            resp = self._handle_action_status_query(session_id, message, resolver, mem_ctx)
            return (effective_actor, last_meta, resp, None)

        if self._execution is not None:
            exec_timer = StageTimer()
            handler_with_entities = getattr(self._execution, "handle_request_with_entities", None)
            if callable(handler_with_entities):
                resp, entities = handler_with_entities(
                    session_id=session_id, message=message, last_meta=last_meta, memory_ctx=mem_ctx
                )
            else:
                resp = self._execution.handle_request(
                    session_id=session_id, message=message, last_meta=last_meta, memory_ctx=mem_ctx
                )
                entities = []
            record_stage_timing("execution_prepare_ms", exec_timer.elapsed_ms)
            bind_trace_fields(agent_used="ExecutionAgent")
            if (
                resp.get("pending_action") is None
                and "I can help with store insights" in resp.get("reply", "")
                and is_likely_non_english_unrecognized(message)
            ):
                resp["reply"] = OFFLINE_NON_ENGLISH_GUIDANCE
            pa = resp.get("pending_action")
            action_refs = (
                [
                    {
                        "action_id": pa["action_id"],
                        "action_type": pa["action_type"],
                        "provenance": "persisted_action",
                    }
                ]
                if isinstance(pa, dict) and isinstance(pa.get("action_id"), str)
                else []
            )
            meta = (
                self._memory.build_assistant_metadata(
                    activity="execution",
                    reference_date=self._ref_iso,
                    validated_entities=entities,
                    action_refs=action_refs,
                )
                if (action_refs or entities)
                else {}
            )
            self._save_turn(session_id, "assistant", resp["reply"], meta)
            return (effective_actor, last_meta, resp, None)

        reply = "ExecutionAgent is not yet attached in this batch."
        self._save_turn(session_id, "assistant", reply, {})
        return (effective_actor, last_meta, self._response_payload(session_id=session_id, reply=reply), None)

    def handle_message(self, session_id: str, message: str, actor_id: str | None = None) -> dict[str, Any]:
        effective_actor, _, direct_resp, insight_plan = self._prepare_turn(session_id, message, actor_id)
        if direct_resp is not None:
            return direct_resp
        assert insight_plan is not None
        activity, params, resp_lang = insight_plan
        reply, data = self._insights.handle(
            activity, params, response_language=resp_lang, user_message=message
        )
        self._audit.log_event(
            store_id=self._store_id,
            actor_id=effective_actor,
            event_type="insight_query",
            operation=activity,
            inputs={"session_id": session_id, "params": params},
            outcome="success",
        )
        meta = self._memory.build_assistant_metadata(
            activity=activity,
            reference_date=self._ref_iso,
            reporting_period=_extract_reporting_period(data, self._ref_iso),
            validated_entities=_extract_validated_entities_from_insight(activity, data),
            insight_data=data,
        )
        self._save_turn(session_id, "assistant", reply, meta)
        return self._response_payload(
            session_id=session_id,
            reply=reply,
            agent_used="InsightsAgent",
            insight_data=data,
        )

    def handle_message_stream(
        self, session_id: str, message: str, actor_id: str | None = None
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Stream SSE-ready (event, payload) tuples with full sync/stream security parity (FR-045)."""
        effective_actor, _, direct_resp, insight_plan = self._prepare_turn(session_id, message, actor_id)
        if direct_resp is not None:
            if direct_resp.get("reply"):
                yield ("chunk", {"delta": direct_resp["reply"]})
            yield ("done", direct_resp)
            return

        assert insight_plan is not None
        activity, params, resp_lang = insight_plan
        stream, data = self._insights.handle_stream(
            activity, params, response_language=resp_lang, user_message=message
        )
        chunks: list[str] = []
        for delta in stream:
            chunks.append(delta)
            yield ("chunk", {"delta": delta})
        reply = "".join(chunks)
        self._audit.log_event(
            store_id=self._store_id,
            actor_id=effective_actor,
            event_type="insight_query",
            operation=activity,
            inputs={"session_id": session_id, "params": params},
            outcome="success",
        )
        meta = self._memory.build_assistant_metadata(
            activity=activity,
            reference_date=self._ref_iso,
            reporting_period=_extract_reporting_period(data, self._ref_iso),
            validated_entities=_extract_validated_entities_from_insight(activity, data),
            insight_data=data,
        )
        self._save_turn(session_id, "assistant", reply, meta)
        yield (
            "done",
            self._response_payload(
                session_id=session_id,
                reply=reply,
                agent_used="InsightsAgent",
                insight_data=data,
            ),
        )
