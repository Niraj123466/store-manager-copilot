"""Integration tests for multi-turn memory, session isolation, and CL-11 vs ACT-12 ambiguity (T049)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from agents.memory import HybridMemoryStore
from api.main import create_app
from auth import create_access_token
from config import Settings
from db.connection import get_connection
from db.seed import seed_database


def test_cross_session_and_cross_actor_memory_isolation() -> None:
    conn = get_connection(":memory:")
    cfg = Settings(db_path=":memory:", auth_secret="test-secret-key")  # type: ignore[arg-type]
    app = create_app(settings=cfg, db_conn=conn)
    client = TestClient(app)
    mgr_tok = client.post("/api/auth/login", json={}).json()["access_token"]

    # Session A records validated SKU-001 via ACT-05-followup
    r1 = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {mgr_tok}"},
        json={"session_id": "sess-a", "message": "Which products are out of stock or below reorder level?"},
    )
    assert r1.status_code == 200
    r2 = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {mgr_tok}"},
        json={"session_id": "sess-a", "message": "Which of those has the lowest stock?"},
    )
    assert r2.status_code == 200 and "SKU-001" in r2.json()["reply"]

    # Session B cannot recall Session A's entity (TS-013)
    r_other = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {mgr_tok}"},
        json={"session_id": "sess-b", "message": "Replenish that product"},
    )
    assert r_other.status_code == 200
    assert r_other.json()["pending_action"] is None

    # Different actor token cannot access Session A (TS-014)
    other_actor_tok = create_access_token(actor_id="MGR-002", store_id="STORE-001", secret="test-secret-key")
    r_hijack = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {other_actor_tok}"},
        json={"session_id": "sess-a", "message": "Assign replenishment to Ravi"},
    )
    assert r_hijack.status_code == 403


def test_act11_cl11_vs_act12_missing_quantity_prompts(monkeypatch) -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    client = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # ACT-12 purchase requisition missing quantity -> ACT-12 contract prompt (TS-018a)
    r_req = client.post(
        "/api/chat",
        headers=headers,
        json={"session_id": "s-qty", "message": "Raise purchase requisition for SKU-001"},
    )
    assert r_req.status_code == 200
    assert r_req.json()["pending_action"] is None
    assert "purchase requisition quantity" in r_req.json()["reply"].lower()

    # ACT-11 replenishment on SKU-003 (no target_stock_level) -> CL-11 quantity prompt (TS-018b)
    r_rep = client.post(
        "/api/chat",
        headers=headers,
        json={"session_id": "s-qty", "message": "Replenish SKU-003"},
    )
    assert r_rep.status_code == 200
    assert r_rep.json()["pending_action"] is None
    assert "positive integer replenishment quantity" in r_rep.json()["reply"].lower()


def test_hybrid_memory_recalls_sku_across_3_unrelated_turns() -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    mem = HybridMemoryStore(conn)
    meta = mem.build_assistant_metadata(
        activity="ACT-05",
        reference_date="2026-12-04",
        validated_entities=[{"kind": "product", "id": "SKU-001", "label": "Whole Milk 1L", "provenance": "db_validated"}],
    )
    conn.execute(
        "INSERT INTO conversation_turns (session_id, role, content, metadata_json, created_at) VALUES (?, 'assistant', ?, ?, ?)",
        ("s-3turn", "Milk low", json.dumps(meta), "2026-12-07T10:00:00Z"),
    )
    for i in range(4):
        conn.execute(
            "INSERT INTO conversation_turns (session_id, role, content, metadata_json, created_at) VALUES (?, 'user', ?, '{}', ?)",
            ("s-3turn", f"Unrelated sales check {i}", "2026-12-07T10:01:00Z"),
        )
        conn.execute(
            "INSERT INTO conversation_turns (session_id, role, content, metadata_json, created_at) VALUES (?, 'assistant', ?, '{}', ?)",
            ("s-3turn", f"Unrelated sales reply {i}", "2026-12-07T10:01:00Z"),
        )
    ctx = mem.load_context("s-3turn")
    assert len(ctx.validated_records) == 1
    assert ctx.validated_records[0].ref_id == "SKU-001"

