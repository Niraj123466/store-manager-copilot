"""Pure deterministic calculators for Activities 01-10 (FR-001..FR-010, CL-01..CL-04, CL-08..CL-10, CL-14)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

SEVERITY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}


def calc_sales_vs_target(
    reference_date: date,
    transactions: list[dict[str, Any]],
    targets: dict[str, float],
    target_date: str | None = None,
) -> dict[str, Any]:
    """FR-001 (Activity 01): Yesterday's (or explicit date's) Net Sales vs. Target (CL-08, CL-09)."""
    query_date = target_date or (reference_date - timedelta(days=1)).isoformat()
    day_txs = [t for t in transactions if t["tx_date"] == query_date]
    if not day_txs:
        return {
            "date": query_date,
            "data_complete": False,
            "disclosure": f"No POS transactions found for {query_date}; missing data is not treated as zero.",
            "gross_sales": None,
            "returns": None,
            "net_sales": None,
            "target": targets.get(query_date),
            "variance_amount": None,
            "variance_pct": None,
        }
    gross = round(sum(float(t["amount"]) for t in day_txs if t["tx_type"] == "purchase"), 2)
    returns = round(sum(float(t["amount"]) for t in day_txs if t["tx_type"] == "return"), 2)
    net = round(gross - returns, 2)
    target = targets.get(query_date)
    if target is None:
        return {
            "date": query_date,
            "data_complete": False,
            "disclosure": f"Daily sales target is missing for {query_date}.",
            "gross_sales": gross,
            "returns": returns,
            "net_sales": net,
            "target": None,
            "variance_amount": None,
            "variance_pct": None,
        }
    var_amt = round(net - target, 2)
    var_pct = round((var_amt / target) * 100, 2) if target > 0 else None
    return {
        "date": query_date,
        "data_complete": True,
        "gross_sales": gross,
        "returns": returns,
        "net_sales": net,
        "target": target,
        "variance_amount": var_amt,
        "variance_pct": var_pct,
    }


def calc_sales_trend_7d(
    reference_date: date,
    transactions: list[dict[str, Any]],
) -> dict[str, Any]:
    """FR-002 (Activity 02): Last 7 completed days [ref-7, ref-1] daily Net Sales & trend."""
    days = [(reference_date - timedelta(days=d)).isoformat() for d in range(7, 0, -1)]
    by_day: dict[str, dict[str, float]] = {d: {"gross": 0.0, "returns": 0.0, "count": 0} for d in days}
    for t in transactions:
        d = t["tx_date"]
        if d in by_day:
            by_day[d]["count"] += 1
            if t["tx_type"] == "purchase":
                by_day[d]["gross"] += float(t["amount"])
            elif t["tx_type"] == "return":
                by_day[d]["returns"] += float(t["amount"])

    missing_days = [d for d in days if by_day[d]["count"] == 0]
    daily_rows = []
    for d in days:
        gross = round(by_day[d]["gross"], 2)
        ret = round(by_day[d]["returns"], 2)
        net = round(gross - ret, 2)
        daily_rows.append(
            {"date": d, "gross_sales": gross, "returns": ret, "net_sales": net, "has_data": by_day[d]["count"] > 0}
        )
    valid_nets = [r["net_sales"] for r in daily_rows if r["has_data"]]
    trend = "insufficient_data"
    if len(valid_nets) >= 2:
        if valid_nets[-1] > valid_nets[0]:
            trend = "upward"
        elif valid_nets[-1] < valid_nets[0]:
            trend = "downward"
        else:
            trend = "flat"
    return {
        "period_start": days[0],
        "period_end": days[-1],
        "daily": daily_rows,
        "total_net_sales": round(sum(r["net_sales"] for r in daily_rows if r["has_data"]), 2),
        "trend": trend,
        "missing_days": missing_days,
        "data_complete": len(missing_days) == 0,
    }


def calc_product_category_rankings(
    reference_date: date,
    products: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    start_date: str | None = None,
    end_date: str | None = None,
    metric: str = "net_sales",
) -> dict[str, Any]:
    """FR-003 (Activity 03): Best/worst active SKUs (Top 5/Bottom 5) & categories (Top 3/Bottom 3) (CL-10)."""
    p_start = start_date or (reference_date - timedelta(days=7)).isoformat()
    p_end = end_date or (reference_date - timedelta(days=1)).isoformat()
    window_txs = [t for t in transactions if p_start <= t["tx_date"] <= p_end]
    if not window_txs:
        return {
            "period_start": p_start,
            "period_end": p_end,
            "metric": metric,
            "data_complete": False,
            "disclosure": f"No POS transactions found in [{p_start}, {p_end}]; cannot confirm zero sales.",
            "top_products": [],
            "bottom_products": [],
            "top_categories": [],
            "bottom_categories": [],
        }

    sku_stats: dict[str, dict[str, float | int]] = {
        p["product_id"]: {"net_sales": 0.0, "units_sold": 0} for p in products
    }
    for t in window_txs:
        pid = t.get("product_id")
        if pid in sku_stats:
            if t["tx_type"] == "purchase":
                sku_stats[pid]["net_sales"] = round(float(sku_stats[pid]["net_sales"]) + float(t["amount"]), 2)
                sku_stats[pid]["units_sold"] = int(sku_stats[pid]["units_sold"]) + int(t["quantity"])
            elif t["tx_type"] == "return":
                sku_stats[pid]["net_sales"] = round(float(sku_stats[pid]["net_sales"]) - float(t["amount"]), 2)

    prod_rows = [
        {
            "product_id": p["product_id"],
            "name": p["name"],
            "category": p["category"],
            "value": sku_stats[p["product_id"]][metric],
        }
        for p in products
    ]
    best_prods = sorted(prod_rows, key=lambda r: (-float(r["value"]), r["product_id"]))[:5]
    worst_prods = sorted(prod_rows, key=lambda r: (float(r["value"]), r["product_id"]))[:5]

    cat_totals: dict[str, float | int] = defaultdict(float if metric == "net_sales" else int)
    for r in prod_rows:
        cat_totals[r["category"]] += r["value"]
    cat_rows = [{"category": c, "value": round(v, 2) if metric == "net_sales" else v} for c, v in cat_totals.items()]

    if len(cat_rows) < 6:
        best_cats = sorted(cat_rows, key=lambda r: (-float(r["value"]), r["category"]))
        bottom_cats = []
    else:
        best_cats = sorted(cat_rows, key=lambda r: (-float(r["value"]), r["category"]))[:3]
        bottom_cats = sorted(cat_rows, key=lambda r: (float(r["value"]), r["category"]))[:3]

    return {
        "period_start": p_start,
        "period_end": p_end,
        "metric": metric,
        "data_complete": True,
        "top_products": best_prods,
        "bottom_products": worst_prods,
        "top_categories": best_cats,
        "bottom_categories": bottom_cats,
    }


def calc_pos_basket_metrics(
    reference_date: date,
    transactions: list[dict[str, Any]],
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """FR-004 (Activity 04): Purchase transaction count & Average Basket Value = Gross Sales / Count (CL-09)."""
    p_start = start_date or (reference_date - timedelta(days=7)).isoformat()
    p_end = end_date or (reference_date - timedelta(days=1)).isoformat()
    purchases = [
        t for t in transactions if p_start <= t["tx_date"] <= p_end and t["tx_type"] == "purchase"
    ]
    if not purchases:
        return {
            "period_start": p_start,
            "period_end": p_end,
            "purchase_transaction_count": 0,
            "gross_sales": 0.0,
            "average_basket_value": None,
            "data_complete": False,
            "disclosure": f"No purchase transactions found in [{p_start}, {p_end}].",
        }
    gross = round(sum(float(t["amount"]) for t in purchases), 2)
    count = len(purchases)
    return {
        "period_start": p_start,
        "period_end": p_end,
        "purchase_transaction_count": count,
        "gross_sales": gross,
        "average_basket_value": round(gross / count, 2),
        "data_complete": True,
    }


def calc_low_stock_products(products: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-005 (Activity 05): Out-of-stock (== 0) and below reorder level (< reorder_level)."""
    oos = [p for p in products if int(p["available_qty"]) == 0]
    below = [p for p in products if 0 < int(p["available_qty"]) < int(p["reorder_level"])]
    return {"out_of_stock": oos, "below_reorder_level": below}


def calc_overstocked_and_slow_moving(
    reference_date: date,
    products: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
) -> dict[str, Any]:
    """FR-006 (Activity 06): DoS > 30d (fallback > 3x reorder_level if >0), slow-moving < 3 units/14d (CL-01)."""
    p_start = (reference_date - timedelta(days=14)).isoformat()
    p_end = (reference_date - timedelta(days=1)).isoformat()
    window_purchases = [
        t for t in transactions if p_start <= t["tx_date"] <= p_end and t["tx_type"] == "purchase"
    ]
    if not window_purchases:
        return {
            "period_start": p_start,
            "period_end": p_end,
            "data_complete": False,
            "disclosure": "POS sales data is missing for the 14-day window; missing data is not treated as zero sales.",
            "overstocked": [],
            "slow_moving": [],
            "indeterminable": [p["product_id"] for p in products],
        }

    units_by_sku: dict[str, int] = defaultdict(int)
    for t in window_purchases:
        if t.get("product_id"):
            units_by_sku[t["product_id"]] += int(t["quantity"])

    overstocked: list[dict[str, Any]] = []
    slow_moving: list[dict[str, Any]] = []
    indeterminable: list[dict[str, Any]] = []

    for p in products:
        pid = p["product_id"]
        avail = int(p["available_qty"])
        reorder = int(p["reorder_level"])
        units_14d = units_by_sku.get(pid, 0)
        avg_daily = units_14d / 14.0

        if avg_daily > 0:
            dos = round(avail / avg_daily, 2)
            if dos > 30:
                overstocked.append({"product_id": pid, "name": p["name"], "available_qty": avail, "dos_days": dos, "rule": "DoS > 30 days"})
        else:
            if reorder > 0:
                if avail > 3 * reorder:
                    overstocked.append({"product_id": pid, "name": p["name"], "available_qty": avail, "reorder_level": reorder, "rule": "available_qty > 3 * reorder_level (0 confirmed sales)"})
            else:
                indeterminable.append({"product_id": pid, "name": p["name"], "reason": "0 confirmed sales and reorder_level is missing or 0; fallback rule cannot determine classification"})

        if avail > 0 and units_14d < 3:
            slow_moving.append({"product_id": pid, "name": p["name"], "available_qty": avail, "units_sold_14d": units_14d, "rule": "< 3 units sold in 14 days with stock available"})

    return {
        "period_start": p_start,
        "period_end": p_end,
        "data_complete": True,
        "criteria": "Overstocked: DoS > 30d (or > 3x reorder_level when 0 sales & reorder_level > 0); Slow-moving: < 3 units sold in 14d with available_qty > 0",
        "overstocked": overstocked,
        "slow_moving": slow_moving,
        "indeterminable": indeterminable,
    }


def calc_delivery_risks(
    reference_date: date,
    deliveries: list[dict[str, Any]],
) -> dict[str, Any]:
    """FR-007 (Activity 07): Mutually exclusive CL-02 precedence + distinct Discrepancy Reported surfacing."""
    ref_iso = reference_date.isoformat()
    tomorrow_iso = (reference_date + timedelta(days=1)).isoformat()
    overdue, at_risk, discrepancy_reported, on_track = [], [], [], []

    for d in deliveries:
        status = d["status"]
        if status in ("Delivered", "Cancelled"):
            continue
        exp = d["expected_date"]
        if exp < ref_iso:
            overdue.append({**d, "classification": "Overdue"})
        elif status == "Discrepancy Reported":
            discrepancy_reported.append({**d, "classification": "Discrepancy Reported"})
        elif status in ("Delayed", "At Risk") or (
            exp <= tomorrow_iso and status in ("Pending", "In Transit") and not d.get("arrival_confirmed")
        ):
            at_risk.append({**d, "classification": "At Risk"})
        else:
            on_track.append({**d, "classification": "On Track"})

    return {
        "reference_date": ref_iso,
        "overdue": overdue,
        "at_risk": at_risk,
        "discrepancy_reported": discrepancy_reported,
        "on_track": on_track,
    }


def calc_high_return_products(
    reference_date: date,
    products: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
) -> dict[str, Any]:
    """FR-008 (Activity 08): Weighted store_avg_return_rate + >=5 units guard + CL-09 attribution."""
    p_start = (reference_date - timedelta(days=14)).isoformat()
    p_end = (reference_date - timedelta(days=1)).isoformat()
    window_txs = [t for t in transactions if p_start <= t["tx_date"] <= p_end]
    if not window_txs:
        return {
            "period_start": p_start,
            "period_end": p_end,
            "data_complete": False,
            "disclosure": "POS sales/returns data missing; cannot calculate return rates.",
            "flagged": [],
            "low_volume_observations": [],
        }

    sold: dict[str, int] = defaultdict(int)
    returned: dict[str, int] = defaultdict(int)
    unattributed_returns = 0
    for t in window_txs:
        pid = t.get("product_id")
        if t["tx_type"] == "purchase" and pid:
            sold[pid] += int(t["quantity"])
        elif t["tx_type"] == "return":
            if pid:
                returned[pid] += int(t["quantity"])
            else:
                unattributed_returns += int(t["quantity"])

    total_sold = sum(sold.values())
    total_returned = sum(returned.values())
    store_avg = (total_returned / total_sold) if total_sold > 0 else None

    prod_names = {p["product_id"]: p["name"] for p in products}
    flagged, low_vol = [], []
    for pid, u_sold in sorted(sold.items()):
        u_ret = returned.get(pid, 0)
        rate = u_ret / u_sold if u_sold > 0 else 0.0
        entry = {
            "product_id": pid,
            "name": prod_names.get(pid, pid),
            "units_sold": u_sold,
            "returned_units": u_ret,
            "return_rate_pct": round(rate * 100, 2),
        }
        if u_sold < 5:
            if u_ret > 0:
                low_vol.append(entry)
        elif store_avg is not None and (rate > 0.10 or rate > 2 * store_avg):
            flagged.append(entry)

    return {
        "period_start": p_start,
        "period_end": p_end,
        "store_avg_return_rate_pct": round(store_avg * 100, 2) if store_avg is not None else None,
        "flagged": flagged,
        "low_volume_observations": low_vol,
        "unattributed_return_units": unattributed_returns,
        "data_complete": unattributed_returns == 0 and total_sold > 0,
    }


def calc_understaffed_shifts(
    reference_date: date,
    shifts: list[dict[str, Any]],
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """FR-009 (Activity 09): Default [ref, ref+6] inclusive, confirmed_available < required_coverage (CL-14)."""
    w_start = start_date or reference_date.isoformat()
    w_end = end_date or (reference_date + timedelta(days=6)).isoformat()
    understaffed = []
    incomplete = []
    for s in shifts:
        if not (w_start <= s["shift_date"] <= w_end):
            continue
        req = s.get("required_coverage")
        assigns = s.get("assignments", [])
        if req is None or not assigns:
            incomplete.append({"shift_id": s["shift_id"], "shift_date": s["shift_date"], "reason": "Missing required_coverage or roster assignments"})
            continue
        planned = sum(1 for a in assigns if a["availability_status"] == "confirmed_available")
        if planned < int(req):
            understaffed.append({
                "shift_id": s["shift_id"],
                "shift_date": s["shift_date"],
                "shift_window": s["shift_window"],
                "planned_staff_count": planned,
                "required_coverage": int(req),
                "shortfall": int(req) - planned,
            })
    return {
        "window_start": w_start,
        "window_end": w_end,
        "understaffed_shifts": understaffed,
        "incomplete_shifts": incomplete,
        "data_complete": len(incomplete) == 0,
    }


def calc_daily_priorities(
    reference_date: date,
    tasks: list[dict[str, Any]],
    deliveries_result: dict[str, Any],
    low_stock_result: dict[str, Any],
    shifts_result: dict[str, Any],
) -> dict[str, Any]:
    """FR-010 (Activity 10): P1/P2/P3 deterministic tiers + Severity -> DueDate -> RefID sort + deduplication (CL-04)."""
    ref_iso = reference_date.isoformat()
    items: list[dict[str, Any]] = []
    seen_refs: set[str] = set()

    def _add(tier: str, ref_id: str, title: str, severity: str | None, due_date: str | None, source: str) -> None:
        if ref_id in seen_refs:
            return
        seen_refs.add(ref_id)
        items.append({
            "tier": tier,
            "reference_id": ref_id,
            "title": title,
            "severity": severity,
            "due_date": due_date,
            "source": source,
            "missing_metadata": severity is None or due_date is None,
        })

    # P1: Safety incidents, overdue Critical/High tasks, overdue Critical/High deliveries
    for t in tasks:
        if t["record_type"] == "safety_incident":
            _add("P1", t["task_id"], t["title"], t.get("priority"), t.get("due_date"), "safety_incident")
        elif t.get("due_date") and t["due_date"] < ref_iso and t.get("priority") in ("Critical", "High"):
            _add("P1", t["task_id"], t["title"], t.get("priority"), t.get("due_date"), "overdue_task")
    for d in deliveries_result["overdue"]:
        if d.get("severity") in ("Critical", "High"):
            _add("P1", d["delivery_id"], f"Overdue delivery {d['delivery_id']} ({d['supplier_name']})", d.get("severity"), d.get("expected_date"), "overdue_delivery")

    # P2: OOS/below-reorder, today's understaffed shifts, At Risk deliveries, open customer complaints
    for p in low_stock_result["out_of_stock"]:
        _add("P2", p["product_id"], f"Out of stock: {p['name']}", "High", None, "out_of_stock")
    for p in low_stock_result["below_reorder_level"]:
        _add("P2", p["product_id"], f"Low stock: {p['name']} ({p['available_qty']}/{p['reorder_level']})", "Medium", None, "below_reorder")
    for s in shifts_result["understaffed_shifts"]:
        if s["shift_date"] == ref_iso:
            _add("P2", s["shift_id"], f"Understaffed today {s['shift_window']} (short {s['shortfall']})", "High", s["shift_date"], "understaffed_today")
    for d in deliveries_result["at_risk"]:
        _add("P2", d["delivery_id"], f"At-risk delivery {d['delivery_id']} ({d['status']})", d.get("severity"), d.get("expected_date"), "at_risk_delivery")
    for t in tasks:
        if t["record_type"] == "customer_complaint":
            _add("P2", t["task_id"], t["title"], t.get("priority"), t.get("due_date"), "customer_complaint")

    # P3: Remaining open/overdue tasks & Discrepancy Reported / remaining deliveries
    for t in tasks:
        _add("P3", t["task_id"], t["title"], t.get("priority"), t.get("due_date"), t["record_type"])
    for d in deliveries_result["discrepancy_reported"]:
        _add("P3", d["delivery_id"], f"Delivery discrepancy reported: {d['delivery_id']}", d.get("severity"), d.get("expected_date"), "delivery_discrepancy")

    def _sort_key(item: dict[str, Any]) -> tuple[int, int, str, int, str, str]:
        tier_ord = {"P1": 1, "P2": 2, "P3": 3}[item["tier"]]
        sev = item["severity"]
        sev_missing = 1 if sev is None else 0
        sev_ord = SEVERITY_RANK.get(sev, 99) if sev is not None else 99
        dd = item["due_date"]
        dd_missing = 1 if dd is None else 0
        dd_overdue_first = 0 if (dd is not None and dd < ref_iso) else 1
        return (tier_ord, sev_missing, sev_ord, dd_missing, f"{dd_overdue_first}_{dd or '9999-99-99'}", item["reference_id"])

    sorted_items = sorted(items, key=_sort_key)
    return {
        "reference_date": ref_iso,
        "prioritized_items": sorted_items,
        "p1_count": sum(1 for i in sorted_items if i["tier"] == "P1"),
        "p2_count": sum(1 for i in sorted_items if i["tier"] == "P2"),
        "p3_count": sum(1 for i in sorted_items if i["tier"] == "P3"),
    }
