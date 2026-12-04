"""Integration tests for Activities 01-10, follow-ups, and read-only isolation (T013)."""

from __future__ import annotations

from datetime import date

import pytest

from agents.coordinator import Coordinator
from agents.insights_agent import InsightsAgent
from agents.llm_client import DeterministicFallbackLLMClient
from db.connection import get_connection
from db.seed import seed_database
from repositories.audit_and_actions import AuditRepository
from repositories.read_repos import ReadOnlyStoreRepository
from tools.insights_tools import InsightsToolkit


def _build_coordinator():
    conn = get_connection(":memory:")
    ref = date(2026, 12, 4)
    seed_database(conn, reference_date=ref)
    read_repo = ReadOnlyStoreRepository(conn)
    toolkit = InsightsToolkit(read_repo, "STORE-001", ref)
    agent = InsightsAgent(toolkit, DeterministicFallbackLLMClient())
    audit = AuditRepository(conn)
    coord = Coordinator(conn, agent, audit, "STORE-001", "MGR-001", ref.isoformat())
    return coord, conn


@pytest.mark.parametrize(
    ("test_fn", "prompt"),
    [
        ("test_act_01", "How did yesterday's sales compare with target?"),
        ("test_act_02", "How have sales changed over the last seven days?"),
        ("test_act_03", "Which products and categories sell best and worst?"),
        ("test_act_04", "What are the transaction count and average basket value?"),
        ("test_act_05", "Which products are out of stock or below reorder level?"),
        ("test_act_06", "Which products are overstocked or slow-moving?"),
        ("test_act_07", "Which deliveries are overdue or at risk?"),
        ("test_act_08", "Which products have unusually high returns?"),
        ("test_act_09", "Are any upcoming shifts understaffed?"),
        ("test_act_10", "What should I address first today?"),
    ],
)
def test_insight_activities_01_through_10(test_fn: str, prompt: str) -> None:
    coord, conn = _build_coordinator()
    before_tasks = conn.execute("SELECT COUNT(*) FROM tasks_and_tickets").fetchone()[0]
    resp = coord.handle_message("sess-1", prompt)
    after_tasks = conn.execute("SELECT COUNT(*) FROM tasks_and_tickets").fetchone()[0]
    assert resp["agent_used"] == "InsightsAgent"
    assert resp["pending_action"] is None
    assert resp["insight_data"] is not None
    assert before_tasks == after_tasks


def test_follow_up_context_resolution() -> None:
    coord, _ = _build_coordinator()
    first = coord.handle_message("sess-2", "Which products are out of stock or below reorder level?")
    assert first["pending_action"] is None
    follow = coord.handle_message("sess-2", "Which of those has the lowest stock?")
    assert "SKU-001" in follow["reply"]
    assert follow["pending_action"] is None


def test_unauthorized_store_rejected_by_read_repo() -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    repo = ReadOnlyStoreRepository(conn)
    with pytest.raises(PermissionError):
        repo.get_products_with_inventory("STORE-999")
