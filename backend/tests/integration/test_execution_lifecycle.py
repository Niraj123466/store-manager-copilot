"""Integration tests for US4 Activities 28-30 (T031)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import create_app
from config import Settings
from db.connection import get_connection


def _client():
    conn = get_connection(":memory:")
    app = create_app(settings=Settings(), db_conn=conn)
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"
    return client, app.state.execution_agent, conn


def test_act_28_area_manager_summary_mock() -> None:
    client, exec_agent, _ = _client()
    p = exec_agent.create_preview(
        session_id="s28",
        action_type="send_area_manager_summary",
        payload={"recipient": "Area Manager", "notes": "Sales and stock summary"},
        preview_summary="Send daily summary to Area Manager",
    )
    resp = client.post(f"/api/actions/{p['pending_action']['action_id']}/approve").json()
    assert resp["status"] == "executed"
    rec = client.get(f"/api/records/{resp['reference_id']}").json()
    assert rec["notification_type"] == "area_manager_summary"


def test_act_29_update_or_close_task_and_nonexistent_failure() -> None:
    client, exec_agent, _ = _client()
    p = exec_agent.create_preview(
        session_id="s29",
        action_type="update_or_close_task",
        payload={"task_id": "TSK-003", "new_status": "Closed", "completion_notes": "Replaced bread and refunded customer"},
        preview_summary="Close TSK-003",
    )
    resp = client.post(f"/api/actions/{p['pending_action']['action_id']}/approve").json()
    assert resp["status"] == "executed"
    rec = client.get("/api/records/TSK-003").json()
    assert rec["status"] == "Closed"

    # Non-existent task fails closed
    bad = exec_agent.create_preview(
        session_id="s29",
        action_type="update_or_close_task",
        payload={"task_id": "TSK-NOPE", "new_status": "Closed", "completion_notes": "None"},
        preview_summary="Close missing task",
    )
    assert client.post(f"/api/actions/{bad['pending_action']['action_id']}/approve").json()["status"] == "failed"


def test_act_30_reschedule_or_escalate_overdue_task_and_notify_owner() -> None:
    client, exec_agent, conn = _client()
    p = exec_agent.create_preview(
        session_id="s30",
        action_type="reschedule_or_escalate_task",
        payload={"task_id": "TSK-002", "action": "escalate", "reason": "Freezer still above threshold"},
        preview_summary="Escalate TSK-002",
    )
    resp = client.post(f"/api/actions/{p['pending_action']['action_id']}/approve").json()
    assert resp["status"] == "executed"
    rec = client.get("/api/records/TSK-002").json()
    assert rec["status"] == "Escalated"
    ntf_count = conn.execute(
        "SELECT COUNT(*) FROM mock_notifications WHERE related_ref_id = 'TSK-002' AND notification_type = 'task_escalation'"
    ).fetchone()[0]
    assert ntf_count == 1

