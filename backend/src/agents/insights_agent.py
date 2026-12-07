"""Read-only Insights Agent handling Activities 01-10 (FR-001..FR-010, FR-032, FR-055, FR-056)."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from typing import Any

from agents.llm_client import DeterministicFallbackLLMClient, LLMClient
from models.routing import ResponseLanguage
from tools.insights_tools import InsightsToolkit

logger = logging.getLogger(__name__)

_LANGUAGE_LABELS: dict[ResponseLanguage, str] = {
    ResponseLanguage.EN: "English",
    ResponseLanguage.HI: "Hindi",
    ResponseLanguage.MR: "Marathi",
    ResponseLanguage.EN_HI: "mixed English and Hindi (Hinglish)",
    ResponseLanguage.EN_MR: "mixed English and Marathi",
}

_NUMERIC_OR_DATE_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b"
    r"|(?<![A-Za-z0-9_.])[+-]?\d+(?:\.\d+)?(?:%|kg|g|ml|l|pk|ct|bags|x|d)?(?![A-Za-z0-9_]|\.\d)",
    re.IGNORECASE,
)
_PLACEHOLDER_TOKEN_RE = re.compile(r"\[\[NUM_(\d+)\]\]")
_MALFORMED_PLACEHOLDER_RE = re.compile(r"\[\[NUM|NUM_\d*\]\]?")
_SAFE_CODE_ID_RE = re.compile(r"\b(?:P[123]|(?:SKU|DEL|TSK|STF|TX|ACT|REQ|SHF|NOTIF|EVT)-\d+)\b")


def protect_numeric_tokens(summary: str) -> tuple[str, list[str]]:
    """Replace deterministic dates and numeric facts with ordered [[NUM_k]] placeholders."""
    tokens: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        idx = len(tokens)
        tokens.append(match.group(0))
        return f"[[NUM_{idx}]]"

    templated = _NUMERIC_OR_DATE_RE.sub(_replace, summary)
    return templated, tokens


def verify_and_reinsert(phrased: str, expected_tokens: list[str]) -> str | None:
    """Validate exact placeholders & reject unexpected digits before deterministic reinsertion."""
    if not phrased or not phrased.strip():
        return None
    found = [int(m.group(1)) for m in _PLACEHOLDER_TOKEN_RE.finditer(phrased)]
    if sorted(found) != list(range(len(expected_tokens))):
        return None

    stripped = _PLACEHOLDER_TOKEN_RE.sub("<TOK>", phrased)
    if _MALFORMED_PLACEHOLDER_RE.search(stripped):
        return None
    stripped_no_ids = _SAFE_CODE_ID_RE.sub("", stripped)
    if re.search(r"\d", stripped_no_ids):
        return None

    return _PLACEHOLDER_TOKEN_RE.sub(lambda m: expected_tokens[int(m.group(1))], phrased)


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
        "Translate or phrase only the template labels in the requested language while preserving "
        "every [[NUM_k]] placeholder token verbatim and keeping comparison direction, trends, "
        "rankings, and conclusions unchanged. Do not add any new numbers. "
        "Use short Markdown bullet points (- item) on separate lines when listing multiple metrics."
    )

    @staticmethod
    def _build_phrasing_prompt(response_language: ResponseLanguage) -> str:
        lang_label = _LANGUAGE_LABELS.get(response_language, "English")
        return f"{InsightsAgent._SYSTEM_PROMPT} Target response language: {lang_label}."

    def handle(
        self,
        activity: str,
        params: dict[str, Any] | None = None,
        *,
        response_language: ResponseLanguage = ResponseLanguage.EN,
    ) -> tuple[str, dict[str, Any]]:
        summary, data = self._compute_insight(activity, params)
        if isinstance(self._llm, DeterministicFallbackLLMClient):
            return summary, data
        templated, expected_tokens = protect_numeric_tokens(summary)
        try:
            raw_reply = self._llm.generate_text(self._build_phrasing_prompt(response_language), templated)
            verified = verify_and_reinsert(raw_reply, expected_tokens)
            if verified is None:
                logger.warning("Placeholder verification failed for %s; falling back to deterministic summary", activity)
                return summary, data
            return verified, data
        except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (AUD-03)
            logger.warning("LLM generate_text failed (%s); falling back to deterministic summary", type(exc).__name__)
            return summary, data

    def handle_stream(
        self,
        activity: str,
        params: dict[str, Any] | None = None,
        *,
        response_language: ResponseLanguage = ResponseLanguage.EN,
    ) -> tuple[Iterator[str], dict[str, Any]]:
        summary, data = self._compute_insight(activity, params)
        if isinstance(self._llm, DeterministicFallbackLLMClient):
            return self._llm.generate_text_stream(self._SYSTEM_PROMPT, summary), data

        templated, expected_tokens = protect_numeric_tokens(summary)

        def _safe_stream() -> Iterator[str]:
            try:
                chunks = [
                    c
                    for c in self._llm.generate_text_stream(
                        self._build_phrasing_prompt(response_language), templated
                    )
                    if c
                ]
                verified = verify_and_reinsert("".join(chunks), expected_tokens) if chunks else None
                final_text = verified if verified is not None else summary
            except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (AUD-03)
                logger.warning(
                    "LLM generate_text_stream failed (%s); falling back to deterministic summary",
                    type(exc).__name__,
                )
                final_text = summary
            parts = final_text.split(" ")
            for i, part in enumerate(parts):
                yield part if i == len(parts) - 1 else f"{part} "

        return _safe_stream(), data

