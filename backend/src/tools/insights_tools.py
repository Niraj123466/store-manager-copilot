"""Strictly read-only Insights tools for InsightsAgent (FR-032, FR-038, CL-06, CL-08)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from calculators import insights as calc
from config import TRUSTED_STORE_ID
from repositories.read_repos import ReadOnlyStoreRepository


class InsightsToolkit:
    """Read-only tool suite; store_id and reference_date are injected server-side."""

    def __init__(self, repo: ReadOnlyStoreRepository, store_id: str, reference_date: date) -> None:
        if store_id != TRUSTED_STORE_ID:
            raise PermissionError(f"Unauthorized store_id: {store_id!r}")
        self._repo = repo
        self._store_id = store_id
        self._ref = reference_date

    def get_sales_vs_target(self, target_date: str | None = None) -> dict[str, Any]:
        q_date = target_date or (self._ref - timedelta(days=1)).isoformat()
        txs = self._repo.get_pos_transactions(self._store_id, q_date, q_date)
        targets = self._repo.get_sales_targets(self._store_id, q_date, q_date)
        return calc.calc_sales_vs_target(self._ref, txs, targets, target_date=q_date)

    def get_sales_trend_7d(self) -> dict[str, Any]:
        start = (self._ref - timedelta(days=7)).isoformat()
        end = (self._ref - timedelta(days=1)).isoformat()
        txs = self._repo.get_pos_transactions(self._store_id, start, end)
        return calc.calc_sales_trend_7d(self._ref, txs)

    def get_product_category_rankings(
        self, start_date: str | None = None, end_date: str | None = None, metric: str = "net_sales", include_inactive: bool = False
    ) -> dict[str, Any]:
        p_start = start_date or (self._ref - timedelta(days=7)).isoformat()
        p_end = end_date or (self._ref - timedelta(days=1)).isoformat()
        txs = self._repo.get_pos_transactions(self._store_id, p_start, p_end)
        prods = self._repo.get_products_with_inventory(self._store_id, include_inactive=include_inactive)
        return calc.calc_product_category_rankings(self._ref, prods, txs, p_start, p_end, metric=metric)

    def get_pos_basket_metrics(self, start_date: str | None = None, end_date: str | None = None) -> dict[str, Any]:
        p_start = start_date or (self._ref - timedelta(days=7)).isoformat()
        p_end = end_date or (self._ref - timedelta(days=1)).isoformat()
        txs = self._repo.get_pos_transactions(self._store_id, p_start, p_end)
        return calc.calc_pos_basket_metrics(self._ref, txs, p_start, p_end)

    def get_low_stock_products(self) -> dict[str, Any]:
        prods = self._repo.get_products_with_inventory(self._store_id)
        return calc.calc_low_stock_products(prods)

    def get_overstocked_and_slow_moving(self) -> dict[str, Any]:
        p_start = (self._ref - timedelta(days=14)).isoformat()
        p_end = (self._ref - timedelta(days=1)).isoformat()
        txs = self._repo.get_pos_transactions(self._store_id, p_start, p_end)
        prods = self._repo.get_products_with_inventory(self._store_id)
        return calc.calc_overstocked_and_slow_moving(self._ref, prods, txs)

    def get_delivery_risks(self) -> dict[str, Any]:
        deliveries = self._repo.get_expected_deliveries(self._store_id)
        return calc.calc_delivery_risks(self._ref, deliveries)

    def get_high_return_products(self) -> dict[str, Any]:
        p_start = (self._ref - timedelta(days=14)).isoformat()
        p_end = (self._ref - timedelta(days=1)).isoformat()
        txs = self._repo.get_pos_transactions(self._store_id, p_start, p_end)
        prods = self._repo.get_products_with_inventory(self._store_id)
        return calc.calc_high_return_products(self._ref, prods, txs)

    def get_understaffed_shifts(
        self, start_date: str | None = None, end_date: str | None = None
    ) -> dict[str, Any]:
        w_start = start_date or self._ref.isoformat()
        w_end = end_date or (self._ref + timedelta(days=6)).isoformat()
        shifts = self._repo.get_shifts_with_assignments(self._store_id, w_start, w_end)
        return calc.calc_understaffed_shifts(self._ref, shifts, w_start, w_end)

    def get_daily_priorities(self) -> dict[str, Any]:
        tasks = self._repo.get_open_tasks(self._store_id)
        deliveries = self.get_delivery_risks()
        low_stock = self.get_low_stock_products()
        shifts = self.get_understaffed_shifts()
        return calc.calc_daily_priorities(self._ref, tasks, deliveries, low_stock, shifts)

