"""Integration tests for US2 inventory, stock & pricing execution Activities 11-18 and 21 (T024)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import create_app
from config import Settings
from db.connection import get_connection


def _client():
    conn = get_connection(":memory:")
    app = create_app(settings=Settings(), db_conn=conn)
    return TestClient(app), app.state.execution_agent, conn


def _preview_and_approve(client: TestClient, exec_agent, action_type: str, payload: dict, summary: str):
    preview = exec_agent.create_preview(
        session_id="s-inv",
        action_type=action_type,
        payload=payload,
        preview_summary=summary,
    )
    aid = preview["pending_action"]["action_id"]
    resp = client.post(f"/api/actions/{aid}/approve")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "executed"
    assert body["reference_id"] is not None
    rec = client.get(f"/api/records/{body['reference_id']}")
    assert rec.status_code == 200
    return body, rec.json()


def test_act_11_replenishment_target_vs_missing_quantity() -> None:
    client, _, _ = _client()
    # SKU-001 has target_stock_level=60, avail=0 -> calculated 60
    r1 = client.post("/api/chat", json={"session_id": "s11", "message": "Replenish SKU-001"}).json()
    assert r1["pending_action"]["payload"]["quantity"] == 60
    assert r1["pending_action"]["payload"]["quantity_source"] == "target_stock_calculated"
    app_r = client.post(f"/api/actions/{r1['pending_action']['action_id']}/approve").json()
    assert app_r["status"] == "executed"

    # SKU-003 has NO target_stock_level -> must ask manager, never invent or substitute reorder_level
    r2 = client.post("/api/chat", json={"session_id": "s11", "message": "Replenish SKU-003"}).json()
    assert r2["pending_action"] is None
    assert "positive integer" in r2["reply"].lower()


def test_act_12_purchase_requisition_pending_approval() -> None:
    client, exec_agent, conn = _client()
    before_qty = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='STORE-001' AND product_id='SKU-001'"
    ).fetchone()[0]
    _, rec = _preview_and_approve(
        client,
        exec_agent,
        "create_purchase_requisition",
        {"product_id": "SKU-001", "quantity": 50, "reason": "Out of stock"},
        "Raise PR for 50x SKU-001",
    )
    assert rec["status"] == "Pending Approval"
    after_qty = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='STORE-001' AND product_id='SKU-001'"
    ).fetchone()[0]
    assert before_qty == after_qty  # CL-12: zero inventory mutation


def test_act_13_stock_transfer_wh002_to_store001_and_reject_arbitrary() -> None:
    client, exec_agent, conn = _client()
    _, rec = _preview_and_approve(
        client,
        exec_agent,
        "create_stock_transfer_request",
        {"source_location_id": "WH-002", "destination_location_id": "STORE-001", "product_id": "SKU-001", "quantity": 25},
        "Transfer 25x SKU-001 from WH-002 to STORE-001",
    )
    assert rec["status"] == "Pending Approval"
    wh_qty = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='WH-002' AND product_id='SKU-001'"
    ).fetchone()[0]
    assert wh_qty == 200  # CL-05: WH-002 inventory untouched

    # Arbitrary source location fails closed
    bad = exec_agent.create_preview(
        session_id="s13",
        action_type="create_stock_transfer_request",
        payload={"source_location_id": "STORE-999", "destination_location_id": "STORE-001", "product_id": "SKU-001", "quantity": 5},
        preview_summary="Invalid transfer",
    )
    fail_resp = client.post(f"/api/actions/{bad['pending_action']['action_id']}/approve").json()
    assert fail_resp["status"] == "failed"


def test_act_14_15_16_17_18_inventory_and_pricing_activities() -> None:
    client, exec_agent, _ = _client()
    _, r14 = _preview_and_approve(client, exec_agent, "create_stock_count_task", {"product_id": "SKU-003", "owner_staff_id": "STF-001"}, "Stock count SKU-003")
    assert r14["record_type"] == "stock_count"

    _, r15 = _preview_and_approve(client, exec_agent, "create_stock_investigation", {"product_id": "SKU-003", "physical_count": 7, "system_count": 10, "notes": "3 missing"}, "Investigate SKU-003")
    assert r15["record_type"] == "stock_investigation"

    _, r16 = _preview_and_approve(client, exec_agent, "create_disposal_request", {"product_id": "SKU-002", "quantity": 3, "reason": "Expired"}, "Dispose 3x SKU-002")
    assert r16["status"] == "Pending Approval"

    _, r17 = _preview_and_approve(client, exec_agent, "create_merchandising_task", {"product_id": "SKU-004", "owner_staff_id": "STF-006", "due_date": "2026-12-05"}, "Refill SKU-004")
    assert r17["record_type"] == "merchandising"

    _, r18 = _preview_and_approve(client, exec_agent, "create_price_correction_request", {"product_id": "SKU-005", "current_label_price": 4.0, "expected_price": 3.4}, "Fix price SKU-005")
    assert r18["status"] == "Pending Approval"


def test_act_21_goods_receipt_discrepancy_atomic_and_integrity() -> None:
    client, exec_agent, conn = _client()
    # DEL-002 is SKU-002 with expected_qty=30
    _, rec = _preview_and_approve(
        client,
        exec_agent,
        "record_goods_receipt_discrepancy",
        {
            "delivery_id": "DEL-002",
            "product_id": "SKU-002",
            "expected_qty": 30,
            "received_qty": 24,
            "issue_type": "shortage",
            "manager_notes": "6 loaves missing on pallet",
        },
        "Record discrepancy for DEL-002",
    )
    assert rec["difference"] == -6
    del_status = conn.execute("SELECT status FROM expected_deliveries WHERE delivery_id='DEL-002'").fetchone()[0]
    assert del_status == "Discrepancy Reported"

    # Inventory remains unchanged (CL-13)
    avail = conn.execute("SELECT available_qty FROM inventory_balances WHERE store_id='STORE-001' AND product_id='SKU-002'").fetchone()[0]
    assert avail == 8

    # Mismatched expected_qty fails closed
    bad = exec_agent.create_preview(
        session_id="s21",
        action_type="record_goods_receipt_discrepancy",
        payload={"delivery_id": "DEL-002", "product_id": "SKU-002", "expected_qty": 99, "received_qty": 24, "issue_type": "shortage", "manager_notes": "wrong"},
        preview_summary="Bad expected_qty",
    )
    assert client.post(f"/api/actions/{bad['pending_action']['action_id']}/approve").json()["status"] == "failed"
