"""Offline mocked routing evaluation suite (NFR-005, NFR-006, SC-009a, TS-048).

NOTE: Mocked structured classifications validate pipeline routing, schema strictness,
entity resolution, and security boundaries offline. They do NOT prove live Gemini
multilingual or paraphrase accuracy (tested separately via run_live_eval.py).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from api.main import create_app
from config import Settings
from db.connection import get_connection
from models.routing import ActivityId, IntentClassification, IntentType, ResponseLanguage

DATASET_PATH = Path(__file__).with_name("routing_eval_dataset.json")


class _EvalMockLLM:
    def __init__(self) -> None:
        self.next_classification: IntentClassification | None = None

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return user_prompt

    def generate_text_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        yield user_prompt

    def classify_intent(
        self, *, system_prompt: str, user_context_payload: str, timeout_seconds: float | None = None
    ) -> IntentClassification | None:
        return self.next_classification


def test_eval_dataset_completeness_and_offline_pipeline_accuracy() -> None:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = dataset["cases"]

    # Verify dataset covers all 30 activities, all 5 intents, and all 5 response languages
    covered_activities = {c["expected_activity"] for c in cases if c["expected_activity"]}
    expected_all_30 = {f"ACT-{i:02d}" for i in range(1, 31)}
    assert covered_activities == expected_all_30
    assert {c["expected_intent"] for c in cases} == {it.value for it in IntentType}
    assert {c["expected_language"] for c in cases} == {lang.value for lang in ResponseLanguage}

    mock_llm = _EvalMockLLM()
    conn = get_connection(":memory:")
    app = create_app(settings=Settings(db_path=":memory:"), db_conn=conn, llm_client=mock_llm)  # type: ignore[arg-type]
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    confusion_count = 0
    latencies_ms: list[float] = []

    for case in cases:
        intent = IntentType(case["expected_intent"])
        act_val = case["expected_activity"]
        lang = ResponseLanguage(case["expected_language"])
        cls = IntentClassification(
            intent_type=intent,
            activity_id=ActivityId(act_val) if act_val else None,
            extracted_params=case.get("mock_params") if act_val else None,
            clarification_question=case.get("mock_clarification"),
            response_language=lang,
        )
        mock_llm.next_classification = cls

        t0 = time.perf_counter()
        resp = client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": f"eval-{case['id']}", "message": case["message"]},
        )
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        assert resp.status_code == 200, case["id"]
        body = resp.json()

        assert body["agent_used"] == case["expected_agent"], f"{case['id']} wrong agent"
        if intent == IntentType.INSIGHT:
            if body["pending_action"] is not None:
                confusion_count += 1
            assert body["insight_data"] is not None, case["id"]
        elif intent == IntentType.EXECUTION:
            pa = body["pending_action"]
            if pa is None:
                confusion_count += 1
            assert pa is not None, f"{case['id']} failed resolution: {body['reply']}"
            assert pa["action_type"] == case["expected_action_type"], case["id"]
            assert pa["status"] == "pending"
        else:
            assert body["pending_action"] is None, case["id"]

    assert confusion_count == 0
    assert max(latencies_ms) < 1000.0

