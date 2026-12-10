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
    assert res["date"] == "2026-12-03"
    assert res["data_complete"] is True
    assert res["net_sales"] == round(res["gross_sales"] - res["returns"], 2)
    assert res["variance_amount"] == round(res["net_sales"] - res["target"], 2)

    missing = calc.calc_sales_vs_target(ref, [], {})
    assert missing["data_complete"] is False
    assert missing["net_sales"] is None


def test_calc_sales_vs_target_explicit_date_and_default_yesterday() -> None:
    repo, ref = _seeded_repo()
    txs_both = repo.get_pos_transactions("STORE-001", "2026-12-02", "2026-12-03")
    targets_both = repo.get_sales_targets("STORE-001", "2026-12-02", "2026-12-03")

    default_res = calc.calc_sales_vs_target(ref, txs_both, targets_both)
    assert default_res["date"] == "2026-12-03"

    explicit_res = calc.calc_sales_vs_target(ref, txs_both, targets_both, target_date="2026-12-02")
    assert explicit_res["date"] == "2026-12-02"
    assert explicit_res["data_complete"] is True
    assert explicit_res["net_sales"] != default_res["net_sales"]
    assert explicit_res["variance_amount"] == round(explicit_res["net_sales"] - explicit_res["target"], 2)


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


def test_calc_sales_trend_7d_and_basket_metrics() -> None:
    repo, ref = _seeded_repo()
    txs = repo.get_pos_transactions("STORE-001", "2026-11-27", "2026-12-03")

    trend = calc.calc_sales_trend_7d(ref, txs)
    assert trend["period_start"] == "2026-11-27"
    assert trend["period_end"] == "2026-12-03"
    assert len(trend["daily"]) == 7
    assert trend["data_complete"] is True
    assert trend["total_net_sales"] == 3256.6
    assert trend["trend"] == "downward"

    basket = calc.calc_pos_basket_metrics(ref, txs)
    assert basket["data_complete"] is True
    assert basket["purchase_transaction_count"] == 86
    assert basket["gross_sales"] == 3324.3
    assert basket["average_basket_value"] == 38.65

    empty_basket = calc.calc_pos_basket_metrics(ref, [])
    assert empty_basket["data_complete"] is False
    assert empty_basket["average_basket_value"] is None


def test_calc_product_category_rankings_cl10_limits_and_tie_break() -> None:
    repo, ref = _seeded_repo()
    txs = repo.get_pos_transactions("STORE-001", "2026-11-27", "2026-12-03")
    active_prods = repo.get_products_with_inventory("STORE-001", include_inactive=False)

    rank = calc.calc_product_category_rankings(ref, active_prods, txs, metric="net_sales")
    assert rank["data_complete"] is True
    assert len(rank["top_products"]) == 5
    assert len(rank["bottom_products"]) == 5
    assert len(rank["top_categories"]) == 3
    assert len(rank["bottom_categories"]) == 3
    assert rank["top_products"][0]["product_id"] == "SKU-003"
    assert all(p["product_id"] != "SKU-018" for p in rank["top_products"] + rank["bottom_products"])

    # Fewer than 6 categories returns all without duplicating bottom_categories (CL-10)
    few_prods = [p for p in active_prods if p["category"] in ("Dairy", "Bakery")]
    few_rank = calc.calc_product_category_rankings(ref, few_prods, txs, metric="units_sold")
    assert len(few_rank["top_categories"]) == 2
    assert few_rank["bottom_categories"] == []


def test_calc_understaffed_shifts_and_daily_priorities_cl04_cl14() -> None:
    repo, ref = _seeded_repo()
    shifts = repo.get_shifts_with_assignments("STORE-001", "2026-12-04", "2026-12-10")
    s_res = calc.calc_understaffed_shifts(ref, shifts)
    assert s_res["data_complete"] is True
    assert [(s["shift_id"], s["shortfall"]) for s in s_res["understaffed_shifts"]] == [("SHF-001", 2), ("SHF-003", 1)]

    incomplete_res = calc.calc_understaffed_shifts(
        ref,
        [{"shift_id": "SHF-X", "shift_date": "2026-12-04", "shift_window": "06:00-14:00", "required_coverage": None, "assignments": []}],
    )
    assert incomplete_res["data_complete"] is False
    assert len(incomplete_res["incomplete_shifts"]) == 1

    deliveries = calc.calc_delivery_risks(ref, repo.get_expected_deliveries("STORE-001"))
    low_stock = calc.calc_low_stock_products(repo.get_products_with_inventory("STORE-001"))
    tasks = repo.get_open_tasks("STORE-001")
    prio = calc.calc_daily_priorities(ref, tasks, deliveries, low_stock, s_res)

    assert (prio["p1_count"], prio["p2_count"], prio["p3_count"]) == (3, 7, 1)
    p1_ids = [i["reference_id"] for i in prio["prioritized_items"] if i["tier"] == "P1"]
    assert p1_ids == ["DEL-001", "TSK-002", "TSK-001"]
    all_ids = [i["reference_id"] for i in prio["prioritized_items"]]
    assert len(all_ids) == len(set(all_ids))  # Deduplicated across tiers

