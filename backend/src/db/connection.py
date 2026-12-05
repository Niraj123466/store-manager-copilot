"""SQLite connection management, schema initialization, and atomic transactions."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_BUSY_TIMEOUT_MS = 5000


class LockedCursor:
    """Thread-safe cursor proxy ensuring fetch operations run under the connection RLock."""

    def __init__(self, raw_cursor: sqlite3.Cursor, lock: threading.RLock) -> None:
        self._raw = raw_cursor
        self._lock = lock

    def fetchone(self) -> Any:
        with self._lock:
            return self._raw.fetchone()

    def fetchall(self) -> list[Any]:
        with self._lock:
            return self._raw.fetchall()

    def fetchmany(self, size: int | None = None) -> list[Any]:
        with self._lock:
            return self._raw.fetchmany(size) if size is not None else self._raw.fetchmany()

    def __iter__(self) -> Iterator[Any]:
        return iter(self.fetchall())

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class LockedConnection:
    """Thread-safe proxy around sqlite3.Connection serializing access with an RLock."""

    def __init__(self, raw_conn: sqlite3.Connection) -> None:
        self._raw = raw_conn
        self._lock = threading.RLock()

    def execute(self, sql: str, parameters: Any = ()) -> LockedCursor:
        with self._lock:
            return LockedCursor(self._raw.execute(sql, parameters), self._lock)

    def executemany(self, sql: str, seq_of_parameters: Any) -> LockedCursor:
        with self._lock:
            return LockedCursor(self._raw.executemany(sql, seq_of_parameters), self._lock)

    def executescript(self, sql_script: str) -> LockedCursor:
        with self._lock:
            return LockedCursor(self._raw.executescript(sql_script), self._lock)

    def commit(self) -> None:
        with self._lock:
            self._raw.commit()

    def rollback(self) -> None:
        with self._lock:
            self._raw.rollback()

    def close(self) -> None:
        with self._lock:
            self._raw.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


def ensure_thread_safe_connection(conn: sqlite3.Connection | LockedConnection) -> LockedConnection:
    """Wrap a raw sqlite3.Connection in LockedConnection if not already wrapped."""
    if isinstance(conn, LockedConnection):
        return conn
    return LockedConnection(conn)


def get_connection(db_path: Path | str) -> LockedConnection:
    """Open a thread-safe SQLite connection with WAL mode, busy timeout, and foreign keys enabled."""
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(path_str, timeout=DEFAULT_BUSY_TIMEOUT_MS / 1000.0, check_same_thread=False)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    raw.execute(f"PRAGMA busy_timeout = {DEFAULT_BUSY_TIMEOUT_MS};")
    if path_str != ":memory:":
        raw.execute("PRAGMA journal_mode = WAL;")
    return LockedConnection(raw)


def init_schema(conn: sqlite3.Connection | LockedConnection) -> None:
    """Apply DDL schema idempotently."""
    ddl = SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(ddl)
    conn.execute("PRAGMA foreign_keys = ON;")


@contextmanager
def immediate_transaction(
    conn: sqlite3.Connection | LockedConnection,
) -> Iterator[sqlite3.Connection | LockedConnection]:
    """Execute a block inside an ACID BEGIN IMMEDIATE transaction under the connection lock."""
    lock = getattr(conn, "_lock", None)
    if lock is not None:
        lock.acquire()
    try:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        if lock is not None:
            lock.release()
