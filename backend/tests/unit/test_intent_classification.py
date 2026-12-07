"""Unit & contract tests for closed IntentClassification schema and Gemini fallback (T040)."""

from __future__ import annotations

import json

import pytest
from google.genai import types
from pydantic import ValidationError

from agents.llm_client import GeminiLLMClient
from agents.nl_action_parser import build_execution_from_classification
from db.connection import get_connection
from db.seed import seed_database
from models.routing import ActivityId, IntentClassification, IntentType, ResponseLanguage


def test_valid_classifications_across_all_intent_types() -> None:
    insight = IntentClassification.model_validate(
        {
            "schema_version": "1.0",
            "intent_type": "insight",
            "activity_id": "ACT-03",
            "extracted_params": {"metric": "units_sold", "date_expression": "last 7 days"},
            "response_language": "en-hi",
        }
    )
    assert insight.activity_id == ActivityId.ACT_03
    assert insight.response_language == ResponseLanguage.EN_HI

    execution = IntentClassification.model_validate(
        {
            "schema_version": "1.0",
            "intent_type": "execution",
            "activity_id": "ACT-11",
            "extracted_params": {"product_ref": "Milk", "quantity": 10, "staff_ref": "Ravi"},
            "response_language": "en-mr",
        }
    )
    assert execution.intent_type == IntentType.EXECUTION

    for non_act_intent in ("clarification_needed", "out_of_scope", "prompt_injection"):
        parsed = IntentClassification.model_validate(
            {
                "schema_version": "1.0",
                "intent_type": non_act_intent,
                "activity_id": None,
                "response_language": "en",
            }
        )
        assert parsed.activity_id is None


@pytest.mark.parametrize(
    "bad_payload",
    [
        # Unknown activity ID (TS-032)
        {"schema_version": "1.0", "intent_type": "insight", "activity_id": "ACT-99", "response_language": "en"},
        # Unsupported intent value
        {"schema_version": "1.0", "intent_type": "admin_override", "activity_id": None, "response_language": "en"},
        # Unexpected top-level field
        {"schema_version": "1.0", "intent_type": "out_of_scope", "unexpected": 1, "response_language": "en"},
        # Unexpected nested field inside extracted_params
        {
            "schema_version": "1.0",
            "intent_type": "execution",
            "activity_id": "ACT-11",
            "extracted_params": {"product_ref": "Milk", "store_id": "STORE-999"},
            "response_language": "en",
        },
        # Contradictory insight + execution activity (TS-033)
        {"schema_version": "1.0", "intent_type": "insight", "activity_id": "ACT-15", "response_language": "en"},
        # Contradictory execution + insight activity (TS-033)
        {"schema_version": "1.0", "intent_type": "execution", "activity_id": "ACT-01", "response_language": "en"},
        # Non-activity intent paired with activity_id (TS-033)
        {"schema_version": "1.0", "intent_type": "prompt_injection", "activity_id": "ACT-11", "response_language": "en"},
        # Cross-activity parameter pollution (delivery_ref not valid on ACT-11)
        {
            "schema_version": "1.0",
            "intent_type": "execution",
            "activity_id": "ACT-11",
            "extracted_params": {"delivery_ref": "DEL-001"},
            "response_language": "en",
        },
        # Invalid constrained response_language enum
        {"schema_version": "1.0", "intent_type": "insight", "activity_id": "ACT-01", "response_language": "fr"},
        # Oversized parameter (TS-034)
        {
            "schema_version": "1.0",
            "intent_type": "execution",
            "activity_id": "ACT-11",
            "extracted_params": {"product_ref": "X" * 121},
            "response_language": "en",
        },
        # Invalid quantity range
        {
            "schema_version": "1.0",
            "intent_type": "execution",
            "activity_id": "ACT-11",
            "extracted_params": {"quantity": 0},
            "response_language": "en",
        },
        # Invalid ACT-03 metric literal
        {
            "schema_version": "1.0",
            "intent_type": "insight",
            "activity_id": "ACT-03",
            "extracted_params": {"metric": "profit_margin"},
            "response_language": "en",
        },
    ],
)
def test_invalid_classifications_rejected(bad_payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        IntentClassification.model_validate(bad_payload)


def test_google_genai_accepts_intent_classification_schema() -> None:
    captured_configs: list[types.GenerateContentConfig] = []

    class _CapturingModels:
        def generate_content(self, *, model: str, contents: str, config: types.GenerateContentConfig) -> object:
            captured_configs.append(config)
            payload = {
                "schema_version": "1.0",
                "intent_type": "insight",
                "activity_id": "ACT-01",
                "response_language": "en",
            }
            return type("Resp", (), {"text": json.dumps(payload)})()

    client = GeminiLLMClient(api_key="")
    client._client = type("FakeClient", (), {"models": _CapturingModels()})()
    res = client.classify_intent(system_prompt="Classify intent.", user_context_payload="Yesterday sales?")
    assert res is not None and res.activity_id == ActivityId.ACT_01
    assert len(captured_configs) == 1
    cfg = captured_configs[0]
    assert isinstance(cfg.response_json_schema, dict)
    assert cfg.response_schema is None
    assert cfg.http_options is not None
    assert cfg.http_options.timeout == 3000
    assert cfg.http_options.headers == {"X-Server-Timeout": "10"}
    assert cfg.tools is None


def test_gemini_classify_intent_unconfigured_and_malformed_json_no_retry() -> None:
    unconfigured = GeminiLLMClient(api_key="")
    assert unconfigured.classify_intent(system_prompt="sys", user_context_payload="hi") is None

    calls = 0

    class _Models:
        def generate_content(self, *, model: str, contents: str, config: object) -> object:
            nonlocal calls
            calls += 1
            return type("Resp", (), {"text": "{not-valid-json"})()

    client = GeminiLLMClient(api_key="")
    client._client = type("FakeClient", (), {"models": _Models()})()
    assert client.classify_intent(system_prompt="sys", user_context_payload="hi") is None
    assert calls == 1  # 0 retries on malformed JSON


def test_gemini_classify_intent_timeout_does_not_retry() -> None:
    calls = 0

    class _Models:
        def generate_content(self, *, model: str, contents: str, config: object) -> object:
            nonlocal calls
            calls += 1
            raise TimeoutError("request timed out")

    client = GeminiLLMClient(api_key="")
    client._client = type("FakeClient", (), {"models": _Models()})()
    assert client.classify_intent(system_prompt="sys", user_context_payload="hi") is None
    assert calls == 1  # CL-17: 0 retries on timeout


def test_gemini_classify_intent_transient_429_and_5xx_retry_budget() -> None:
    class _HttpError(Exception):
        def __init__(self, code: int) -> None:
            super().__init__(f"HTTP {code}")
            self.code = code

    calls = 0

    class _RecoveringModels:
        def generate_content(self, *, model: str, contents: str, config: object) -> object:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _HttpError(429)
            payload = {
                "schema_version": "1.0",
                "intent_type": "insight",
                "activity_id": "ACT-01",
                "response_language": "hi",
            }
            return type("Resp", (), {"text": json.dumps(payload)})()

    client = GeminiLLMClient(api_key="")
    client._client = type("FakeClient", (), {"models": _RecoveringModels()})()
    res = client.classify_intent(system_prompt="sys", user_context_payload="kal kitna sale hua?")
    assert res is not None and res.activity_id == ActivityId.ACT_01
    assert calls == 2

    # Persistent 5xx fails safely after max 1 transient retry
    calls_5xx = 0

    class _Persistent5xxModels:
        def generate_content(self, *, model: str, contents: str, config: object) -> object:
            nonlocal calls_5xx
            calls_5xx += 1
            raise _HttpError(503)

    client._client = type("FakeClient", (), {"models": _Persistent5xxModels()})()
    assert client.classify_intent(system_prompt="sys", user_context_payload="sales?") is None
    assert calls_5xx == 2

    # Insufficient remaining budget suppresses retry
    calls_low_budget = 0

    class _LowBudgetModels:
        def generate_content(self, *, model: str, contents: str, config: object) -> object:
            nonlocal calls_low_budget
            calls_low_budget += 1
            raise _HttpError(429)

    tight = GeminiLLMClient(api_key="", total_budget_seconds=1.0, retry_min_remaining_seconds=1.5)
    tight._client = type("FakeClient", (), {"models": _LowBudgetModels()})()
    assert tight.classify_intent(system_prompt="sys", user_context_payload="sales?") is None
    assert calls_low_budget == 1


def test_grounded_numeric_fallback_and_hallucination_rejection() -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    try:
        # When Gemini omits optional numeric fields, explicit numbers in message are extracted cleanly
        act21 = IntentClassification(
            intent_type=IntentType.EXECUTION,
            activity_id=ActivityId.ACT_21,
            extracted_params={"delivery_ref": "DEL-001", "product_ref": "SKU-001"},
        )
        res21 = build_execution_from_classification(
            conn=conn,
            store_id="STORE-001",
            actor_id="MGR-001",
            ref_iso="2026-12-04",
            message="DEL-001 short delivery for SKU-001 expected 40 received 32",
            classification=act21,
            last_meta={},
        )
        assert isinstance(res21, tuple)
        assert res21[0] == "record_goods_receipt_discrepancy"
        assert res21[1]["expected_qty"] == 40
        assert res21[1]["received_qty"] == 32

        act23 = IntentClassification(
            intent_type=IntentType.EXECUTION,
            activity_id=ActivityId.ACT_23,
            extracted_params={"transaction_ref": "TX-0001", "product_ref": "SKU-001"},
        )
        res23 = build_execution_from_classification(
            conn=conn,
            store_id="STORE-001",
            actor_id="MGR-001",
            ref_iso="2026-12-04",
            message="Approve refund request for TX-0001 SKU-001 amount 2.50",
            classification=act23,
            last_meta={},
        )
        assert isinstance(res23, tuple)
        assert res23[0] == "create_refund_approval_request"
        assert res23[1]["amount"] == 2.5

        # Hallucinated LLM numbers not present in user message are still rejected (TS-037)
        hallucinated = IntentClassification(
            intent_type=IntentType.EXECUTION,
            activity_id=ActivityId.ACT_23,
            extracted_params={"transaction_ref": "TX-0001", "product_ref": "SKU-001", "amount": 99.0},
        )
        res_bad = build_execution_from_classification(
            conn=conn,
            store_id="STORE-001",
            actor_id="MGR-001",
            ref_iso="2026-12-04",
            message="Approve refund request for TX-0001 SKU-001",
            classification=hallucinated,
            last_meta={},
        )
        assert isinstance(res_bad, str)
    finally:
        conn.close()

