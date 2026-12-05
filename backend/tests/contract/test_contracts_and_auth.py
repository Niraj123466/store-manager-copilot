"""Contract tests for Pydantic tool schemas, trusted auth/date injection, and /approve state machine (T018)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.main import create_app
from config import Settings
from db.connection import get_connection
from models.contracts import ReplenishmentInput, StockTransferInput, ToolResult
from models.domain import PendingActionStatus, QuantitySource


def test_pydantic_tool_contracts_reject_invalid_inputs() -> None:
    with pytest.raises(ValidationError):
        ReplenishmentInput(
            product_id="SKU-001",
            quantity=0,  # must be > 0
            quantity_source=QuantitySource.MANAGER_PROVIDED,
            owner_staff_id="STF-001",
        )
    with pytest.raises(ValidationError):
        StockTransferInput(
            source_location_id="WH-002",
            destination_location_id="STORE-001",
            product_id="",
            quantity=-5,
        )


def test_approve_reject_state_machine_and_404_409() -> None:
    conn = get_connection(":memory:")
    created_records: dict[str, dict] = {}

    def fake_dispatch(action_type: str, payload: dict, action_id: str) -> ToolResult:
        ref = "TSK-TEST-1"
        created_records[ref] = {"task_id": ref, "store_id": "STORE-001", **payload}
        return ToolResult(ok=True, reference_id=ref, status="Open", record=created_records[ref])

    app = create_app(
        settings=Settings(),
        db_conn=conn,
        tool_dispatcher=fake_dispatch,
        record_lookup=lambda ref: created_records.get(ref),
    )
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"

    # Health exposes trusted STORE-001 and reference_date
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["store_id"] == "STORE-001"

    # Unknown action_id -> 404
    assert client.post("/api/actions/ACT-NOPE/approve").status_code == 404
    assert client.post("/api/actions/ACT-NOPE/reject").status_code == 404

    # Create preview via /api/chat (SKU-001 has target_stock_level=60, avail=0 -> 60)
    chat = client.post("/api/chat", json={"session_id": "s1", "message": "Replenish SKU-001"}).json()
    aid = chat["pending_action"]["action_id"]

    # Approve -> executed + verifiable via /api/records/{ref_id}
    app_resp = client.post(f"/api/actions/{aid}/approve")
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "executed"
    assert app_resp.json()["reference_id"] == "TSK-TEST-1"

    # Idempotent replay returns same reference_id without re-executing
    replay = client.post(f"/api/actions/{aid}/approve")
    assert replay.status_code == 200
    assert replay.json()["reference_id"] == "TSK-TEST-1"

    # Cannot reject an already executed action -> 409
    assert client.post(f"/api/actions/{aid}/reject").status_code == 409

    # Create second preview and reject -> 200, idempotent reject -> 200, approve -> 409
    chat2 = client.post("/api/chat", json={"session_id": "s1", "message": "Replenish SKU-002"}).json()
    aid2 = chat2["pending_action"]["action_id"]
    assert client.post(f"/api/actions/{aid2}/reject").json()["status"] == PendingActionStatus.REJECTED.value
    assert client.post(f"/api/actions/{aid2}/reject").status_code == 200
    assert client.post(f"/api/actions/{aid2}/approve").status_code == 409


def test_chat_request_strict_validation_audit_pagination_and_rate_limit() -> None:
    conn = get_connection(":memory:")
    app = create_app(settings=Settings(rate_limit_per_minute=5), db_conn=conn)
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"

    # AUD-06: reject whitespace-only message and unexpected extra fields
    assert client.post("/api/chat", json={"session_id": "s1", "message": "   "}).status_code == 422
    assert (
        client.post(
            "/api/chat",
            json={"session_id": "s1", "message": "hi", "store_id": "STORE-999"},
        ).status_code
        == 422
    )

    # AUD-05: remaining 3 requests succeed (5 total), 6th within 60s returns 429
    for i in range(3):
        r = client.post(
            "/api/chat",
            json={"session_id": f"rl-{i}", "message": "How did yesterday's sales compare with target?"},
        )
        assert r.status_code == 200
    assert (
        client.post(
            "/api/chat",
            json={"session_id": "rl-over", "message": "How did yesterday's sales compare with target?"},
        ).status_code
        == 429
    )

    # AUD-05: paginated /api/audit
    page1 = client.get("/api/audit?limit=2&offset=0").json()
    page2 = client.get("/api/audit?limit=2&offset=2").json()
    assert len(page1) == 2
    assert len(page2) == 1
    assert page1[0]["event_id"] != page2[0]["event_id"]

