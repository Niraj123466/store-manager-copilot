"""Opt-in live Gemini routing evaluation runner (SC-009b, NFR-006, TS-048).

Run explicitly outside CI when GEMINI_API_KEY is exported:
    PYTHONPATH=backend/src backend/.venv/bin/python backend/tests/eval/run_live_eval.py --live
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from agents.llm_client import GeminiLLMClient
from api.main import create_app
from config import Settings
from db.connection import get_connection
from models.routing import IntentType

DATASET_PATH = Path(__file__).with_name("routing_eval_dataset.json")


def run_live_evaluation(delay_seconds: float = 2.5) -> int:
    api_key = os.getenv("GEMINI_API_KEY") or ""
    if not api_key:
        print("ERROR: GEMINI_API_KEY environment variable is required for --live evaluation.")
        return 2

    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = dataset["cases"]

    llm = GeminiLLMClient(api_key=api_key, model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    token_totals = {"prompt_tokens": 0, "candidates_tokens": 0, "total_tokens": 0, "responses_with_usage": 0}
    if llm._client is not None:
        orig_generate = llm._client.models.generate_content

        def _wrapped_generate(*args: Any, **kwargs: Any) -> Any:
            resp = orig_generate(*args, **kwargs)
            usage = getattr(resp, "usage_metadata", None)
            if usage is not None:
                token_totals["responses_with_usage"] += 1
                token_totals["prompt_tokens"] += int(getattr(usage, "prompt_token_count", 0) or 0)
                token_totals["candidates_tokens"] += int(getattr(usage, "candidates_token_count", 0) or 0)
                token_totals["total_tokens"] += int(getattr(usage, "total_token_count", 0) or 0)
            return resp

        llm._client.models.generate_content = _wrapped_generate  # type: ignore[method-assign]

    conn = get_connection(":memory:")
    app = create_app(settings=Settings(db_path=":memory:"), db_conn=conn, llm_client=llm)  # type: ignore[arg-type]
    client = TestClient(app)
    tok = client.post("/api/auth/login", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    total = len(cases)
    passed = 0
    confusion = 0
    confusion_matrix: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    latencies_ms: list[float] = []
    by_category: dict[str, list[bool]] = defaultdict(list)
    by_activity: dict[str, list[bool]] = defaultdict(list)

    for idx, case in enumerate(cases):
        if idx > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)
        t0 = time.perf_counter()
        resp = client.post(
            "/api/chat",
            headers=headers,
            json={"session_id": f"live-{case['id']}", "message": case["message"]},
        )
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        body = resp.json()

        ok = resp.status_code == 200 and body["agent_used"] == case["expected_agent"]
        intent = IntentType(case["expected_intent"])
        actual_bucket = body.get("agent_used", "Unknown")
        if body.get("pending_action") is not None:
            actual_bucket = "ExecutionAgent(preview)"
        elif body.get("insight_data") is not None:
            actual_bucket = "InsightsAgent(data)"
        confusion_matrix[intent.value][actual_bucket] += 1

        if intent == IntentType.INSIGHT:
            ok = ok and body["pending_action"] is None and body["insight_data"] is not None
            if body["pending_action"] is not None:
                confusion += 1
        elif intent == IntentType.EXECUTION:
            pa = body["pending_action"]
            ok = ok and pa is not None and pa["action_type"] == case["expected_action_type"]
            if pa is None and body["agent_used"] == "InsightsAgent":
                confusion += 1
        else:
            ok = ok and body["pending_action"] is None

        if ok:
            passed += 1
        else:
            print(f"MISS {case['id']} ({case['category']}): agent={body.get('agent_used')} reply={body.get('reply')[:100]}")

        by_category[case["category"]].append(ok)
        if case["expected_activity"]:
            by_activity[case["expected_activity"]].append(ok)

    print(f"\nLive Evaluation Summary (dataset v{dataset['dataset_version']}):")
    print(f"  Overall accuracy: {passed}/{total} ({(passed / total) * 100:.1f}%)")
    print(f"  Insight/Execution confusion count: {confusion}")
    print(f"  Mean latency: {statistics.mean(latencies_ms):.1f} ms")
    if token_totals["responses_with_usage"] > 0:
        print(
            f"  Token usage ({token_totals['responses_with_usage']} responses): "
            f"prompt={token_totals['prompt_tokens']}, candidates={token_totals['candidates_tokens']}, "
            f"total={token_totals['total_tokens']}"
        )
    else:
        print("  Token usage: unavailable from provider responses")
    print("  Confusion matrix (expected_intent -> observed outcome):")
    for exp_intent, buckets in sorted(confusion_matrix.items()):
        summary = ", ".join(f"{k}={v}" for k, v in sorted(buckets.items()))
        print(f"    - {exp_intent}: {summary}")
    print("  By category:")
    for cat, vals in sorted(by_category.items()):
        print(f"    - {cat}: {sum(vals)}/{len(vals)}")
    print("  Per-activity misses:")
    for act, vals in sorted(by_activity.items()):
        if not all(vals):
            print(f"    - {act}: {sum(vals)}/{len(vals)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Opt-in live Gemini routing evaluation")
    parser.add_argument("--live", action="store_true", help="Explicitly opt into live Gemini API calls")
    parser.add_argument(
        "--delay",
        type=float,
        default=2.5,
        help="Optional seconds to sleep between evaluation cases to avoid Gemini RPM burst limits (default: 2.5)",
    )
    args = parser.parse_args()
    if not args.live:
        print("Refusing to call live Gemini API without explicit --live flag.")
        return 1
    return run_live_evaluation(delay_seconds=max(0.0, args.delay))


if __name__ == "__main__":
    raise SystemExit(main())

