"""Read-only Insights Agent handling Activities 01-10 (FR-001..FR-010, FR-032)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from agents.llm_client import LLMClient
from tools.insights_tools import InsightsToolkit

logger = logging.getLogger(__name__)


class InsightsAgent:
    """Executes deterministic read-only tools and formats clear explanations."""

    def __init__(self, toolkit: InsightsToolkit, llm: LLMClient) -> None:
        self._toolkit = toolkit
        self._llm = llm

    def _compute_insight(self, activity: str, params: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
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
        return summary, data

    _SYSTEM_PROMPT = (
        "Explain the following verified store metrics clearly without changing any numbers. "
        "Use short Markdown bullet points (- item) on separate lines when listing multiple metrics."
    )

    def handle(self, activity: str, params: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
        summary, data = self._compute_insight(activity, params)
        try:
            reply = self._llm.generate_text(self._SYSTEM_PROMPT, summary)
        except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (AUD-03)
            logger.warning("LLM generate_text failed (%s); falling back to deterministic summary", type(exc).__name__)
            reply = summary
        return reply, data

    def handle_stream(
        self, activity: str, params: dict[str, Any] | None = None
    ) -> tuple[Iterator[str], dict[str, Any]]:
        summary, data = self._compute_insight(activity, params)

        def _safe_stream() -> Iterator[str]:
            emitted = False
            try:
                for chunk in self._llm.generate_text_stream(self._SYSTEM_PROMPT, summary):
                    if chunk:
                        emitted = True
                        yield chunk
            except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (AUD-03)
                logger.warning(
                    "LLM generate_text_stream failed (%s); falling back to deterministic summary",
                    type(exc).__name__,
                )
                yield summary if not emitted else f"\n\n{summary}"
                return
            if not emitted:
                yield summary

        return _safe_stream(), data

