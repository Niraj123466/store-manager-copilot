"""Integration tests for US3 Activities 19-20 and 22-27 (T028)."""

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


def _approve(client: TestClient, exec_agent, action_type: str, payload: dict, summary: str):
    p = exec_agent.create_preview(session_id="s-ops", action_type=action_type, payload=payload, preview_summary=summary)
    aid = p["pending_action"]["action_id"]
    resp = client.post(f"/api/actions/{aid}/approve")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "executed"
    rec = client.get(f"/api/records/{body['reference_id']}")
    assert rec.status_code == 200
    return body, rec.json()


def test_act_19_20_22_23_24_25_26_27_operations() -> None:
    client, exec_agent, _conn = _client()

    _, r19 = _approve(client, exec_agent, "create_promotion_request", {"product_id": "SKU-006", "discount_description": "15% off", "effective_dates": "2026-12-05..2026-12-10", "reason": "Overstocked"}, "Promo SKU-006")
    assert r19["status"] == "Pending Approval"

    _, r20 = _approve(client, exec_agent, "send_supplier_followup", {"delivery_id": "DEL-001", "message": "Please confirm ETA"}, "Follow up DEL-001")
    assert r20["notification_type"] == "supplier_followup"

    _, r22 = _approve(client, exec_agent, "create_customer_complaint", {"description": "Expired milk on shelf", "owner_staff_id": "STF-003", "priority": "High"}, "Complaint")
    assert r22["record_type"] == "customer_complaint"

    _, r23 = _approve(client, exec_agent, "create_refund_approval_request", {"transaction_id": "TX-0001", "product_id": "SKU-001", "amount": 2.5, "reason": "Damaged carton"}, "Refund TX-0001")
    assert r23["status"] == "Pending Approval"

    _, r24 = _approve(client, exec_agent, "create_roster_change_request", {"staff_id": "STF-003", "shift_date": "2026-12-05", "requested_change": "Cover morning shift"}, "Roster change STF-003")
    assert r24["status"] == "Pending Approval"

    _, r25 = _approve(client, exec_agent, "assign_shift_checklist", {"checklist_type": "opening", "owner_staff_id": "STF-001", "shift_date": "2026-12-05"}, "Opening checklist")
    assert r25["record_type"] == "checklist"

    _, r26 = _approve(client, exec_agent, "create_maintenance_ticket", {"issue": "Cooler light flickering", "location_detail": "Dairy Aisle", "priority": "Medium"}, "Maintenance")
    assert r26["record_type"] == "maintenance"

    _, r27 = _approve(client, exec_agent, "log_safety_incident", {"description": "Broken glass in Aisle 4", "owner_staff_id": "STF-007", "location_detail": "Aisle 4"}, "Safety incident")
    assert r27["record_type"] == "safety_incident"


def test_invalid_transaction_or_staff_fails_closed() -> None:
    client, exec_agent, _ = _client()
    bad_tx = exec_agent.create_preview(
        session_id="s-bad",
        action_type="create_refund_approval_request",
        payload={"transaction_id": "TX-NOPE", "product_id": "SKU-001", "amount": 5.0, "reason": "Bad"},
        preview_summary="Bad TX",
    )
    assert client.post(f"/api/actions/{bad_tx['pending_action']['action_id']}/approve").json()["status"] == "failed"

    bad_staff = exec_agent.create_preview(
        session_id="s-bad",
        action_type="create_roster_change_request",
        payload={"staff_id": "STF-999", "shift_date": "2026-12-05", "requested_change": "Shift"},
        preview_summary="Bad staff",
    )
    assert client.post(f"/api/actions/{bad_staff['pending_action']['action_id']}/approve").json()["status"] == "failed"
