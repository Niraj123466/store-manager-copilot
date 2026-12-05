"""Integration tests for US2 inventory, stock & pricing execution Activities 11-18 and 21 (T024)."""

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


def test_act_13_nl_chat_full_workflow_and_validation() -> None:
    client, exec_agent, conn = _client()
    wh_before = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='WH-002' AND product_id='SKU-001'"
    ).fetchone()[0]
    st_before = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='STORE-001' AND product_id='SKU-001'"
    ).fetchone()[0]

    # 1. Full NL workflow: chat -> preview -> approve -> persisted record -> ref_id lookup
    chat_resp = client.post(
        "/api/chat",
        json={"session_id": "s13-nl", "message": "Request transfer of 25 SKU-001 from WH-002 to STORE-001"},
    )
    assert chat_resp.status_code == 200
    pa = chat_resp.json()["pending_action"]
    assert pa is not None
    assert pa["action_type"] == "create_stock_transfer_request"
    assert pa["payload"]["source_location_id"] == "WH-002"
    assert pa["payload"]["destination_location_id"] == "STORE-001"
    assert pa["payload"]["quantity"] == 25

    app_resp = client.post(f"/api/actions/{pa['action_id']}/approve")
    assert app_resp.status_code == 200
    app_json = app_resp.json()
    assert app_json["status"] == "executed"
    ref_id = app_json["reference_id"]
    assert ref_id and ref_id.startswith("REQ-")

    rec_resp = client.get(f"/api/records/{ref_id}")
    assert rec_resp.status_code == 200
    rec = rec_resp.json()
    assert rec["request_type"] == "stock_transfer"
    assert rec["source_location_id"] == "WH-002"
    assert rec["destination_location_id"] == "STORE-001"
    assert rec["product_id"] == "SKU-001"
    assert rec["quantity"] == 25
    assert rec["status"] == "Pending Approval"

    # 2. Duplicate approval is idempotent and does not create a second operational_requests row
    dup_resp = client.post(f"/api/actions/{pa['action_id']}/approve")
    assert dup_resp.status_code == 200
    assert dup_resp.json()["reference_id"] == ref_id
    req_count = conn.execute("SELECT COUNT(*) FROM operational_requests WHERE request_type='stock_transfer'").fetchone()[0]
    assert req_count == 1

    # 3. Reversed phrase order ("to STORE-001 from WH-002")
    rev_resp = client.post(
        "/api/chat",
        json={"session_id": "s13-nl", "message": "Request transfer of 15 SKU-001 to STORE-001 from WH-002"},
    )
    assert rev_resp.status_code == 200
    rev_pa = rev_resp.json()["pending_action"]
    assert rev_pa is not None
    assert rev_pa["action_type"] == "create_stock_transfer_request"
    assert rev_pa["payload"]["source_location_id"] == "WH-002"
    assert rev_pa["payload"]["destination_location_id"] == "STORE-001"

    # 4. Rejection does not create a transfer request
    rej_resp = client.post(f"/api/actions/{rev_pa['action_id']}/reject")
    assert rej_resp.status_code == 200
    assert rej_resp.json()["status"] == "rejected"
    assert conn.execute("SELECT COUNT(*) FROM operational_requests WHERE request_type='stock_transfer'").fetchone()[0] == 1

    # 5. Clarification / rejection cases (no preview created)
    for bad_msg in (
        "Request transfer of SKU-001 from WH-002",          # quantity omitted; SKU-001/WH-002 digits ignored
        "Request transfer of -5 SKU-001 from WH-002",       # negative quantity
        "Request transfer of 0 SKU-001 from WH-002",        # zero quantity
        "Request transfer of 15 SKU-001 from STORE-002 to STORE-001",  # unauthorized source
        "Request transfer of 15 SKU-001 from WH-002 to STORE-002",     # unauthorized destination
        "Request transfer of 15 SKU-001 WH-002 STORE-001",             # ambiguous locations (no from/to)
        "Request transfer of 15 SKU-999 from WH-002",                  # invalid SKU
    ):
        resp = client.post("/api/chat", json={"session_id": "s13-nl", "message": bad_msg})
        assert resp.status_code == 200
        assert resp.json()["pending_action"] is None, f"Unexpected preview for: {bad_msg}"

    # 6. Direct invalid SKU / invalid destination fail closed at execution boundary
    bad_sku = exec_agent.create_preview(
        session_id="s13-nl",
        action_type="create_stock_transfer_request",
        payload={"source_location_id": "WH-002", "destination_location_id": "STORE-001", "product_id": "SKU-999", "quantity": 5},
        preview_summary="Invalid SKU transfer",
    )
    assert client.post(f"/api/actions/{bad_sku['pending_action']['action_id']}/approve").json()["status"] == "failed"

    bad_dst = exec_agent.create_preview(
        session_id="s13-nl",
        action_type="create_stock_transfer_request",
        payload={"source_location_id": "WH-002", "destination_location_id": "STORE-002", "product_id": "SKU-001", "quantity": 5},
        preview_summary="Invalid dst transfer",
    )
    assert client.post(f"/api/actions/{bad_dst['pending_action']['action_id']}/approve").json()["status"] == "failed"

    # Inventory remains untouched
    wh_after = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='WH-002' AND product_id='SKU-001'"
    ).fetchone()[0]
    st_after = conn.execute(
        "SELECT available_qty FROM inventory_balances WHERE store_id='STORE-001' AND product_id='SKU-001'"
    ).fetchone()[0]
    assert wh_after == wh_before == 200
    assert st_after == st_before == 0
    assert conn.execute("SELECT COUNT(*) FROM operational_requests WHERE request_type='stock_transfer'").fetchone()[0] == 1


def test_nl_parser_rejects_negative_zero_huge_quantities_and_invalid_ids() -> None:
    client, _, _ = _client()
    for bad_msg in (
        "Replenish SKU-001 -5",
        "Replenish SKU-001 0",
        "Replenish SKU-001 999999999999999",
        "Raise purchase requisition for SKU-999 quantity 10 low stock",
        "Request disposal of -3 SKU-005 expired produce",
        "Send supplier follow-up for DEL-999 please confirm ETA",
        "Raise refund approval for TX-9999 SKU-001 amount 2.50",
        "Close task TSK-999 spill cleaned",
    ):
        resp = client.post("/api/chat", json={"session_id": "s-bl02", "message": bad_msg})
        assert resp.status_code == 200
        assert resp.json()["pending_action"] is None, f"Unexpected preview for: {bad_msg}"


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
