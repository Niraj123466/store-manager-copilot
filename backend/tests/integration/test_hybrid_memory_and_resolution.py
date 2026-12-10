"""Integration tests for multi-turn memory, session isolation, and CL-11 vs ACT-12 ambiguity (T049)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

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
    ctx = mem.load_context("s-3turn", now_utc=datetime(2026, 12, 7, 10, 5, 0, tzinfo=UTC))
    assert len(ctx.validated_records) == 1
    assert ctx.validated_records[0].ref_id == "SKU-001"


def test_act05_narrowing_persists_and_supersedes_across_unrelated_turns() -> None:
    conn = get_connection(":memory:")
    client = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Multi-product ACT-05 -> narrow to SKU-001 -> 3+ unrelated turns (incl. ACT-03) -> "that product" & "lowest-stock"
    assert client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Which products are out of stock or below reorder level?"}).status_code == 200
    r_low = client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Which of those has the lowest stock?"})
    assert r_low.status_code == 200 and "SKU-001" in r_low.json()["reply"]

    for q in (
        "How did yesterday's sales compare with target?",
        "Which products and categories sell best and worst?",
        "Which deliveries are overdue or at risk?",
        "Are any upcoming shifts understaffed?",
    ):
        assert client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": q}).status_code == 200

    r_that = client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Replenish that product with Ravi"}).json()
    assert r_that["pending_action"] is not None
    assert r_that["pending_action"]["payload"]["product_id"] == "SKU-001"
    assert r_that["pending_action"]["payload"]["quantity"] == 60

    r_lowest = client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Replenish the lowest-stock product with Ravi"}).json()
    assert r_lowest["pending_action"] is not None
    assert r_lowest["pending_action"]["payload"]["product_id"] == "SKU-001"

    # 2. Newer explicit product selection (SKU-002) supersedes SKU-001
    r_super = client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Replenish SKU-002 5 for Ravi"}).json()
    assert r_super["pending_action"]["payload"]["product_id"] == "SKU-002"
    r_after = client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Replenish that product with Ravi"}).json()
    assert r_after["pending_action"]["payload"]["product_id"] == "SKU-002"

    # 3. Deactivating newest selection (SKU-002) must NOT fall back to older SKU-001
    conn.execute("UPDATE products SET is_active = 0 WHERE product_id = 'SKU-002'")
    conn.commit()
    r_stale = client.post("/api/chat", headers=headers, json={"session_id": "s-prec", "message": "Replenish that product with Ravi"}).json()
    assert r_stale["pending_action"] is None

    # 4. Tied lowest-stock items require clarification
    conn2 = get_connection(":memory:")
    c2 = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn2))  # type: ignore[arg-type]
    tok2 = c2.post("/api/auth/login", json={}).json()["access_token"]
    h2 = {"Authorization": f"Bearer {tok2}"}
    conn2.execute("UPDATE inventory_balances SET available_qty = 0 WHERE store_id = 'STORE-001' AND product_id = 'SKU-002'")
    conn2.commit()
    c2.post("/api/chat", headers=h2, json={"session_id": "s-tie", "message": "Which products are out of stock or below reorder level?"})
    r_tie = c2.post("/api/chat", headers=h2, json={"session_id": "s-tie", "message": "Replenish the lowest-stock product"}).json()
    assert r_tie["pending_action"] is None
    assert "tied" in r_tie["reply"].lower()


def test_fallback_ambiguous_staff_and_product_never_auto_default() -> None:
    conn = get_connection(":memory:")
    client = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    conn.execute("INSERT INTO products (product_id, name, category, unit_price, is_active) VALUES ('SKU-099', 'Whole Milk 500ml', 'Dairy', 1.5, 1)")
    conn.execute("INSERT INTO inventory_balances (store_id, product_id, available_qty, reorder_level, target_stock_level, stock_age_days) VALUES ('STORE-001', 'SKU-099', 5, 10, 20, 1)")
    conn.execute("INSERT INTO staff_members (staff_id, store_id, name, role) VALUES ('STF-099', 'STORE-001', 'Ravi Sharma', 'Cashier')")
    conn.commit()

    for prompt in (
        "Assign closing checklist to Ravi tomorrow",
        "Log safety incident spill near aisle assign to Ravi",
        "Create roster change request for Ravi tomorrow swap shift",
        "Create customer complaint damaged item assign to Ravi",
        "Assign shelf-refill for SKU-004 to Ravi tomorrow",
    ):
        r = client.post("/api/chat", headers=headers, json={"session_id": "s-amb-stf", "message": prompt}).json()
        assert r["pending_action"] is None, f"Unexpected preview for {prompt}"
        assert "STF-001" in r["reply"] and "STF-099" in r["reply"]

    for prompt in (
        "Request disposal of 4 Whole Milk expired",
        "Assign shelf-refill for Whole Milk to Anita tomorrow",
        "Request price label correction for Whole Milk current 3.00 expected 2.50",
        "Raise promotion request for Whole Milk 10% off",
        "Raise mismatch investigation for Whole Milk physical 4 system 6",
        "Record goods-receipt discrepancy on DEL-001 for Whole Milk expected 40 received 32",
        "Raise refund approval for TX-0001 Whole Milk amount 2.50",
    ):
        r = client.post("/api/chat", headers=headers, json={"session_id": "s-amb-sku", "message": prompt}).json()
        assert r["pending_action"] is None, f"Unexpected preview for {prompt}"
        assert "SKU-001" in r["reply"] and "SKU-099" in r["reply"]


def test_fallback_persists_only_validated_entities_for_multiturn_recall() -> None:
    conn = get_connection(":memory:")
    client = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    r1 = client.post("/api/chat", headers=headers, json={"session_id": "s-fb-mem", "message": "Replenish SKU-001 10 for Ravi"})
    assert r1.status_code == 200 and r1.json()["pending_action"] is not None

    # Unvalidated SKU-999 must not persist validated_entities
    r_bad = client.post("/api/chat", headers=headers, json={"session_id": "s-fb-mem", "message": "Replenish SKU-999 10"})
    assert r_bad.json()["pending_action"] is None

    for q in (
        "How did yesterday's sales compare with target?",
        "Which deliveries are overdue or at risk?",
        "Are any upcoming shifts understaffed?",
    ):
        client.post("/api/chat", headers=headers, json={"session_id": "s-fb-mem", "message": q})

    r_him = client.post("/api/chat", headers=headers, json={"session_id": "s-fb-mem", "message": "Assign opening checklist to him for tomorrow"}).json()
    assert r_him["pending_action"] is not None
    assert r_him["pending_action"]["payload"]["owner_staff_id"] == "STF-001"


def test_action_status_queries_and_chat_approval_safety_end_to_end() -> None:
    conn = get_connection(":memory:")
    client = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # Global pending action in session s-other must NEVER be guessed in s-fresh
    p_other = client.post("/api/chat", headers=headers, json={"session_id": "s-other", "message": "Replenish SKU-001 5 for Ravi"}).json()
    other_aid = p_other["pending_action"]["action_id"]
    r_missing = client.post("/api/chat", headers=headers, json={"session_id": "s-fresh", "message": "Check that action"}).json()
    assert r_missing["pending_action"] is None
    assert "no single pending action" in r_missing["reply"].lower()
    assert conn.execute("SELECT status FROM pending_actions WHERE action_id = ?", (other_aid,)).fetchone()[0] == "pending"

    # Single action in session s-act: explicit ID approval in chat does NOT execute; status query reads live DB
    p1 = client.post("/api/chat", headers=headers, json={"session_id": "s-act", "message": "Replenish SKU-001 10 for Ravi"}).json()
    aid1 = p1["pending_action"]["action_id"]
    r_app_id = client.post("/api/chat", headers=headers, json={"session_id": "s-act", "message": f"Approve {aid1}"}).json()
    assert r_app_id["pending_action"] is None
    assert "actionpreviewcard" in r_app_id["reply"].lower() or "approve" in r_app_id["reply"].lower()
    assert conn.execute("SELECT status FROM pending_actions WHERE action_id = ?", (aid1,)).fetchone()[0] == "pending"

    # Out-of-band approve -> status query returns live executed status + reference_id
    app_resp = client.post(f"/api/actions/{aid1}/approve", headers=headers).json()
    ref_id = app_resp["reference_id"]
    r_status = client.post("/api/chat", headers=headers, json={"session_id": "s-act", "message": "What happened to that action?"}).json()
    assert "executed" in r_status["reply"].lower()
    assert ref_id in r_status["reply"]

    # Multiple candidate actions in s-two -> vague approval & status query both clarify without mutating
    pa1 = client.post("/api/chat", headers=headers, json={"session_id": "s-two", "message": "Replenish SKU-001 5 for Ravi"}).json()["pending_action"]["action_id"]
    pa2 = client.post("/api/chat", headers=headers, json={"session_id": "s-two", "message": "Replenish SKU-002 5 for Ravi"}).json()["pending_action"]["action_id"]
    r_amb_app = client.post("/api/chat", headers=headers, json={"session_id": "s-two", "message": "Approve that"}).json()
    r_amb_chk = client.post("/api/chat", headers=headers, json={"session_id": "s-two", "message": "Check that action"}).json()
    assert pa1 in r_amb_app["reply"] and pa2 in r_amb_app["reply"]
    assert pa1 in r_amb_chk["reply"] and pa2 in r_amb_chk["reply"]
    assert conn.execute("SELECT status FROM pending_actions WHERE action_id = ?", (pa1,)).fetchone()[0] == "pending"
    assert conn.execute("SELECT status FROM pending_actions WHERE action_id = ?", (pa2,)).fetchone()[0] == "pending"


def test_ts009_category_recall_and_ts012_stale_non_unique_clarification() -> None:
    from models.routing import ActivityId, IntentClassification, IntentType, ResponseLanguage

    class _SeqLLM:
        def __init__(self, seq):
            self._seq = list(seq)

        def generate_text(self, system_prompt: str, user_prompt: str) -> str:
            return user_prompt

        def generate_text_stream(self, system_prompt: str, user_prompt: str):
            yield user_prompt

        def classify_intent(self, *, system_prompt: str, user_context_payload: str, timeout_seconds: float | None = None):
            return self._seq.pop(0) if self._seq else None

    # TS-009: Earlier validated category ("Dairy") recalled after 3 unrelated turns
    conn = get_connection(":memory:")
    seed_database(conn)
    llm9 = _SeqLLM([
        IntentClassification(intent_type=IntentType.INSIGHT, activity_id=ActivityId.ACT_01, response_language=ResponseLanguage.EN),
        IntentClassification(intent_type=IntentType.INSIGHT, activity_id=ActivityId.ACT_07, response_language=ResponseLanguage.EN),
        IntentClassification(intent_type=IntentType.INSIGHT, activity_id=ActivityId.ACT_09, response_language=ResponseLanguage.EN),
        IntentClassification(
            intent_type=IntentType.EXECUTION,
            activity_id=ActivityId.ACT_14,
            extracted_params={"category": "that category", "staff_ref": "Anita"},  # type: ignore[arg-type]
            response_language=ResponseLanguage.EN,
        ),
    ])
    client = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn, llm_client=llm9))  # type: ignore[arg-type]
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    mem = HybridMemoryStore(conn)
    cat_meta = mem.build_assistant_metadata(
        activity="ACT-03",
        reference_date="2026-12-04",
        validated_entities=[{"kind": "category", "id": "Dairy", "label": "Dairy", "provenance": "db_validated"}],
    )
    conn.execute(
        "INSERT INTO session_owners (session_id, store_id, actor_id, created_at) VALUES ('s-ts009', 'STORE-001', 'MGR-001', '2026-12-07T10:00:00Z')"
    )
    conn.execute(
        "INSERT INTO conversation_turns (session_id, role, content, metadata_json, created_at) VALUES ('s-ts009', 'assistant', 'Dairy top category', ?, '2026-12-07T10:00:00Z')",
        (json.dumps(cat_meta),),
    )
    conn.commit()

    for q in ("Yesterday sales", "Deliveries", "Shifts"):
        assert client.post("/api/chat", headers=headers, json={"session_id": "s-ts009", "message": q}).status_code == 200

    r_cat = client.post("/api/chat", headers=headers, json={"session_id": "s-ts009", "message": "Assign stock count for that category to Anita"}).json()
    assert r_cat["pending_action"] is not None
    assert r_cat["pending_action"]["payload"]["category"] == "Dairy"
    assert r_cat["pending_action"]["payload"]["owner_staff_id"] == "STF-002"

    # TS-012: Multiple non-unique prior products + "Use the same item again" -> clarification
    llm12 = _SeqLLM([
        IntentClassification(intent_type=IntentType.INSIGHT, activity_id=ActivityId.ACT_05, response_language=ResponseLanguage.EN),
        IntentClassification(
            intent_type=IntentType.EXECUTION,
            activity_id=ActivityId.ACT_11,
            extracted_params={"product_ref": "the same item"},  # type: ignore[arg-type]
            response_language=ResponseLanguage.EN,
        ),
    ])
    c12 = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=get_connection(":memory:"), llm_client=llm12))  # type: ignore[arg-type]
    h12 = {"Authorization": f"Bearer {c12.post('/api/auth/login', json={}).json()['access_token']}"}
    c12.post("/api/chat", headers=h12, json={"session_id": "s-ts012", "message": "Low stock?"})
    r12 = c12.post("/api/chat", headers=h12, json={"session_id": "s-ts012", "message": "Use the same item again"}).json()
    assert r12["pending_action"] is None
    assert "multiple" in r12["reply"].lower() or "specify" in r12["reply"].lower()


def test_act05_followup_parity_between_gemini_and_offline_modes() -> None:
    """FR-049 (CL-16): Read-only ACT-05 lowest-stock follow-up & tie clarification match across Gemini and offline modes."""
    from models.routing import ActivityId, IntentClassification, IntentType, ResponseLanguage

    class _SeqLLM:
        def __init__(self, seq: list[IntentClassification]) -> None:
            self._seq = list(seq)

        def generate_text(self, system_prompt: str, user_prompt: str) -> str:
            return user_prompt

        def generate_text_stream(self, system_prompt: str, user_prompt: str):
            yield user_prompt

        def classify_intent(self, *, system_prompt: str, user_context_payload: str, timeout_seconds: float | None = None):
            return self._seq.pop(0) if self._seq else None

    # 1. Even if Gemini classifies Turn 2 as CLARIFICATION_NEEDED or ACT-05, ACT-05-followup focuses SKU-001 cleanly
    llm_gemini = _SeqLLM([
        IntentClassification(intent_type=IntentType.INSIGHT, activity_id=ActivityId.ACT_05, response_language=ResponseLanguage.EN),
        IntentClassification(
            intent_type=IntentType.EXECUTION,
            activity_id=ActivityId.ACT_11,
            extracted_params={"staff_ref": "Ravi"},
            response_language=ResponseLanguage.EN,
        ),
    ])
    c_gem = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=get_connection(":memory:"), llm_client=llm_gemini))  # type: ignore[arg-type]
    h_gem = {"Authorization": f"Bearer {c_gem.post('/api/auth/login', json={}).json()['access_token']}"}
    assert c_gem.post("/api/chat", headers=h_gem, json={"session_id": "s-gem-par", "message": "Which products are out of stock?"}).status_code == 200
    r_mid = c_gem.post("/api/chat", headers=h_gem, json={"session_id": "s-gem-par", "message": "Which of those has the lowest stock?"}).json()
    assert "SKU-001" in r_mid["reply"] and r_mid["pending_action"] is None
    r_exec = c_gem.post("/api/chat", headers=h_gem, json={"session_id": "s-gem-par", "message": "Assign replenishment to Ravi"}).json()
    assert r_exec["pending_action"] is not None
    assert r_exec["pending_action"]["payload"]["product_id"] == "SKU-001"
    assert r_exec["pending_action"]["payload"]["quantity"] == 60

    # 2. Tied lowest stock in Gemini mode still asks clarification rather than guessing
    conn_tie = get_connection(":memory:")
    seed_database(conn_tie)
    conn_tie.execute("UPDATE inventory_balances SET available_qty = 0 WHERE store_id = 'STORE-001' AND product_id = 'SKU-003'")
    conn_tie.commit()
    llm_tie = _SeqLLM([
        IntentClassification(intent_type=IntentType.INSIGHT, activity_id=ActivityId.ACT_05, response_language=ResponseLanguage.EN),
    ])
    c_tie = TestClient(create_app(settings=Settings(db_path=":memory:"), db_conn=conn_tie, llm_client=llm_tie))  # type: ignore[arg-type]
    h_tie = {"Authorization": f"Bearer {c_tie.post('/api/auth/login', json={}).json()['access_token']}"}
    assert c_tie.post("/api/chat", headers=h_tie, json={"session_id": "s-tie-par", "message": "Which products are out of stock?"}).status_code == 200
    r_tie = c_tie.post("/api/chat", headers=h_tie, json={"session_id": "s-tie-par", "message": "Which of those has the lowest stock?"}).json()
    assert r_tie["pending_action"] is None
    assert "tied" in r_tie["reply"].lower() or "clarify" in r_tie["reply"].lower() or "which" in r_tie["reply"].lower()

