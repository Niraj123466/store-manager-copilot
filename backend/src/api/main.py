"""FastAPI application factory and REST endpoints (contracts/api-and-tools.md §1)."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from agents.coordinator import Coordinator
from agents.execution_agent import ExecutionAgent, RecordLookup, ToolDispatcher
from agents.insights_agent import InsightsAgent
from agents.llm_client import DeterministicFallbackLLMClient, GeminiLLMClient, LLMClient
from config import Settings
from db.connection import get_connection
from db.seed import seed_database
from models.contracts import (
    ActionDecisionResponse,
    ChatRequest,
    ChatResponse,
    HealthResponse,
    ToolResult,
)
from models.domain import AuditLogEntry
from repositories.audit_and_actions import AuditRepository, PendingActionRepository
from repositories.read_repos import ReadOnlyStoreRepository
from repositories.write_repos import WriteStoreRepository
from tools.execution_tools import ExecutionToolkit
from tools.insights_tools import InsightsToolkit


def _default_lookup(conn: sqlite3.Connection, store_id: str) -> RecordLookup:
    def _find(ref_id: str) -> dict[str, Any] | None:
        queries = [
            ("task", "SELECT * FROM tasks_and_tickets WHERE task_id = ? AND store_id = ?"),
            ("request", "SELECT * FROM operational_requests WHERE request_id = ? AND store_id = ?"),
            ("discrepancy", "SELECT * FROM goods_receipt_discrepancies WHERE discrepancy_id = ? AND store_id = ?"),
            ("notification", "SELECT * FROM mock_notifications WHERE notification_id = ? AND store_id = ?"),
        ]
        for kind, sql in queries:
            row = conn.execute(sql, (ref_id, store_id)).fetchone()
            if row is not None:
                return {"record_kind": kind, **dict(row)}
        return None

    return _find


def _default_dispatcher(action_type: str, payload: dict[str, Any], action_id: str) -> ToolResult:
    return ToolResult(ok=False, error=f"No execution tool registered yet for {action_type}")


def create_app(
    settings: Settings | None = None,
    db_conn: sqlite3.Connection | None = None,
    llm_client: LLMClient | None = None,
    tool_dispatcher: ToolDispatcher | None = None,
    record_lookup: RecordLookup | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    conn = db_conn or get_connection(cfg.db_path)
    seed_database(conn, reference_date=cfg.reference_date)

    llm = llm_client or (
        GeminiLLMClient(api_key=cfg.gemini_api_key, model=cfg.gemini_model)
        if cfg.gemini_api_key
        else DeterministicFallbackLLMClient()
    )
    read_repo = ReadOnlyStoreRepository(conn)
    audit_repo = AuditRepository(conn)
    pending_repo = PendingActionRepository(conn)

    insights_toolkit = InsightsToolkit(read_repo, cfg.store_id, cfg.reference_date)
    insights_agent = InsightsAgent(insights_toolkit, llm)

    lookup = record_lookup or _default_lookup(conn, cfg.store_id)
    if tool_dispatcher is not None:
        dispatcher = tool_dispatcher
    else:
        write_repo = WriteStoreRepository(conn)
        exec_toolkit = ExecutionToolkit(write_repo, cfg.store_id, cfg.actor_id, cfg.reference_date.isoformat())
        dispatcher = exec_toolkit.dispatch
    execution_agent = ExecutionAgent(
        conn=conn,
        pending_repo=pending_repo,
        audit_repo=audit_repo,
        store_id=cfg.store_id,
        actor_id=cfg.actor_id,
        reference_date_iso=cfg.reference_date.isoformat(),
        tool_dispatcher=dispatcher,
        record_lookup=lookup,
    )
    coordinator = Coordinator(
        conn=conn,
        insights_agent=insights_agent,
        audit_repo=audit_repo,
        store_id=cfg.store_id,
        actor_id=cfg.actor_id,
        reference_date_iso=cfg.reference_date.isoformat(),
        execution_agent=execution_agent,
    )

    app = FastAPI(title="Store Manager Copilot API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.execution_agent = execution_agent

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            store_id=cfg.store_id,
            reference_date=cfg.reference_date.isoformat(),
        )

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(req: ChatRequest) -> ChatResponse:
        result = coordinator.handle_message(req.session_id, req.message)
        return ChatResponse(**result)

    @app.post("/api/actions/{action_id}/approve", response_model=ActionDecisionResponse)
    def approve_action(action_id: str) -> ActionDecisionResponse:
        return execution_agent.approve_action(action_id)

    @app.post("/api/actions/{action_id}/reject", response_model=ActionDecisionResponse)
    def reject_action(action_id: str) -> ActionDecisionResponse:
        return execution_agent.reject_action(action_id)

    @app.get("/api/records/{ref_id}")
    def get_record(ref_id: str) -> dict[str, Any]:
        found = lookup(ref_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"Record {ref_id} not found in {cfg.store_id}")
        return found

    @app.get("/api/audit", response_model=list[AuditLogEntry])
    def get_audit() -> list[AuditLogEntry]:
        return audit_repo.list_events(cfg.store_id)

    return app


app = create_app()

