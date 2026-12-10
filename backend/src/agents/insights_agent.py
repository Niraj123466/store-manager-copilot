"""Read-only Insights Agent handling Activities 01-10 (FR-001..FR-010, FR-032, FR-055, FR-056)."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from typing import Any

from agents.llm_client import DeterministicFallbackLLMClient, LLMClient
from models.routing import ResponseLanguage
from observability import StageTimer, bind_trace_fields, log_event, record_stage_timing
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
_SAFE_CODE_ID_RE = re.compile(
    r"\b(?:P[123]|(?:SKU|DEL|TSK|STF|TX|ACT|REQ|SHF|NOTIF|NTF|EVT)-(?:\d+|[A-F0-9]{8,}))\b"
)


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
            target_date = params.get("start_date")
            data = self._toolkit.get_sales_vs_target(target_date=target_date)
            label = "Yesterday" if not target_date else "Sales"
            summary = (
                f"{label} ({data['date']}): Net Sales = {data['net_sales']} "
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
            bot_p = data["bottom_products"][0]["name"] if data["bottom_products"] else "N/A"
            top_c = data["top_categories"][0]["category"] if data["top_categories"] else "N/A"
            bot_c = data["bottom_categories"][0]["category"] if data["bottom_categories"] else "N/A"
            summary = (
                f"Rankings ({data['period_start']} to {data['period_end']} by {data['metric']}): "
                f"top product = {top_p}, worst product = {bot_p}; "
                f"top category = {top_c}, worst category = {bot_c}."
            )
        elif activity == "ACT-04":
            data = self._toolkit.get_pos_basket_metrics(
                start_date=params.get("start_date"), end_date=params.get("end_date")
            )
            summary = f"POS Basket ({data['period_start']} to {data['period_end']}): {data['purchase_transaction_count']} purchases, Gross Sales = {data['gross_sales']}, Avg Basket = {data['average_basket_value']}."
        elif activity == "ACT-05":
            data = self._toolkit.get_low_stock_products()
            oos_list = ", ".join(f"{p['name']} ({p['product_id']}: {p['available_qty']})" for p in data["out_of_stock"][:5])
            low_list = ", ".join(
                f"{p['name']} ({p['product_id']}: {p['available_qty']}/{p['reorder_level']})"
                for p in data["below_reorder_level"][:5]
            )
            parts = [
                f"Stock alerts: {len(data['out_of_stock'])} out of stock, {len(data['below_reorder_level'])} below reorder level."
            ]
            if oos_list:
                parts.append(f"- Out of stock: {oos_list}")
            if low_list:
                parts.append(f"- Below reorder level: {low_list}")
            summary = "\n".join(parts)
        elif activity == "ACT-06":
            data = self._toolkit.get_overstocked_and_slow_moving()
            summary = f"Overstocked ({len(data['overstocked'])}) & slow-moving ({len(data['slow_moving'])}). Criteria: {data.get('criteria', data.get('disclosure'))}"
        elif activity == "ACT-07":
            data = self._toolkit.get_delivery_risks()
            parts = [
                f"Deliveries: {len(data['overdue'])} overdue, {len(data['at_risk'])} at risk, {len(data['discrepancy_reported'])} discrepancy reported."
            ]
            if data["overdue"]:
                parts.append("- Overdue: " + ", ".join(f"{d['delivery_id']} ({d['supplier_name']}, {d['expected_date']})" for d in data["overdue"][:5]))
            if data["at_risk"]:
                parts.append("- At risk: " + ", ".join(f"{d['delivery_id']} ({d['supplier_name']}, {d['expected_date']})" for d in data["at_risk"][:5]))
            summary = "\n".join(parts)
        elif activity == "ACT-08":
            data = self._toolkit.get_high_return_products()
            summary = f"High-return exceptions: {len(data['flagged'])} flagged (store avg {data.get('store_avg_return_rate_pct')}%)."
        elif activity == "ACT-09":
            data = self._toolkit.get_understaffed_shifts(
                start_date=params.get("start_date"), end_date=params.get("end_date")
            )
            parts = [f"Shifts ({data['window_start']} to {data['window_end']}): {len(data['understaffed_shifts'])} understaffed."]
            for s in data["understaffed_shifts"][:5]:
                parts.append(
                    f"- {s['shift_date']} ({s['shift_window']}): {s['planned_staff_count']}/{s['required_coverage']} staff (short {s['shortfall']})"
                )
            summary = "\n".join(parts)
        elif activity == "ACT-10":
            data = self._toolkit.get_daily_priorities()
            parts = [f"Daily priorities ({data['reference_date']}): P1={data['p1_count']}, P2={data['p2_count']}, P3={data['p3_count']}."]
            for item in data["prioritized_items"][:5]:
                parts.append(f"- [{item['tier']}] {item['reference_id']}: {item['title']}")
            summary = "\n".join(parts)
        else:
            raise ValueError(f"Unsupported insight activity: {activity}")
        return summary, data

    _SYSTEM_PROMPT = (
        "You are a helpful retail Store Manager Copilot. Rephrase the verified store metrics into "
        "clear, simple, natural human language tailored to the manager's question, using short "
        "Markdown bullet points (- item) on separate lines. Preserve every [[NUM_k]] placeholder "
        "token verbatim and keep comparison direction, trends, rankings, and conclusions unchanged. "
        "Do not add any new numbers."
    )

    @staticmethod
    def _build_phrasing_prompt(response_language: ResponseLanguage, user_message: str | None = None) -> str:
        lang_label = _LANGUAGE_LABELS.get(response_language, "English")
        prompt = f"{InsightsAgent._SYSTEM_PROMPT} Target response language: {lang_label}."
        if user_message:
            safe_q = user_message.replace("\n", " ")[:300]
            prompt += f" Manager question context: {safe_q}"
        return prompt

    def handle(
        self,
        activity: str,
        params: dict[str, Any] | None = None,
        *,
        response_language: ResponseLanguage = ResponseLanguage.EN,
        user_message: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        tool_timer = StageTimer()
        summary, data = self._compute_insight(activity, params)
        record_stage_timing("insight_tool_ms", tool_timer.elapsed_ms)
        bind_trace_fields(activity_id=activity, response_language=response_language.value)
        if isinstance(self._llm, DeterministicFallbackLLMClient):
            return summary, data
        templated, expected_tokens = protect_numeric_tokens(summary)
        try:
            raw_reply = self._llm.generate_text(
                self._build_phrasing_prompt(response_language, user_message=user_message),
                templated,
            )
            verified = verify_and_reinsert(raw_reply, expected_tokens)
            if verified is None:
                bind_trace_fields(placeholder_guard_ok=False)
                log_event(
                    logger,
                    logging.WARNING,
                    "insights.placeholder_guard_failed",
                    f"Placeholder verification failed for {activity}; falling back to deterministic summary",
                    activity_id=activity,
                    response_language=response_language.value,
                )
                return summary, data
            bind_trace_fields(placeholder_guard_ok=True)
            return verified, data
        except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (AUD-03)
            log_event(
                logger,
                logging.WARNING,
                "insights.generate_failed",
                f"LLM generate_text failed ({type(exc).__name__}); falling back to deterministic summary",
                activity_id=activity,
                error_type=type(exc).__name__,
            )
            return summary, data

    def handle_stream(
        self,
        activity: str,
        params: dict[str, Any] | None = None,
        *,
        response_language: ResponseLanguage = ResponseLanguage.EN,
        user_message: str | None = None,
    ) -> tuple[Iterator[str], dict[str, Any]]:
        tool_timer = StageTimer()
        summary, data = self._compute_insight(activity, params)
        record_stage_timing("insight_tool_ms", tool_timer.elapsed_ms)
        bind_trace_fields(activity_id=activity, response_language=response_language.value)
        if isinstance(self._llm, DeterministicFallbackLLMClient):
            return self._llm.generate_text_stream(self._SYSTEM_PROMPT, summary), data

        templated, expected_tokens = protect_numeric_tokens(summary)

        def _safe_stream() -> Iterator[str]:
            try:
                chunks = [
                    c
                    for c in self._llm.generate_text_stream(
                        self._build_phrasing_prompt(response_language, user_message=user_message),
                        templated,
                    )
                    if c
                ]
                verified = verify_and_reinsert("".join(chunks), expected_tokens) if chunks else None
                if verified is None:
                    bind_trace_fields(placeholder_guard_ok=False)
                    log_event(
                        logger,
                        logging.WARNING,
                        "insights.placeholder_guard_failed",
                        f"Placeholder verification failed for {activity} stream; falling back to deterministic summary",
                        activity_id=activity,
                        response_language=response_language.value,
                    )
                    final_text = summary
                else:
                    bind_trace_fields(placeholder_guard_ok=True)
                    final_text = verified
            except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (AUD-03)
                log_event(
                    logger,
                    logging.WARNING,
                    "insights.generate_stream_failed",
                    f"LLM generate_text_stream failed ({type(exc).__name__}); falling back to deterministic summary",
                    activity_id=activity,
                    error_type=type(exc).__name__,
                )
                final_text = summary
            parts = final_text.split(" ")
            for i, part in enumerate(parts):
                yield part if i == len(parts) - 1 else f"{part} "

        return _safe_stream(), data

