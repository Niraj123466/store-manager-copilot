"""Concurrency, lock-handling, rollback, and connection-lifecycle tests for AUD-01."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import create_app
from config import Settings
from db.connection import get_connection, immediate_transaction
from repositories.audit_and_actions import AuditRepository


def _isolated_file_app(tmp_path: Path):
    db_path = tmp_path / "concurrency_test.db"
    app = create_app(settings=Settings(db_path=db_path, gemini_api_key=None))
    return app, db_path


def _auth_client(client: TestClient) -> TestClient:
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"
    return client


def test_twenty_concurrent_approvals_single_execution(tmp_path: Path) -> None:
    app, db_path = _isolated_file_app(tmp_path)
    with TestClient(app) as raw_client:
        client = _auth_client(raw_client)
        preview = client.post(
            "/api/chat",
            json={"session_id": "conc-approve", "message": "Replenish SKU-001 10 for Ravi"},
        )
        assert preview.status_code == 200
        action_id = preview.json()["pending_action"]["action_id"]

        with ThreadPoolExecutor(max_workers=20) as pool:
            responses = list(pool.map(lambda _i: client.post(f"/api/actions/{action_id}/approve"), range(20)))

        codes = [r.status_code for r in responses]
        assert all(c in (200, 409) for c in codes), f"Unexpected status codes: {codes}"
        assert 500 not in codes

        executed = [r.json() for r in responses if r.status_code == 200]
        assert len(executed) >= 1
        ref_ids = {item["reference_id"] for item in executed}
        assert len(ref_ids) == 1
        ref_id = next(iter(ref_ids))
        assert ref_id and ref_id.startswith("TSK-")

        # Verify only 1 business record was persisted
        verify_conn = get_connection(db_path)
        try:
            task_count = verify_conn.execute(
                "SELECT COUNT(*) FROM tasks_and_tickets WHERE task_id = ?", (ref_id,)
            ).fetchone()[0]
            assert task_count == 1
        finally:
            verify_conn.close()


def test_simultaneous_chat_and_mixed_read_write_requests(tmp_path: Path) -> None:
    app, _ = _isolated_file_app(tmp_path)
    with TestClient(app) as raw_client:
        client = _auth_client(raw_client)
        def _req(i: int):
            if i % 2 == 0:
                return client.post(
                    "/api/chat",
                    json={"session_id": f"mix-{i % 5}", "message": "How did yesterday's sales compare with target?"},
                )
            return client.post(
                "/api/chat",
                json={"session_id": f"mix-{i % 5}", "message": "Replenish SKU-001 5 for Ravi"},
            )

        with ThreadPoolExecutor(max_workers=15) as pool:
            responses = list(pool.map(_req, range(60)))

        assert all(r.status_code == 200 for r in responses)


def test_concurrent_audit_log_writes(tmp_path: Path) -> None:
    db_path = tmp_path / "audit_conc.db"
    conn = get_connection(db_path)
    try:
        from db.seed import seed_database

        seed_database(conn)
        repo = AuditRepository(conn)

        def _write(i: int):
            return repo.log_event(
                store_id="STORE-001",
                actor_id="MGR-001",
                event_type="concurrency_test",
                operation=f"op_{i}",
                inputs={"idx": i},
                outcome="ok",
            )

        with ThreadPoolExecutor(max_workers=10) as pool:
            entries = list(pool.map(_write, range(40)))

        assert len(entries) == 40
        stored = repo.list_events("STORE-001")
        assert len(stored) == 40
    finally:
        conn.close()


def test_database_lock_returns_503_without_raw_500(tmp_path: Path) -> None:
    app, db_path = _isolated_file_app(tmp_path)
    with TestClient(app, raise_server_exceptions=False) as raw_client:
        client = _auth_client(raw_client)
        # Hold an exclusive write lock from an external connection longer than busy_timeout
        ext = sqlite3.connect(str(db_path))
        try:
            ext.execute("BEGIN EXCLUSIVE;")
            # Reduce busy_timeout on app connection temporarily via SQLite pragma?
            # Instead, patch immediate_transaction target or test handler directly via short timeout:
            app.state.execution_agent._conn.execute("PRAGMA busy_timeout = 10;")
            resp = client.post(
                "/api/chat",
                json={"session_id": "lock-test", "message": "Replenish SKU-001 5 for Ravi"},
            )
            assert resp.status_code == 503
            assert resp.json()["detail"] == "Database temporarily busy; please retry."
        finally:
            ext.rollback()
            ext.close()


def test_transaction_rollback_after_failed_write(tmp_path: Path) -> None:
    db_path = tmp_path / "rollback.db"
    conn = get_connection(db_path)
    try:
        from db.seed import seed_database

        seed_database(conn)
        before_count = conn.execute("SELECT COUNT(*) FROM tasks_and_tickets").fetchone()[0]
        try:
            with immediate_transaction(conn):
                conn.execute(
                    """INSERT INTO tasks_and_tickets
                       (task_id, store_id, record_type, title, description, status, created_at, updated_at)
                       VALUES ('TSK-ROLLBACK', 'STORE-001', 'replenishment', 'T', 'D', 'Open', '2026-12-04T00:00:00Z', '2026-12-04T00:00:00Z')"""
                )
                raise RuntimeError("Simulated mid-transaction failure")
        except RuntimeError:
            pass
        after_count = conn.execute("SELECT COUNT(*) FROM tasks_and_tickets").fetchone()[0]
        assert after_count == before_count
    finally:
        conn.close()


def test_idempotent_retry_and_plan01_in_flight_conflict(tmp_path: Path) -> None:
    app, db_path = _isolated_file_app(tmp_path)
    with TestClient(app) as raw_client:
        client = _auth_client(raw_client)
        preview = client.post(
            "/api/chat",
            json={"session_id": "idem", "message": "Replenish SKU-001 5 for Ravi"},
        ).json()
        aid = preview["pending_action"]["action_id"]

        r1 = client.post(f"/api/actions/{aid}/approve")
        r2 = client.post(f"/api/actions/{aid}/approve")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json()["reference_id"] == r2.json()["reference_id"]

        # PLAN-01: interrupted in-flight 'approved' action must return 409 and never re-execute
        preview2 = client.post(
            "/api/chat",
            json={"session_id": "idem2", "message": "Replenish SKU-001 5 for Ravi"},
        ).json()
        aid2 = preview2["pending_action"]["action_id"]
        app.state.execution_agent._conn.execute(
            "UPDATE pending_actions SET status = 'approved' WHERE action_id = ?", (aid2,)
        )
        app.state.execution_agent._conn.commit()
        stuck = client.post(f"/api/actions/{aid2}/approve")
        assert stuck.status_code == 409

    # Lifespan exit must have closed the owned connection; verify DB is cleanly accessible
    check_conn = get_connection(db_path)
    check_conn.close()

