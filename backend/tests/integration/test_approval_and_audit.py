"""Integration tests for fail-closed tool errors, post-write retrieval, and audit log (T019)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import create_app
from config import Settings
from db.connection import get_connection
from models.contracts import ToolResult


def test_fail_closed_tool_error_and_audit_log() -> None:
    conn = get_connection(":memory:")

    def failing_dispatch(action_type: str, payload: dict, action_id: str) -> ToolResult:
        raise RuntimeError("Simulated ERP outage")

    app = create_app(settings=Settings(), db_conn=conn, tool_dispatcher=failing_dispatch)
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"

    chat = client.post("/api/chat", json={"session_id": "s1", "message": "Replenish SKU-001"}).json()
    aid = chat["pending_action"]["action_id"]

    resp = client.post(f"/api/actions/{aid}/approve")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "failed"
    assert body["reference_id"] is None
    assert "Simulated ERP outage" in body["message"]

    # Audit log recorded preview + failure
    audit = client.get("/api/audit").json()
    types = [e["event_type"] for e in audit]
    assert "action_preview" in types
    assert "action_failed" in types


def test_post_write_retrieval_and_404() -> None:
    conn = get_connection(":memory:")
    store: dict[str, dict] = {}

    def ok_dispatch(action_type: str, payload: dict, action_id: str) -> ToolResult:
        store["TSK-200"] = {"task_id": "TSK-200", "store_id": "STORE-001", **payload}
        return ToolResult(ok=True, reference_id="TSK-200", status="Open", record=store["TSK-200"])

    app = create_app(
        settings=Settings(),
        db_conn=conn,
        tool_dispatcher=ok_dispatch,
        record_lookup=lambda ref: store.get(ref),
    )
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {tok}"

    chat = client.post("/api/chat", json={"session_id": "s2", "message": "Replenish SKU-001"}).json()
    aid = chat["pending_action"]["action_id"]
    client.post(f"/api/actions/{aid}/approve")

    rec = client.get("/api/records/TSK-200")
    assert rec.status_code == 200
    assert rec.json()["product_id"] == "SKU-001"
    assert client.get("/api/records/TSK-NOPE").status_code == 404

