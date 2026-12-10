"""Structured dual-channel observability (concise terminal summaries + rotating JSONL logs, DEC-12)."""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
import uuid
from contextlib import suppress
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_TRACE_CONTEXT: ContextVar[RequestTrace | None] = ContextVar("store_copilot_trace", default=None)
_MANAGED_HANDLER_ATTR = "_smc_managed_handler"

_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")

_SENSITIVE_KEY_RE = re.compile(
    r"(?:^|_)(?:api_key|auth_secret|authorization|password|secret|raw_prompt|prompt_text|token)(?:$|_)"
    r"|(?:api_key|auth_secret|authorization|password|secret)",
    re.IGNORECASE,
)

_MAX_LOG_BYTES = 10 * 1024 * 1024
_BACKUP_COUNT = 5


@dataclass
class RequestTrace:
    """Thread-safe per-request trace state shared across async middleware and AnyIO worker threads."""

    data: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            out = dict(self.data)
            out["stage_timings_ms"] = dict(self.data.get("stage_timings_ms") or {})
            return out

    def bind(self, fields: dict[str, Any]) -> None:
        with self._lock:
            for k, v in fields.items():
                if v is not None:
                    self.data[k] = sanitize_log_value(v)

    def add_timing(self, stage: str, elapsed_ms: float) -> None:
        with self._lock:
            timings = dict(self.data.get("stage_timings_ms") or {})
            prev = float(timings.get(stage, 0.0))
            timings[stage] = round(prev + max(0.0, float(elapsed_ms)), 2)
            self.data["stage_timings_ms"] = timings


def new_request_id(incoming: str | None = None) -> str:
    """Validate incoming X-Request-ID or generate a safe correlation ID."""
    if incoming:
        candidate = incoming.strip()
        if _VALID_REQUEST_ID_RE.match(candidate):
            return candidate
    return f"req-{uuid.uuid4().hex[:12]}"


def get_trace_context() -> dict[str, Any]:
    """Return a shallow snapshot of the active request trace context."""
    trace = _TRACE_CONTEXT.get()
    return trace.snapshot() if trace is not None else {}


def set_trace_context(initial: dict[str, Any] | RequestTrace) -> Token[RequestTrace | None]:
    """Bind a trace container for the current execution context."""
    if isinstance(initial, RequestTrace):
        return _TRACE_CONTEXT.set(initial)
    sanitized = sanitize_log_value(initial)
    if not isinstance(sanitized, dict):
        sanitized = {}
    sanitized.setdefault("stage_timings_ms", {})
    return _TRACE_CONTEXT.set(RequestTrace(data=sanitized))


def reset_trace_context(token: Token[RequestTrace | None]) -> None:
    """Restore previous trace context after request/stream completion."""
    _TRACE_CONTEXT.reset(token)


def bind_trace_fields(**fields: Any) -> None:
    """Merge non-None sanitized fields into the active trace context."""
    trace = _TRACE_CONTEXT.get()
    if trace is not None:
        trace.bind(fields)


def record_stage_timing(stage: str, elapsed_ms: float) -> None:
    """Accumulate rounded stage duration (ms) in the active trace context."""
    trace = _TRACE_CONTEXT.get()
    if trace is not None:
        trace.add_timing(stage, elapsed_ms)


def sanitize_log_text(text: str) -> str:
    """Strip CR/LF control characters and scrub common credential patterns."""
    cleaned = text.replace("\r", " ").replace("\n", " ")
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _GOOGLE_KEY_RE.sub("[REDACTED_KEY]", cleaned)
    return cleaned


def sanitize_log_value(value: Any) -> Any:
    """Recursively redact sensitive keys and sanitize strings for structured logging."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str):
                out[key_str] = "[REDACTED]"
            else:
                out[key_str] = sanitize_log_value(v)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize_log_value(item) for item in value]
    if isinstance(value, str):
        return sanitize_log_text(value)
    return value


class StageTimer:
    """Lightweight monotonic millisecond timer."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    @property
    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self._start) * 1000.0, 2)


def log_event(
    logger: logging.Logger,
    level: int,
    event_name: str,
    message: str,
    *,
    exc_info: bool = False,
    **data: Any,
) -> None:
    """Emit a structured log record enriched with sanitized event metadata."""
    logger.log(
        level,
        sanitize_log_text(message),
        extra={
            "event_name": event_name,
            "event_data": sanitize_log_value(data),
        },
        exc_info=exc_info,
    )


class ContextEnrichingFilter(logging.Filter):
    """Attach active request trace identifiers onto every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = get_trace_context()
        record.request_id = ctx.get("request_id", "-")
        record.session_id = ctx.get("session_id", "-")
        record.actor_id = ctx.get("actor_id", "-")
        record.store_id = ctx.get("store_id", "-")
        if not hasattr(record, "event_name"):
            record.event_name = "log"
        if not hasattr(record, "event_data"):
            record.event_data = {}
        return True


class TerminalSummaryFormatter(logging.Formatter):
    """Concise, scannable single-line terminal formatter for request results and warnings."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        req_id = getattr(record, "request_id", "-")
        lvl = f"{record.levelname:<5}"
        event_name = getattr(record, "event_name", "log")
        data = getattr(record, "event_data", {}) or {}

        if event_name in ("http.request", "http.stream") and isinstance(data, dict):
            method = data.get("method", "HTTP")
            path = data.get("path", "")
            status = data.get("status_code", "-")
            total_ms = data.get("total_ms", "-")
            extras: list[str] = []
            if data.get("ttft_ms") is not None:
                extras.append(f"ttft={data['ttft_ms']}ms")
            if data.get("actor_id") and data.get("actor_id") != "-":
                extras.append(f"actor={data['actor_id']}")
            if data.get("session_id") and data.get("session_id") != "-":
                extras.append(f"sess={data['session_id']}")
            if data.get("agent_used"):
                extras.append(f"agent={data['agent_used']}")
            if data.get("activity_id"):
                extras.append(f"act={data['activity_id']}")
            if data.get("response_language"):
                extras.append(f"lang={data['response_language']}")
            if data.get("fallback_used") is not None:
                extras.append(f"fallback={data['fallback_used']}")
            if data.get("pending_action_id"):
                extras.append(f"action={data['pending_action_id']}")
            if data.get("error_type"):
                extras.append(f"err={data['error_type']}")
            tail = f" | {' '.join(extras)}" if extras else ""
            base = f"{ts} | {lvl} | req={req_id} | {method} {path} -> {status} ({total_ms}ms){tail}"
        else:
            msg = sanitize_log_text(record.getMessage())
            base = f"{ts} | {lvl} | req={req_id} | {record.name} | {msg}"

        if record.exc_info:
            exc_type = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            base = f"{base} | exc={exc_type}"
        return base


class JsonLineFormatter(logging.Formatter):
    """Detailed structured JSON-lines formatter capturing stage timings, usage, and tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        payload: dict[str, Any] = {
            "timestamp_utc": ts,
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event_name", "log"),
            "request_id": getattr(record, "request_id", "-"),
            "session_id": getattr(record, "session_id", "-"),
            "actor_id": getattr(record, "actor_id", "-"),
            "store_id": getattr(record, "store_id", "-"),
            "message": sanitize_log_text(record.getMessage()),
        }
        event_data = getattr(record, "event_data", None)
        if isinstance(event_data, dict) and event_data:
            payload["data"] = sanitize_log_value(event_data)
        if record.exc_info:
            payload["traceback"] = sanitize_log_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def _parse_level(raw: str, default: int) -> int:
    name = (raw or "").strip().upper()
    return getattr(logging, name, default) if isinstance(getattr(logging, name, None), int) else default


def configure_logging(
    *,
    terminal_level: str = "INFO",
    log_file: Path | str | None = Path("logs/store_copilot.jsonl"),
    file_level: str = "DEBUG",
    suppress_uvicorn_access: bool = True,
) -> logging.Logger:
    """Configure dual-channel logging (terminal summaries + optional rotating JSONL file)."""
    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, _MANAGED_HANDLER_ATTR, False):
            root.removeHandler(existing)
            with suppress(OSError, ValueError):
                existing.close()

    t_lvl = _parse_level(terminal_level, logging.INFO)
    f_lvl = _parse_level(file_level, logging.DEBUG)
    ctx_filter = ContextEnrichingFilter()

    term_handler = logging.StreamHandler(sys.stdout)
    term_handler.setLevel(t_lvl)
    term_handler.setFormatter(TerminalSummaryFormatter())
    term_handler.addFilter(ctx_filter)
    setattr(term_handler, _MANAGED_HANDLER_ATTR, True)
    root.addHandler(term_handler)

    min_level = t_lvl
    if log_file is not None and str(log_file).strip().lower() not in ("", "none", "off"):
        file_path = Path(log_file)
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                file_path,
                maxBytes=_MAX_LOG_BYTES,
                backupCount=_BACKUP_COUNT,
                encoding="utf-8",
            )
            file_handler.setLevel(f_lvl)
            file_handler.setFormatter(JsonLineFormatter())
            file_handler.addFilter(ctx_filter)
            setattr(file_handler, _MANAGED_HANDLER_ATTR, True)
            root.addHandler(file_handler)
            min_level = min(min_level, f_lvl)
        except OSError as exc:
            logging.getLogger("store_copilot.observability").warning(
                "Could not initialize detailed log file %s (%s); continuing with terminal logging only",
                file_path,
                type(exc).__name__,
            )

    root.setLevel(min_level)
    for noisy in ("httpx", "httpx2", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if suppress_uvicorn_access:
        logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    return logging.getLogger("store_copilot")

