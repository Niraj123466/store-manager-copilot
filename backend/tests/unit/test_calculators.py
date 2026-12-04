"""Unit tests for deterministic insight calculators (T012)."""

from __future__ import annotations

from datetime import date

from calculators import insights as calc
from db.connection import get_connection
from db.seed import seed_database
from repositories.read_repos import ReadOnlyStoreRepository


def _seeded_repo() -> tuple[ReadOnlyStoreRepository, date]:
    conn = get_connection(":memory:")
    ref = date(2026, 12, 4)
    seed_database(conn, reference_date=ref)
    return ReadOnlyStoreRepository(conn), ref


def test_calc_sales_vs_target_net_sales_and_missing() -> None:
    repo, ref = _seeded_repo()
    res = calc.calc_sales_vs_target(ref, repo.get_pos_transactions("STORE-001", "2026-12-03", "2026-12-03"), repo.get_sales_targets("STORE-001", "2026-12-03", "2026-12-03"))
    assert res["data_complete"] is True
    assert res["net_sales"] == round(res["gross_sales"] - res["returns"], 2)
    assert res["variance_amount"] == round(res["net_sales"] - res["target"], 2)

    missing = calc.calc_sales_vs_target(ref, [], {})
    assert missing["data_complete"] is False
    assert missing["net_sales"] is None


def test_calc_overstocked_slow_moving_and_missing_reorder_level() -> None:
    repo, ref = _seeded_repo()
    txs = repo.get_pos_transactions("STORE-001", "2026-11-20", "2026-12-03")
    prods = repo.get_products_with_inventory("STORE-001")
    res = calc.calc_overstocked_and_slow_moving(ref, prods, txs)
    over_ids = {p["product_id"] for p in res["overstocked"]}
    slow_ids = {p["product_id"] for p in res["slow_moving"]}
    indet_ids = {p["product_id"] for p in res["indeterminable"]}
    assert "SKU-006" in over_ids
    assert "SKU-009" in slow_ids
    assert "SKU-017" in indet_ids  # 0 sales & reorder_level == 0


def test_calc_delivery_classification_and_discrepancy_surfacing() -> None:
    ref = date(2026, 12, 4)
    deliveries = [
        {"delivery_id": "D1", "supplier_name": "S1", "expected_date": "2026-12-03", "status": "In Transit", "arrival_confirmed": 0, "severity": "High"},
        {"delivery_id": "D2", "supplier_name": "S2", "expected_date": "2026-12-04", "status": "Pending", "arrival_confirmed": 0, "severity": "Medium"},
        {"delivery_id": "D3", "supplier_name": "S3", "expected_date": "2026-12-06", "status": "Discrepancy Reported", "arrival_confirmed": 0, "severity": "Low"},
        {"delivery_id": "D4", "supplier_name": "S4", "expected_date": "2026-12-02", "status": "Delivered", "arrival_confirmed": 1, "severity": "Low"},
    ]
    res = calc.calc_delivery_risks(ref, deliveries)
    assert [d["delivery_id"] for d in res["overdue"]] == ["D1"]
    assert [d["delivery_id"] for d in res["at_risk"]] == ["D2"]
    assert [d["delivery_id"] for d in res["discrepancy_reported"]] == ["D3"]


def test_calc_high_return_weighted_store_avg_and_low_volume_guard() -> None:
    ref = date(2026, 12, 4)
    prods = [{"product_id": "A", "name": "Item A"}, {"product_id": "B", "name": "Item B"}]
    txs = [
        {"tx_date": "2026-12-03", "tx_type": "purchase", "product_id": "A", "quantity": 10, "amount": 100},
        {"tx_date": "2026-12-03", "tx_type": "return", "product_id": "A", "quantity": 2, "amount": 20},
        {"tx_date": "2026-12-03", "tx_type": "purchase", "product_id": "B", "quantity": 2, "amount": 20},
        {"tx_date": "2026-12-03", "tx_type": "return", "product_id": "B", "quantity": 1, "amount": 10},
    ]
    res = calc.calc_high_return_products(ref, prods, txs)
    assert [f["product_id"] for f in res["flagged"]] == ["A"]  # 20% > 10%
    assert [lv["product_id"] for lv in res["low_volume_observations"]] == ["B"]  # < 5 sold

