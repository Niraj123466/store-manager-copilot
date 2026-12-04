"""Read-only Insights Agent handling Activities 01-10 (FR-001..FR-010, FR-032)."""

from __future__ import annotations

from typing import Any

from agents.llm_client import LLMClient
from tools.insights_tools import InsightsToolkit


class InsightsAgent:
    """Executes deterministic read-only tools and formats clear explanations."""

    def __init__(self, toolkit: InsightsToolkit, llm: LLMClient) -> None:
        self._toolkit = toolkit
        self._llm = llm

    def handle(self, activity: str, params: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
        params = params or {}
        if activity == "ACT-01":
            data = self._toolkit.get_sales_vs_target()
            summary = (
                f"Yesterday ({data['date']}): Net Sales = {data['net_sales']} "
                f"(Gross {data['gross_sales']}, Returns {data['returns']}), "
                f"Target = {data['target']}, Variance = {data['variance_amount']} ({data['variance_pct']}%)."
                if data["data_complete"]
                else data.get("disclosure", "Incomplete sales/target data.")
            )
        elif activity == "ACT-02":
            data = self._toolkit.get_sales_trend_7d()
            summary = f"7-day Net Sales ({data['period_start']} to {data['period_end']}): total={data['total_net_sales']}, trend={data['trend']}."
        elif activity == "ACT-03":
            data = self._toolkit.get_product_category_rankings(
                start_date=params.get("start_date"),
                end_date=params.get("end_date"),
                metric=params.get("metric", "net_sales"),
            )
            top_p = data["top_products"][0]["name"] if data["top_products"] else "N/A"
            summary = f"Rankings ({data['period_start']} to {data['period_end']} by {data['metric']}): top product = {top_p}."
        elif activity == "ACT-04":
            data = self._toolkit.get_pos_basket_metrics(
                start_date=params.get("start_date"), end_date=params.get("end_date")
            )
            summary = f"POS Basket ({data['period_start']} to {data['period_end']}): {data['purchase_transaction_count']} purchases, Gross Sales = {data['gross_sales']}, Avg Basket = {data['average_basket_value']}."
        elif activity == "ACT-05":
            data = self._toolkit.get_low_stock_products()
            summary = f"Stock alerts: {len(data['out_of_stock'])} out of stock, {len(data['below_reorder_level'])} below reorder level."
        elif activity == "ACT-06":
            data = self._toolkit.get_overstocked_and_slow_moving()
            summary = f"Overstocked ({len(data['overstocked'])}) & slow-moving ({len(data['slow_moving'])}). Criteria: {data.get('criteria', data.get('disclosure'))}"
        elif activity == "ACT-07":
            data = self._toolkit.get_delivery_risks()
            summary = f"Deliveries: {len(data['overdue'])} overdue, {len(data['at_risk'])} at risk, {len(data['discrepancy_reported'])} discrepancy reported."
        elif activity == "ACT-08":
            data = self._toolkit.get_high_return_products()
            summary = f"High-return exceptions: {len(data['flagged'])} flagged (store avg {data.get('store_avg_return_rate_pct')}%)."
        elif activity == "ACT-09":
            data = self._toolkit.get_understaffed_shifts(
                start_date=params.get("start_date"), end_date=params.get("end_date")
            )
            summary = f"Shifts ({data['window_start']} to {data['window_end']}): {len(data['understaffed_shifts'])} understaffed."
        elif activity == "ACT-10":
            data = self._toolkit.get_daily_priorities()
            summary = f"Daily priorities ({data['reference_date']}): P1={data['p1_count']}, P2={data['p2_count']}, P3={data['p3_count']}."
        else:
            raise ValueError(f"Unsupported insight activity: {activity}")

        reply = self._llm.generate_text(
            "Explain the following verified store metrics clearly without changing any numbers.",
            summary,
        )
        return reply, data

