"""Unit tests for DeterministicEntityResolver (T045: TS-015..TS-020, TS-036..TS-039, TS-042)."""

from __future__ import annotations

from agents.entity_resolver import DeterministicEntityResolver
from agents.memory import HybridMemoryContext, ValidatedMemoryRecord
from db.connection import get_connection
from db.seed import seed_database
from repositories.audit_and_actions import PendingActionRepository


def _resolver():
    conn = get_connection(":memory:")
    seed_database(conn)
    return DeterministicEntityResolver(conn, "STORE-001", "MGR-001", "2026-12-04"), conn


def test_similar_product_and_staff_names_ask_clarification() -> None:
    res, conn = _resolver()
    conn.execute(
        "INSERT INTO products (product_id, name, category, unit_price, is_active) VALUES (?, ?, ?, ?, 1)",
        ("SKU-099", "Whole Milk 500ml", "Dairy", 1.50),
    )
    conn.execute(
        "INSERT INTO inventory_balances (store_id, product_id, available_qty, reorder_level, target_stock_level, stock_age_days) VALUES ('STORE-001', 'SKU-099', 5, 10, 20, 1)"
    )
    p_ambig = res.resolve_product(product_ref="Whole Milk")
    assert p_ambig.status == "ambiguous"
    assert "SKU-001" in (p_ambig.clarification_prompt or "")
    assert "SKU-099" in (p_ambig.clarification_prompt or "")

    conn.execute(
        "INSERT INTO staff_members (staff_id, store_id, name, role) VALUES ('STF-099', 'STORE-001', 'Ravi Sharma', 'Cashier')"
    )
    s_ambig = res.resolve_staff(staff_ref="Ravi")
    assert s_ambig.status == "ambiguous"
    assert "STF-001" in (s_ambig.clarification_prompt or "")
    assert "STF-099" in (s_ambig.clarification_prompt or "")


def test_act05_five_rule_ambiguity_and_tie_breaking() -> None:
    res, conn = _resolver()
    act05_meta = {
        "activity": "ACT-05",
        "insight_data": {
            "out_of_stock": [{"product_id": "SKU-001", "name": "Whole Milk 1L", "available_qty": 0}],
            "below_reorder_level": [{"product_id": "SKU-002", "name": "Sourdough Bread 500g", "available_qty": 8}],
        },
    }

    # Rule 1: multiple low-stock + "replenish that product" -> clarify
    r1 = res.resolve_product(product_ref="that product", message="Replenish that product", last_meta=act05_meta)
    assert r1.status == "ambiguous"

    # Rule 2: explicit "lowest-stock product" -> unique lowest SKU-001
    r2 = res.resolve_product(message="Replenish the lowest-stock product", last_meta=act05_meta)
    assert r2.status == "resolved"
    assert r2.resolved_params["product_id"] == "SKU-001"

    # Rule 3: tied lowest-stock items -> clarify instead of tie-break by product_id
    conn.execute("UPDATE inventory_balances SET available_qty = 0 WHERE store_id = 'STORE-001' AND product_id = 'SKU-002'")
    r3 = res.resolve_product(message="Replenish the lowest-stock product", last_meta=act05_meta)
    assert r3.status == "ambiguous"
    assert "tied" in (r3.clarification_prompt or "").lower()

    # Rule 4: single valid item -> resolves after DB check
    single_meta = {
        "activity": "ACT-05",
        "insight_data": {
            "out_of_stock": [{"product_id": "SKU-001", "name": "Whole Milk 1L", "available_qty": 0}],
            "below_reorder_level": [],
        },
    }
    r4 = res.resolve_product(product_ref="that product", message="Replenish that product", last_meta=single_meta)
    assert r4.status == "resolved"
    assert r4.resolved_params["product_id"] == "SKU-001"

    # Rule 5: stale/inactive item -> invalid/clarify
    conn.execute("UPDATE products SET is_active = 0 WHERE product_id = 'SKU-001'")
    r5 = res.resolve_product(product_ref="that product", message="Replenish that product", last_meta=single_meta)
    assert r5.status == "invalid"


def test_invalid_sku_staff_and_action_context_isolation() -> None:
    res, conn = _resolver()
    assert res.resolve_product(product_ref="SKU-999").status == "invalid"
    assert res.resolve_staff(staff_ref="STF-999").status == "invalid"

    # Single pending action in DB outside session context MUST NOT be inferred (FR-052, TS-019)
    pa_repo = PendingActionRepository(conn)
    pa = pa_repo.create_pending(
        store_id="STORE-001",
        actor_id="MGR-001",
        action_type="create_replenishment_task",
        payload={"product_id": "SKU-001", "quantity": 10},
        preview_summary="Replenish 10x SKU-001",
    )
    empty_ctx = HybridMemoryContext()
    no_guess = res.resolve_action_reference(message="Approve that", memory_ctx=empty_ctx)
    assert no_guess.status == "missing"

    # When action is in session context AND executed out-of-band, live DB status is returned (TS-042)
    pa_repo.claim_for_execution(pa.action_id, "STORE-001")
    pa_repo.mark_executed(pa.action_id, "STORE-001", "TSK-555", {"ok": True})
    ctx = HybridMemoryContext(
        validated_records=[
            ValidatedMemoryRecord(
                kind="action",
                ref_id=pa.action_id,
                label="create_replenishment_task",
                provenance="persisted_action",
                source_turn_id=1,
            )
        ]
    )
    live = res.resolve_action_reference(message="Approve that", memory_ctx=ctx)
    assert live.status == "resolved"
    assert live.resolved_params["status"] == "executed"
    assert live.resolved_params["reference_id"] == "TSK-555"


def test_act05_narrowing_precedence_and_superseding_selection() -> None:
    res, conn = _resolver()
    # Turn 1: multi-product ACT-05 (SKU-001 qty 0, SKU-002 qty 8, SKU-003 qty 10)
    # Turn 2: ACT-05-followup narrowed to SKU-001
    # Turns 3-5: unrelated turns (including ACT-03 multi-product list)
    ctx_narrowed = HybridMemoryContext(
        validated_records=[
            ValidatedMemoryRecord(
                kind="product",
                ref_id="SKU-004",
                label="Bananas 1kg",
                provenance="db_validated",
                source_turn_id=4,
                activity="ACT-03",
            ),
            ValidatedMemoryRecord(
                kind="product",
                ref_id="SKU-001",
                label="Whole Milk 1L",
                provenance="db_validated",
                source_turn_id=2,
                activity="ACT-05-followup",
                extra={"focus": "single", "available_qty": 0},
            ),
            ValidatedMemoryRecord(
                kind="product",
                ref_id="SKU-002",
                label="Sourdough Bread 500g",
                provenance="db_validated",
                source_turn_id=1,
                activity="ACT-05",
                extra={"available_qty": 8},
            ),
        ]
    )
    r_that = res.resolve_product(message="Replenish that product", memory_ctx=ctx_narrowed)
    assert r_that.status == "resolved"
    assert r_that.resolved_params["product_id"] == "SKU-001"

    r_low = res.resolve_product(message="Replenish the lowest-stock product", memory_ctx=ctx_narrowed)
    assert r_low.status == "resolved"
    assert r_low.resolved_params["product_id"] == "SKU-001"

    # Newer explicit product selection (turn 5) supersedes older narrowed selection (turn 2)
    ctx_superseded = HybridMemoryContext(
        validated_records=[
            ValidatedMemoryRecord(
                kind="product",
                ref_id="SKU-002",
                label="Sourdough Bread 500g",
                provenance="db_validated",
                source_turn_id=5,
                activity="execution",
                extra={"focus": "single"},
            ),
            *ctx_narrowed.validated_records,
        ]
    )
    r_super = res.resolve_product(message="Replenish that product", memory_ctx=ctx_superseded)
    assert r_super.status == "resolved"
    assert r_super.resolved_params["product_id"] == "SKU-002"

    # If newest selected product becomes inactive, NEVER fall back to older SKU-001
    conn.execute("UPDATE products SET is_active = 0 WHERE product_id = 'SKU-002'")
    r_inactive = res.resolve_product(message="Replenish that product", memory_ctx=ctx_superseded)
    assert r_inactive.status == "invalid"


def test_action_status_live_db_and_ambiguity_clarification() -> None:
    res, conn = _resolver()
    pa_repo = PendingActionRepository(conn)
    pa1 = pa_repo.create_pending(
        store_id="STORE-001",
        actor_id="MGR-001",
        action_type="create_replenishment_task",
        payload={"product_id": "SKU-001", "quantity": 10},
        preview_summary="Replenish 10x SKU-001",
    )
    pa2 = pa_repo.create_pending(
        store_id="STORE-001",
        actor_id="MGR-001",
        action_type="create_replenishment_task",
        payload={"product_id": "SKU-002", "quantity": 5},
        preview_summary="Replenish 5x SKU-002",
    )
    ctx_two = HybridMemoryContext(
        validated_records=[
            ValidatedMemoryRecord(kind="action", ref_id=pa1.action_id, label="a1", provenance="persisted_action", source_turn_id=1),
            ValidatedMemoryRecord(kind="action", ref_id=pa2.action_id, label="a2", provenance="persisted_action", source_turn_id=2),
        ]
    )
    amb = res.resolve_action_reference(message="Check that action", memory_ctx=ctx_two)
    assert amb.status == "ambiguous"
    assert pa1.action_id in (amb.clarification_prompt or "")
    assert pa2.action_id in (amb.clarification_prompt or "")

    explicit = res.resolve_action_reference(message=f"Status of {pa2.action_id}", memory_ctx=ctx_two)
    assert explicit.status == "resolved"
    assert explicit.resolved_params["action_id"] == pa2.action_id
    assert explicit.resolved_params["status"] == "pending"

