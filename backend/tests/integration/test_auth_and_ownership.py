"""Authentication, bearer token verification, and session/action ownership tests (AUD-02)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import create_app
from auth import create_access_token
from config import Settings
from db.connection import get_connection


def _app_and_client():
    conn = get_connection(":memory:")
    cfg = Settings(auth_secret="test-secret-for-auth-suite")
    app = create_app(settings=cfg, db_conn=conn)
    return app, cfg, TestClient(app)


def test_unauthenticated_requests_rejected_401() -> None:
    _, _, client = _app_and_client()
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/chat", json={"session_id": "s1", "message": "hi"}).status_code == 401
    assert client.post("/api/chat/stream", json={"session_id": "s1", "message": "hi"}).status_code == 401
    assert client.post("/api/actions/ACT-1/approve").status_code == 401
    assert client.post("/api/actions/ACT-1/reject").status_code == 401
    assert client.get("/api/records/TSK-1").status_code == 401
    assert client.get("/api/audit").status_code == 401


def test_tampered_or_expired_token_rejected_401() -> None:
    _, cfg, client = _app_and_client()
    expired = create_access_token(
        actor_id="MGR-001", store_id="STORE-001", secret=cfg.auth_secret, ttl_seconds=-10
    )
    bad_sig = create_access_token(
        actor_id="MGR-001", store_id="STORE-001", secret="wrong-secret"
    )
    for tok in ("not-a-jwt", expired, bad_sig):
        r = client.get("/api/audit", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401


def test_unauthorized_store_or_actor_rejected_403() -> None:
    app, cfg, client = _app_and_client()
    assert client.post("/api/auth/login", json={"actor_id": "MGR-999", "store_id": "STORE-001"}).status_code == 403
    assert client.post("/api/auth/login", json={"actor_id": "MGR-001", "store_id": "STORE-999"}).status_code == 403

    wrong_store_tok = create_access_token(actor_id="MGR-001", store_id="STORE-999", secret=cfg.auth_secret)
    r = client.get("/api/audit", headers={"Authorization": f"Bearer {wrong_store_tok}"})
    assert r.status_code == 403

    # FR-034: 403 rejections are recorded in audit_logs
    events = app.state.audit_repo.list_events("STORE-001")
    rejected = [e for e in events if e.event_type == "auth_rejected" and e.outcome == "rejected_403"]
    assert len(rejected) == 3


def test_cross_session_and_cross_actor_hijack_blocked_403() -> None:
    _, cfg, client = _app_and_client()
    mgr1_tok = client.post("/api/auth/login", json={}).json()["access_token"]
    mgr2_tok = create_access_token(actor_id="MGR-002", store_id="STORE-001", secret=cfg.auth_secret)

    # MGR-001 owns session "mgr1-sess" and creates a pending action
    r1 = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {mgr1_tok}"},
        json={"session_id": "mgr1-sess", "message": "Replenish SKU-001 10 for Ravi"},
    )
    assert r1.status_code == 200
    action_id = r1.json()["pending_action"]["action_id"]

    # MGR-002 cannot hijack MGR-001's session via /api/chat or /api/chat/stream
    hijack_chat = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {mgr2_tok}"},
        json={"session_id": "mgr1-sess", "message": "How did yesterday's sales compare with target?"},
    )
    assert hijack_chat.status_code == 403

    hijack_stream = client.post(
        "/api/chat/stream",
        headers={"Authorization": f"Bearer {mgr2_tok}"},
        json={"session_id": "mgr1-sess", "message": "How did yesterday's sales compare with target?"},
    )
    assert hijack_stream.status_code == 403

    # MGR-002 cannot approve or reject MGR-001's pending action
    assert (
        client.post(f"/api/actions/{action_id}/approve", headers={"Authorization": f"Bearer {mgr2_tok}"}).status_code
        == 403
    )
    assert (
        client.post(f"/api/actions/{action_id}/reject", headers={"Authorization": f"Bearer {mgr2_tok}"}).status_code
        == 403
    )

    # MGR-001 can still approve their own action
    ok = client.post(f"/api/actions/{action_id}/approve", headers={"Authorization": f"Bearer {mgr1_tok}"})
    assert ok.status_code == 200
    assert ok.json()["status"] == "executed"


def test_approve_and_reject_audit_logs_passed_actor_id() -> None:
    app, _, _ = _app_and_client()
    exec_agent = app.state.execution_agent
    p1 = exec_agent.create_preview(
        session_id="s-aud-1",
        action_type="create_replenishment_task",
        payload={"product_id": "SKU-001", "quantity": 5, "quantity_source": "manager_provided", "owner_staff_id": "STF-001"},
        preview_summary="Replenish 5x SKU-001",
    )
    aid1 = p1["pending_action"]["action_id"]
    exec_agent._pending._conn.execute("UPDATE pending_actions SET actor_id = 'MGR-ALT' WHERE action_id = ?", (aid1,))
    exec_agent._pending._conn.commit()
    exec_agent.approve_action(aid1, actor_id="MGR-ALT")

    p2 = exec_agent.create_preview(
        session_id="s-aud-2",
        action_type="create_replenishment_task",
        payload={"product_id": "SKU-001", "quantity": 5, "quantity_source": "manager_provided", "owner_staff_id": "STF-001"},
        preview_summary="Replenish 5x SKU-001",
    )
    aid2 = p2["pending_action"]["action_id"]
    exec_agent._pending._conn.execute("UPDATE pending_actions SET actor_id = 'MGR-ALT' WHERE action_id = ?", (aid2,))
    exec_agent._pending._conn.commit()
    exec_agent.reject_action(aid2, actor_id="MGR-ALT")

    events = app.state.audit_repo.list_events("STORE-001")
    exec_ev = [e for e in events if e.action_id == aid1 and e.event_type == "action_executed"]
    rej_ev = [e for e in events if e.action_id == aid2 and e.event_type == "action_rejected"]
    assert len(exec_ev) == 1 and exec_ev[0].actor_id == "MGR-ALT"
    assert len(rej_ev) == 1 and rej_ev[0].actor_id == "MGR-ALT"

