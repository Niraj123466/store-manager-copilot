"""FastAPI application factory and REST endpoints (contracts/api-and-tools.md §1)."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from agents.coordinator import Coordinator
from agents.execution_agent import ExecutionAgent, RecordLookup, ToolDispatcher
from agents.insights_agent import InsightsAgent
from agents.llm_client import DeterministicFallbackLLMClient, GeminiLLMClient, LLMClient
from auth import AuthActor, create_access_token, verify_access_token
from config import TRUSTED_ACTOR_ID, TRUSTED_STORE_ID, Settings
from db.connection import ensure_thread_safe_connection, get_connection
from db.seed import seed_database
from models.contracts import (
    ActionDecisionResponse,
    ChatRequest,
    ChatResponse,
    HealthResponse,
    ToolResult,
)
from models.domain import AuditLogEntry
from observability import (
    RequestTrace,
    StageTimer,
    bind_trace_fields,
    configure_logging,
    get_trace_context,
    log_event,
    new_request_id,
    reset_trace_context,
    set_trace_context,
)
from repositories.audit_and_actions import AuditRepository, PendingActionRepository
from repositories.read_repos import ReadOnlyStoreRepository
from repositories.write_repos import WriteStoreRepository
from tools.execution_tools import ExecutionToolkit
from tools.insights_tools import InsightsToolkit


class LoginRequest(BaseModel):
    actor_id: str = TRUSTED_ACTOR_ID
    store_id: str = TRUSTED_STORE_ID


def get_current_actor(
    request: Request,
    authorization: str | None = Header(default=None),
) -> AuthActor:
    """Validate Bearer token from Authorization header and enforce store scope."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization[7:].strip()
    actor = verify_access_token(token, request.app.state.auth_secret)
    if actor.store_id != request.app.state.store_id:
        request.app.state.audit_repo.log_event(
            store_id=request.app.state.store_id,
            actor_id=actor.actor_id,
            event_type="auth_rejected",
            operation="bearer_store_check",
            inputs={"claimed_store_id": actor.store_id},
            outcome="rejected_403",
        )
        raise HTTPException(status_code=403, detail="Actor is not authorized for this store")
    bind_trace_fields(actor_id=actor.actor_id, store_id=actor.store_id)
    return actor


ActorDep = Annotated[AuthActor, Depends(get_current_actor)]


def enforce_rate_limit(request: Request, actor: ActorDep) -> AuthActor:
    """Per-actor sliding-window rate limiter (AUD-05)."""
    now = time.monotonic()
    cutoff = now - 60.0
    with request.app.state.rate_lock:
        bucket = request.app.state.rate_buckets[actor.actor_id]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= request.app.state.rate_limit_per_minute:
            raise HTTPException(status_code=429, detail="Rate limit exceeded; please retry shortly.")
        bucket.append(now)
    return actor


RateLimitedActorDep = Annotated[AuthActor, Depends(enforce_rate_limit)]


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


def _trace_summary_fields(ctx: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "actor_id",
        "session_id",
        "agent_used",
        "activity_id",
        "response_language",
        "fallback_used",
        "pending_action_id",
        "action_type",
        "placeholder_guard_ok",
        "blocked_threat",
        "stage_timings_ms",
        "message_preview",
    )
    return {k: ctx[k] for k in keys if ctx.get(k) is not None and ctx.get(k) != {}}


def create_app(
    settings: Settings | None = None,
    db_conn: sqlite3.Connection | None = None,
    llm_client: LLMClient | None = None,
    tool_dispatcher: ToolDispatcher | None = None,
    record_lookup: RecordLookup | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    configure_logging(
        terminal_level=cfg.log_level,
        log_file=cfg.log_file,
        file_level=cfg.log_file_level,
    )
    http_logger = logging.getLogger("store_copilot.http")
    owns_conn = db_conn is None
    conn = ensure_thread_safe_connection(db_conn) if db_conn is not None else get_connection(cfg.db_path)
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

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if owns_conn:
                conn.close()

    app = FastAPI(title="Store Manager Copilot API", version="0.1.0", lifespan=_lifespan)

    @app.middleware("http")
    async def _request_tracing_middleware(request: Request, call_next: Any) -> Any:
        req_id = new_request_id(request.headers.get("X-Request-ID"))
        request.state.streaming_handled = False
        token = set_trace_context(
            {
                "request_id": req_id,
                "store_id": cfg.store_id,
                "method": request.method,
                "path": request.url.path,
            }
        )
        timer = StageTimer()
        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = timer.elapsed_ms
            ctx = get_trace_context()
            log_event(
                http_logger,
                logging.ERROR,
                "http.error",
                f"{request.method} {request.url.path} -> 500 ({elapsed_ms}ms)",
                exc_info=True,
                method=request.method,
                path=request.url.path,
                status_code=500,
                total_ms=elapsed_ms,
                error_type=type(exc).__name__,
                **_trace_summary_fields(ctx),
            )
            reset_trace_context(token)
            raise

        response.headers["X-Request-ID"] = req_id
        try:
            if not getattr(request.state, "streaming_handled", False):
                elapsed_ms = timer.elapsed_ms
                status_code = response.status_code
                lvl = (
                    logging.ERROR
                    if status_code >= 500
                    else (logging.WARNING if status_code >= 400 else logging.INFO)
                )
                ctx = get_trace_context()
                log_event(
                    http_logger,
                    lvl,
                    "http.request",
                    f"{request.method} {request.url.path} -> {status_code}",
                    method=request.method,
                    path=request.url.path,
                    status_code=status_code,
                    total_ms=elapsed_ms,
                    **_trace_summary_fields(ctx),
                )
        finally:
            reset_trace_context(token)
        return response

    @app.exception_handler(sqlite3.OperationalError)
    def _sqlite_operational_error_handler(_request: Request, _exc: sqlite3.OperationalError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": "Database temporarily busy; please retry."},
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.execution_agent = execution_agent
    app.state.audit_repo = audit_repo
    app.state.auth_secret = cfg.auth_secret
    app.state.store_id = cfg.store_id
    app.state.rate_lock = threading.Lock()
    app.state.rate_buckets = defaultdict(deque)
    app.state.rate_limit_per_minute = cfg.rate_limit_per_minute

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            store_id=cfg.store_id,
            reference_date=cfg.reference_date.isoformat(),
        )

    @app.post("/api/auth/login")
    def login(req: LoginRequest) -> dict[str, Any]:
        if req.actor_id != cfg.actor_id or req.store_id != cfg.store_id:
            audit_repo.log_event(
                store_id=cfg.store_id,
                actor_id=req.actor_id,
                event_type="auth_rejected",
                operation="auth_login",
                inputs={"requested_actor_id": req.actor_id, "requested_store_id": req.store_id},
                outcome="rejected_403",
            )
            raise HTTPException(status_code=403, detail="Unauthorized actor or store for this local instance")
        token = create_access_token(
            actor_id=cfg.actor_id,
            store_id=cfg.store_id,
            secret=cfg.auth_secret,
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "actor_id": cfg.actor_id,
            "store_id": cfg.store_id,
            "expires_in": 3600,
        }

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(req: ChatRequest, actor: RateLimitedActorDep) -> ChatResponse:
        result = coordinator.handle_message(req.session_id, req.message, actor_id=actor.actor_id)
        if cfg.log_include_text and not get_trace_context().get("blocked_threat"):
            bind_trace_fields(message_preview=req.message[:160])
        return ChatResponse(**result)

    @app.post("/api/chat/stream")
    def chat_stream(req: ChatRequest, request: Request, actor: RateLimitedActorDep) -> StreamingResponse:
        coordinator.ensure_session_owner(req.session_id, actor_id=actor.actor_id)
        request.state.streaming_handled = True
        parent_ctx = get_trace_context()

        def _events() -> Iterator[str]:
            stream_trace = RequestTrace(
                data={
                    **parent_ctx,
                    "session_id": req.session_id,
                    "actor_id": actor.actor_id,
                    "method": "POST",
                    "path": "/api/chat/stream",
                    "stage_timings_ms": dict(parent_ctx.get("stage_timings_ms") or {}),
                }
            )
            stream_timer = StageTimer()
            first_chunk_ms: float | None = None
            chunk_count = 0
            done_payload: dict[str, Any] | None = None
            stream_err: Exception | None = None
            stream_iter = iter(
                coordinator.handle_message_stream(
                    req.session_id, req.message, actor_id=actor.actor_id
                )
            )
            try:
                while True:
                    step_token = set_trace_context(stream_trace)
                    try:
                        event_name, payload = next(stream_iter)
                    except StopIteration:
                        break
                    finally:
                        reset_trace_context(step_token)

                    if event_name == "chunk":
                        chunk_count += 1
                        if first_chunk_ms is None:
                            first_chunk_ms = stream_timer.elapsed_ms
                    elif event_name == "done":
                        done_payload = payload
                    yield f"event: {event_name}\ndata: {json.dumps(payload, default=str)}\n\n"
            except Exception as exc:
                stream_err = exc
                raise
            finally:
                total_ms = stream_timer.elapsed_ms
                ctx = stream_trace.snapshot()
                if cfg.log_include_text and not ctx.get("blocked_threat"):
                    ctx["message_preview"] = req.message[:160]
                if done_payload is not None and not ctx.get("agent_used"):
                    ctx["agent_used"] = done_payload.get("agent_used")
                status_code = 500 if stream_err is not None else (200 if done_payload is not None else 499)
                lvl = (
                    logging.ERROR
                    if stream_err is not None
                    else (logging.INFO if done_payload is not None else logging.WARNING)
                )
                log_token = set_trace_context(stream_trace)
                try:
                    log_event(
                        http_logger,
                        lvl,
                        "http.stream",
                        f"POST /api/chat/stream -> {status_code}",
                        exc_info=stream_err is not None,
                        method="POST",
                        path="/api/chat/stream",
                        status_code=status_code,
                        total_ms=total_ms,
                        ttft_ms=first_chunk_ms,
                        chunks=chunk_count,
                        error_type=type(stream_err).__name__ if stream_err is not None else None,
                        **_trace_summary_fields(ctx),
                    )
                finally:
                    reset_trace_context(log_token)

        return StreamingResponse(_events(), media_type="text/event-stream")

    @app.post("/api/actions/{action_id}/approve", response_model=ActionDecisionResponse)
    def approve_action(action_id: str, actor: RateLimitedActorDep) -> ActionDecisionResponse:
        return execution_agent.approve_action(action_id, actor_id=actor.actor_id)

    @app.post("/api/actions/{action_id}/reject", response_model=ActionDecisionResponse)
    def reject_action(action_id: str, actor: RateLimitedActorDep) -> ActionDecisionResponse:
        return execution_agent.reject_action(action_id, actor_id=actor.actor_id)

    @app.get("/api/records/{ref_id}")
    def get_record(ref_id: str, actor: ActorDep) -> dict[str, Any]:
        found = lookup(ref_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"Record {ref_id} not found in {actor.store_id}")
        return found

    @app.get("/api/audit", response_model=list[AuditLogEntry])
    def get_audit(
        actor: ActorDep,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> list[AuditLogEntry]:
        return audit_repo.list_events(actor.store_id, limit=limit, offset=offset)

    return app


class _LazyASGIApp:
    """Defer create_app() until first ASGI lifespan/request so test imports never touch default DB_PATH."""

    def __init__(self) -> None:
        self._app: FastAPI | None = None

    def _get_app(self) -> FastAPI:
        if self._app is None:
            self._app = create_app()
        return self._app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self._get_app()(scope, receive, send)


app = _LazyASGIApp()

