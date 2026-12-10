"""Two-layer hybrid conversational memory using conversation_turns.metadata_json (DEC-09, CL-15, CL-18)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from agents.security_guard import escape_delimiters, serialize_untrusted_turn
from config import (
    MEMORY_INACTIVITY_TTL_HOURS,
    MEMORY_LOOKBACK_TURNS_LIMIT,
    MEMORY_MAX_TOTAL_CONTEXT_CHARS,
    MEMORY_MAX_TURN_CHARS,
    MEMORY_MAX_VALIDATED_RECORDS,
    MEMORY_RECENT_TURNS_LIMIT,
)

_TRUSTED_PROVENANCE = frozenset({"db_validated", "persisted_action"})


def _parse_utc_iso(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    return text[: limit - 3] + "..."


@dataclass(frozen=True)
class RecentTurn:
    turn_id: int
    role: str
    content: str
    created_at: str


@dataclass(frozen=True)
class ValidatedMemoryRecord:
    kind: str
    ref_id: str
    label: str
    provenance: str
    source_turn_id: int
    activity: str | None = None
    reference_date: str | None = None
    reporting_period: dict[str, str] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HybridMemoryContext:
    recent_turns: list[RecentTurn] = field(default_factory=list)
    validated_records: list[ValidatedMemoryRecord] = field(default_factory=list)
    expired_by_ttl: bool = False


class HybridMemoryStore:
    """Session-scoped, provenance-enforced memory reader/serializer over conversation_turns."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        recent_limit: int = MEMORY_RECENT_TURNS_LIMIT,
        lookback_limit: int = MEMORY_LOOKBACK_TURNS_LIMIT,
        max_records: int = MEMORY_MAX_VALIDATED_RECORDS,
        inactivity_ttl_hours: int = MEMORY_INACTIVITY_TTL_HOURS,
        max_turn_chars: int = MEMORY_MAX_TURN_CHARS,
        max_context_chars: int = MEMORY_MAX_TOTAL_CONTEXT_CHARS,
    ) -> None:
        self._conn = conn
        self._recent_limit = max(1, recent_limit)
        self._lookback_limit = max(1, lookback_limit)
        self._max_records = max(1, max_records)
        self._ttl = timedelta(hours=max(1, inactivity_ttl_hours))
        self._max_turn_chars = max(50, max_turn_chars)
        self._max_context_chars = max(200, max_context_chars)

    def ensure_session_authorized(self, session_id: str, store_id: str, actor_id: str) -> None:
        """Defense-in-depth check preventing cross-store or cross-actor memory reads."""
        row = self._conn.execute(
            "SELECT store_id, actor_id FROM session_owners WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is not None and (row["store_id"] != store_id or row["actor_id"] != actor_id):
            raise PermissionError("Session belongs to another actor or store")

    def get_recent_turns(self, session_id: str, limit: int | None = None) -> list[RecentTurn]:
        effective_limit = self._recent_limit if limit is None else max(1, limit)
        rows = self._conn.execute(
            """SELECT turn_id, role, content, created_at
               FROM conversation_turns
               WHERE session_id = ?
               ORDER BY turn_id DESC
               LIMIT ?""",
            (session_id, effective_limit),
        ).fetchall()
        chronological = list(reversed(rows))
        return [
            RecentTurn(
                turn_id=int(r["turn_id"]),
                role=str(r["role"]),
                content=_truncate(str(r["content"]), self._max_turn_chars),
                created_at=str(r["created_at"]),
            )
            for r in chronological
        ]

    def _is_session_expired(self, session_id: str, now_utc: datetime | None) -> bool:
        latest = self._conn.execute(
            "SELECT created_at FROM conversation_turns WHERE session_id = ? ORDER BY turn_id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if latest is None:
            return False
        last_dt = _parse_utc_iso(str(latest["created_at"]))
        if last_dt is None:
            return False
        ref_now = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)
        return (ref_now - last_dt) > self._ttl

    def get_validated_memory(
        self, session_id: str, *, now_utc: datetime | None = None
    ) -> tuple[list[ValidatedMemoryRecord], bool]:
        """Return up to 15 DB-validated records from <=50 assistant turns if within 24h TTL."""
        if self._is_session_expired(session_id, now_utc):
            return ([], True)

        rows = self._conn.execute(
            """SELECT turn_id, metadata_json
               FROM conversation_turns
               WHERE session_id = ? AND role = 'assistant'
               ORDER BY turn_id DESC
               LIMIT ?""",
            (session_id, self._lookback_limit),
        ).fetchall()

        records: list[ValidatedMemoryRecord] = []
        idx_by_key: dict[tuple[str, str], int] = {}

        for row in rows:
            turn_id = int(row["turn_id"])
            try:
                meta = json.loads(row["metadata_json"])
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
            if not isinstance(meta, dict):
                continue

            activity = meta.get("activity") if isinstance(meta.get("activity"), str) else None
            ref_date = meta.get("reference_date") if isinstance(meta.get("reference_date"), str) else None
            period = meta.get("reporting_period") if isinstance(meta.get("reporting_period"), dict) else None

            raw_entities = meta.get("validated_entities")
            if isinstance(raw_entities, list):
                for item in raw_entities:
                    if not isinstance(item, dict):
                        continue
                    prov = item.get("provenance")
                    kind = item.get("kind")
                    ref_id = item.get("id")
                    label = item.get("label") or ref_id
                    if prov not in _TRUSTED_PROVENANCE or not isinstance(kind, str) or not isinstance(ref_id, str):
                        continue
                    key = (kind, ref_id)
                    extra = {
                        k: v
                        for k, v in item.items()
                        if k not in {"kind", "id", "label", "provenance"}
                    }
                    rec = ValidatedMemoryRecord(
                        kind=kind,
                        ref_id=ref_id,
                        label=str(label),
                        provenance=str(prov),
                        source_turn_id=turn_id,
                        activity=activity,
                        reference_date=ref_date,
                        reporting_period=period,
                        extra=extra,
                    )
                    if key in idx_by_key:
                        existing_idx = idx_by_key[key]
                        existing = records[existing_idx]
                        if existing.activity == "ACT-03" and (
                            extra.get("focus") == "single" or activity in ("ACT-05", "ACT-05-followup")
                        ):
                            records[existing_idx] = rec
                        continue
                    idx_by_key[key] = len(records)
                    records.append(rec)
                    if len(records) >= self._max_records:
                        return (records, False)

            raw_actions = meta.get("action_refs")
            if isinstance(raw_actions, list):
                for item in raw_actions:
                    if not isinstance(item, dict):
                        continue
                    prov = item.get("provenance")
                    aid = item.get("action_id")
                    atype = item.get("action_type")
                    if prov != "persisted_action" or not isinstance(aid, str):
                        continue
                    key = ("action", aid)
                    if key in idx_by_key:
                        continue
                    idx_by_key[key] = len(records)
                    records.append(
                        ValidatedMemoryRecord(
                            kind="action",
                            ref_id=aid,
                            label=str(atype or aid),
                            provenance="persisted_action",
                            source_turn_id=turn_id,
                            activity=activity,
                            reference_date=ref_date,
                            reporting_period=period,
                        )
                    )
                    if len(records) >= self._max_records:
                        return (records, False)

        return (records, False)

    def load_context(
        self, session_id: str, *, now_utc: datetime | None = None
    ) -> HybridMemoryContext:
        recent = self.get_recent_turns(session_id)
        validated, expired = self.get_validated_memory(session_id, now_utc=now_utc)
        return HybridMemoryContext(
            recent_turns=recent,
            validated_records=validated,
            expired_by_ttl=expired,
        )

    def serialize_context(self, ctx: HybridMemoryContext) -> str:
        """Serialize recent turns + validated structured memory within 6,000-char cap."""
        sections: list[str] = []
        if ctx.validated_records:
            mem_lines = ["<VALIDATED_SESSION_MEMORY>"]
            for rec in ctx.validated_records:
                date_info = f" ref_date={rec.reference_date}" if rec.reference_date else ""
                act_info = f" activity={rec.activity}" if rec.activity else ""
                safe_label = escape_delimiters(rec.label)
                mem_lines.append(
                    f"- [{rec.provenance}] {rec.kind}:{rec.ref_id} ({safe_label}){act_info}{date_info} turn={rec.source_turn_id}"
                )
            mem_lines.append("</VALIDATED_SESSION_MEMORY>")
            sections.append("\n".join(mem_lines))

        if ctx.recent_turns:
            turn_lines = ["<UNTRUSTED_RECENT_TURNS>"]
            for turn in ctx.recent_turns:
                turn_lines.append(serialize_untrusted_turn(turn.role, turn.content))
            turn_lines.append("</UNTRUSTED_RECENT_TURNS>")
            sections.append("\n".join(turn_lines))

        combined = "\n\n".join(sections)
        if len(combined) <= self._max_context_chars:
            return combined

        # Trim oldest recent turns first while preserving validated structured memory.
        mem_block = sections[0] if ctx.validated_records else ""
        turns_kept = list(ctx.recent_turns)
        while turns_kept:
            turn_lines = ["<UNTRUSTED_RECENT_TURNS>"]
            for turn in turns_kept:
                turn_lines.append(serialize_untrusted_turn(turn.role, turn.content))
            turn_lines.append("</UNTRUSTED_RECENT_TURNS>")
            turn_block = "\n".join(turn_lines)
            candidate = f"{mem_block}\n\n{turn_block}" if mem_block else turn_block
            if len(candidate) <= self._max_context_chars:
                return candidate
            turns_kept.pop(0)

        return _truncate(mem_block, self._max_context_chars)

    @staticmethod
    def build_assistant_metadata(
        *,
        activity: str,
        reference_date: str,
        reporting_period: dict[str, str] | None = None,
        validated_entities: list[dict[str, Any]] | None = None,
        action_refs: list[dict[str, Any]] | None = None,
        insight_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Construct compact ValidatedTurnMemory payload for assistant turns only."""
        meta: dict[str, Any] = {
            "schema_version": "1.0",
            "activity": activity,
            "reference_date": reference_date,
        }
        if reporting_period is not None:
            meta["reporting_period"] = reporting_period
        if validated_entities:
            meta["validated_entities"] = validated_entities
        if action_refs:
            meta["action_refs"] = action_refs
        if insight_data is not None:
            meta["insight_data"] = insight_data
        return meta

