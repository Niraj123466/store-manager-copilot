"""Integration tests for natural-language chat routing of Activities 11-30 & ACT-05 -> ACT-11 follow-up."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from config import Settings


def _client() -> TestClient:
    client = TestClient(create_app(Settings(db_path=":memory:")))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"
    return client


def test_pdf_example_insights_to_action_followup_to_ravi() -> None:
    client = _client()
    r1 = client.post(
        "/api/chat",
        json={"session_id": "s-pdf", "message": "Which products are out of stock or below reorder level?"},
    )
    assert r1.status_code == 200
    assert r1.json()["pending_action"] is None

    # CL-16: multiple low-stock items without specifying SKU or lowest-stock must clarify
    r_ambig = client.post(
        "/api/chat",
        json={"session_id": "s-pdf", "message": "Assign replenishment to Ravi"},
    )
    assert r_ambig.status_code == 200
    assert r_ambig.json()["pending_action"] is None
    assert "Multiple low-stock products" in r_ambig.json()["reply"]

    # Explicit lowest-stock resolution (C1 Option 1)
    r_lowest = client.post(
        "/api/chat",
        json={"session_id": "s-pdf", "message": "Which of those has the lowest stock?"},
    )
    assert r_lowest.status_code == 200
    assert "SKU-001" in r_lowest.json()["reply"]

    r2 = client.post(
        "/api/chat",
        json={"session_id": "s-pdf", "message": "Assign replenishment to Ravi"},
    )
    assert r2.status_code == 200
    pa = r2.json()["pending_action"]
    assert pa is not None
    assert pa["action_type"] == "create_replenishment_task"
    assert pa["payload"]["product_id"] == "SKU-001"
    assert pa["payload"]["owner_staff_id"] == "STF-001"
    assert pa["payload"]["quantity"] == 60

    approved = client.post(f"/api/actions/{pa['action_id']}/approve")
    assert approved.status_code == 200
    ref_id = approved.json()["reference_id"]
    assert ref_id
    assert client.get(f"/api/records/{ref_id}").status_code == 200


@pytest.mark.parametrize(
    ("prompt", "expected_action"),
    [
        ("Raise purchase requisition for SKU-002 quantity 25 low stock", "create_purchase_requisition"),
        ("Request transfer of 15 SKU-001 from WH-002", "create_stock_transfer_request"),
        ("Assign stock count for SKU-004 to Anita", "create_stock_count_task"),
        ("Raise mismatch investigation for SKU-003 physical 8 system 10", "create_stock_investigation"),
        ("Request disposal of 4 SKU-005 expired produce", "create_disposal_request"),
        ("Assign shelf-refill for SKU-008 to Neha tomorrow", "create_merchandising_task"),
        ("Request price label correction for SKU-002 current 4.20 expected 3.80", "create_price_correction_request"),
        ("Raise promotion request for SKU-006 15% off", "create_promotion_request"),
        ("Send supplier follow-up for DEL-001 please confirm ETA", "send_supplier_followup"),
        ("Record goods-receipt discrepancy on DEL-001 for SKU-001 expected 40 received 32", "record_goods_receipt_discrepancy"),
        ("Create high priority customer complaint damaged packaging", "create_customer_complaint"),
        ("Raise refund approval for TX-0001 SKU-001 amount 2.50", "create_refund_approval_request"),
        ("Create roster change request for Vikram tomorrow swap shift", "create_roster_change_request"),
        ("Assign opening checklist to Anita today", "assign_shift_checklist"),
        ("Create maintenance ticket freezer #2 temperature drift", "create_maintenance_ticket"),
        ("Log safety incident wet spill near dairy aisle", "log_safety_incident"),
        ("Send daily performance summary to area manager", "send_area_manager_summary"),
        ("Close task TSK-001 spill cleaned", "update_or_close_task"),
        ("Escalate overdue task TSK-002 compressor seal pending", "reschedule_or_escalate_task"),
    ],
)
def test_nl_chat_routes_activities_12_through_30_to_preview(prompt: str, expected_action: str) -> None:
    client = _client()
    resp = client.post("/api/chat", json={"session_id": "s-nl", "message": prompt})
    assert resp.status_code == 200
    pa = resp.json()["pending_action"]
    assert pa is not None
    assert pa["action_type"] == expected_action
    assert pa["status"] == "pending"

