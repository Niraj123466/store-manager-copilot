"""Unit tests for InsightsAgent numeric placeholder protection and 5 failure modes (T051: TS-040, TS-045)."""

from __future__ import annotations

from datetime import date

import pytest

from agents.insights_agent import InsightsAgent, protect_numeric_tokens, verify_and_reinsert
from db.connection import get_connection
from db.seed import seed_database
from models.routing import ResponseLanguage
from repositories.read_repos import ReadOnlyStoreRepository
from tools.insights_tools import InsightsToolkit


def test_protect_and_reinsert_preserves_numbers_and_dates() -> None:
    summary = "Yesterday (2026-12-03): Net Sales = 1250.0 (Gross 1300.0, Returns 50.0), Variance = 50.0 (4.17%)."
    templated, tokens = protect_numeric_tokens(summary)
    assert tokens == ["2026-12-03", "1250.0", "1300.0", "50.0", "50.0", "4.17%"]
    assert "1250.0" not in templated

    # Simulate Hindi-word-ordered template preserving all placeholders
    reordered = (
        "Kal ([[NUM_0]]) Net Sales [[NUM_1]] tha (Gross [[NUM_2]], Returns [[NUM_3]]), "
        "Variance [[NUM_4]] ([[NUM_5]])."
    )
    out = verify_and_reinsert(reordered, tokens)
    assert out is not None
    assert "1250.0" in out
    assert "4.17%" in out


@pytest.mark.parametrize(
    "bad_phrased",
    [
        # (a) Missing placeholder [[NUM_1]]
        "Kal ([[NUM_0]]) Net Sales missing.",
        # (b) Duplicated placeholder [[NUM_0]] twice
        "Kal ([[NUM_0]] [[NUM_0]]) Net Sales [[NUM_1]].",
        # (c) Altered / malformed placeholder token
        "Kal ([[NUM_0]]) Net Sales [[NUM_X]].",
        # (d) Unexpected extra placeholder [[NUM_2]]
        "Kal ([[NUM_0]]) Net Sales [[NUM_1]] extra [[NUM_2]].",
        # (e) Unsupported extra numerical literal injected by LLM
        "Kal ([[NUM_0]]) Net Sales [[NUM_1]] target 9999.",
    ],
)
def test_placeholder_guard_rejects_all_five_failure_modes(bad_phrased: str) -> None:
    tokens = ["2026-12-03", "1250.0"]
    assert verify_and_reinsert(bad_phrased, tokens) is None


def test_insights_agent_falls_back_to_deterministic_summary_on_tampered_kpi() -> None:
    conn = get_connection(":memory:")
    ref = date(2026, 12, 4)
    seed_database(conn, reference_date=ref)
    toolkit = InsightsToolkit(ReadOnlyStoreRepository(conn), "STORE-001", ref)

    class _TamperingLLM:
        def generate_text(self, system_prompt: str, user_prompt: str) -> str:
            return "Yesterday Net Sales was 999999.99!"

        def generate_text_stream(self, system_prompt: str, user_prompt: str):
            yield "Yesterday Net Sales was 999999.99!"

    agent = InsightsAgent(toolkit, _TamperingLLM())
    expected_summary, _ = agent._compute_insight("ACT-01", {})
    reply, _ = agent.handle("ACT-01", {}, response_language=ResponseLanguage.HI)
    assert reply == expected_summary

    stream_chunks, _ = agent.handle_stream("ACT-01", {}, response_language=ResponseLanguage.HI)
    assert "".join(stream_chunks).strip() == expected_summary.strip()


def test_safe_ntf_notification_ids_allowed_while_numbers_rejected() -> None:
    tokens = ["2026-12-03"]
    ok = verify_and_reinsert("Notification NTF-1234ABCD sent on [[NUM_0]].", tokens)
    assert ok == "Notification NTF-1234ABCD sent on 2026-12-03."
    bad = verify_and_reinsert("Notification NTF-1234ABCD sent on [[NUM_0]] with 9999.", tokens)
    assert bad is None
