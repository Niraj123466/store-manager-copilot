"""Foundational unit tests for config, audit redaction, and PendingAction idempotency (T011)."""

from __future__ import annotations

import json
from datetime import date, timedelta

from agents.llm_client import DeterministicFallbackLLMClient, GeminiLLMClient
from config import Settings
from db.connection import get_connection
from db.seed import seed_database
from models.domain import PendingActionStatus
from repositories.audit_and_actions import AuditRepository, PendingActionRepository


def test_settings_defaults_and_env_override(monkeypatch) -> None:
    monkeypatch.setenv("REFERENCE_DATE", "2026-12-10")
    monkeypatch.setenv("STORE_TZ", "Asia/Kolkata")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    s = Settings.from_env()
    assert s.store_id == "STORE-001"
    assert s.secondary_location_id == "WH-002"
    assert s.actor_id == "MGR-001"
    assert s.reference_date == date(2026, 12, 10)
    assert s.gemini_api_key is None
    assert s.reference_date - timedelta(days=1) == date(2026, 12, 9)


def test_audit_repository_append_only_and_redacts_secrets() -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    audit = AuditRepository(conn)
    entry = audit.log_event(
        store_id="STORE-001",
        actor_id="MGR-001",
        event_type="tool_call",
        operation="create_replenishment_task",
        inputs={"sku": "SKU-001", "gemini_api_key": "super-secret-value", "nested": {"token": "abc"}},
        outcome="success",
        action_id="ACT-001",
        reference_id="TSK-100",
    )
    payload = json.loads(entry.inputs_json)
    assert payload["gemini_api_key"] == "[REDACTED]"
    assert payload["nested"]["token"] == "[REDACTED]"
    assert payload["sku"] == "SKU-001"
    events = audit.list_events("STORE-001")
    assert len(events) == 1
    assert events[0].event_id == entry.event_id


def test_pending_action_atomic_claim_and_idempotency() -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    repo = PendingActionRepository(conn)

    # Unknown ID -> not_found
    assert repo.claim_for_execution("ACT-MISSING", "STORE-001") == ("not_found", None)

    # Create pending action
    pa = repo.create_pending(
        store_id="STORE-001",
        actor_id="MGR-001",
        action_type="create_replenishment_task",
        payload={"product_id": "SKU-001", "quantity": 10},
        preview_summary="Replenish 10x SKU-001",
    )
    assert pa.status == PendingActionStatus.PENDING

    # First claim succeeds (`pending -> approved`)
    status1, claimed = repo.claim_for_execution(pa.action_id, "STORE-001")
    assert status1 == "claimed"
    assert claimed is not None and claimed.status == PendingActionStatus.APPROVED

    # Concurrent second claim while in-flight (`approved`) is blocked
    status2, inflight = repo.claim_for_execution(pa.action_id, "STORE-001")
    assert status2 == "in_flight"
    assert inflight is not None and inflight.status == PendingActionStatus.APPROVED

    # Mark executed and verify retry returns `executed` with persisted outcome
    done = repo.mark_executed(pa.action_id, "STORE-001", "TSK-999", {"ok": True, "reference_id": "TSK-999"})
    assert done.status == PendingActionStatus.EXECUTED
    status3, executed_again = repo.claim_for_execution(pa.action_id, "STORE-001")
    assert status3 == "executed"
    assert executed_again is not None and executed_again.reference_id == "TSK-999"


def test_pending_action_reject_and_failed_terminal_states() -> None:
    conn = get_connection(":memory:")
    seed_database(conn)
    repo = PendingActionRepository(conn)

    pa1 = repo.create_pending(
        store_id="STORE-001",
        actor_id="MGR-001",
        action_type="create_disposal_request",
        payload={"product_id": "SKU-002", "quantity": 2},
        preview_summary="Dispose 2x SKU-002",
    )
    res1, rejected = repo.reject_action(pa1.action_id, "STORE-001")
    assert res1 == "rejected"
    assert rejected is not None and rejected.status == PendingActionStatus.REJECTED

    # Idempotent repeat reject
    res2, rejected_again = repo.reject_action(pa1.action_id, "STORE-001")
    assert res2 == "already_rejected"
    assert rejected_again is not None

    # Rejected action cannot be claimed for execution
    claim_status, _ = repo.claim_for_execution(pa1.action_id, "STORE-001")
    assert claim_status == "rejected"

    # Failed action cannot be rejected and returns `failed` on retry
    pa2 = repo.create_pending(
        store_id="STORE-001",
        actor_id="MGR-001",
        action_type="create_disposal_request",
        payload={"product_id": "SKU-003", "quantity": 1},
        preview_summary="Dispose 1x SKU-003",
    )
    repo.claim_for_execution(pa2.action_id, "STORE-001")
    repo.mark_failed(pa2.action_id, "STORE-001", {"ok": False, "error": "simulated failure"})
    assert repo.reject_action(pa2.action_id, "STORE-001")[0] == "conflict"
    assert repo.claim_for_execution(pa2.action_id, "STORE-001")[0] == "failed"


def test_llm_client_fallback_without_api_key() -> None:
    fallback = DeterministicFallbackLLMClient()
    assert fallback.generate_text("sys", "hello") == "hello"
    assert fallback.classify_intent(system_prompt="sys", user_context_payload="hello") is None
    gemini = GeminiLLMClient(api_key="")
    assert not gemini.is_configured
    assert gemini.generate_text("sys", "deterministic summary") == "deterministic summary"
    assert gemini.classify_intent(system_prompt="sys", user_context_payload="hello") is None


def test_gemini_client_passes_system_instruction_separately() -> None:
    captured: dict[str, object] = {}

    class _Models:
        def generate_content(self, *, model: str, contents: str, config: object) -> object:
            captured["model"] = model
            captured["contents"] = contents
            captured["config"] = config
            return type("Resp", (), {"text": "ok"})()

    class _FakeGenAIClient:
        models = _Models()

    gemini = GeminiLLMClient(api_key="")
    gemini._client = _FakeGenAIClient()
    out = gemini.generate_text("SYSTEM_RULES", "USER_METRICS")
    assert out == "ok"
    assert captured["contents"] == "USER_METRICS"
    assert getattr(captured["config"], "system_instruction", None) == "SYSTEM_RULES"


def test_rate_limit_from_env(monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "42")
    cfg = Settings.from_env()
    assert cfg.rate_limit_per_minute == 42

