"""LLM adapter for Google Gemini API with deterministic offline/test fallback (DEC-02, DEC-08, NFR-001)."""

from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Iterator
from typing import Protocol

from config import (
    CLASSIFICATION_ATTEMPT_TIMEOUT_SECONDS,
    CLASSIFICATION_MAX_TRANSIENT_RETRIES,
    CLASSIFICATION_RETRY_MIN_REMAINING_SECONDS,
    CLASSIFICATION_TOTAL_BUDGET_SECONDS,
)
from models.routing import IntentClassification

logger = logging.getLogger(__name__)
_INTENT_CLASSIFICATION_JSON_SCHEMA = IntentClassification.model_json_schema()


def _extract_status_code(exc: Exception) -> int | None:
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    return None


def _is_timeout_error(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    name = type(exc).__name__.lower()
    if "timeout" in name:
        return True
    code = _extract_status_code(exc)
    if code in (408, 504):
        return True
    return "timed out" in str(exc).lower() or "timeout" in str(exc).lower()


def _is_transient_retryable_error(exc: Exception) -> bool:
    code = _extract_status_code(exc)
    return code == 429 or (code is not None and 500 <= code <= 599 and code != 504)


class LLMClient(Protocol):
    """Minimal text-generation and structured intent-classification interface."""

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        """Generate natural-language explanation from verified deterministic data."""
        ...

    def generate_text_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        """Stream natural-language explanation chunks from verified deterministic data."""
        ...

    def classify_intent(
        self,
        *,
        system_prompt: str,
        user_context_payload: str,
        timeout_seconds: float | None = None,
    ) -> IntentClassification | None:
        """Return validated IntentClassification candidate or None on fallback."""
        ...


class DeterministicFallbackLLMClient:
    """Offline/test LLM double that never invents numbers and returns clean summaries."""

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return user_prompt

    def generate_text_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        parts = user_prompt.split(" ")
        for i, part in enumerate(parts):
            yield part if i == len(parts) - 1 else f"{part} "

    def classify_intent(
        self,
        *,
        system_prompt: str,
        user_context_payload: str,
        timeout_seconds: float | None = None,
    ) -> IntentClassification | None:
        return None


class GeminiLLMClient:
    """Google Gemini API client reading GEMINI_API_KEY strictly from environment (NFR-001)."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gemini-3.5-flash-lite",
        total_budget_seconds: float = CLASSIFICATION_TOTAL_BUDGET_SECONDS,
        attempt_timeout_seconds: float = CLASSIFICATION_ATTEMPT_TIMEOUT_SECONDS,
        retry_min_remaining_seconds: float = CLASSIFICATION_RETRY_MIN_REMAINING_SECONDS,
        max_transient_retries: int = CLASSIFICATION_MAX_TRANSIENT_RETRIES,
    ) -> None:
        self._api_key = api_key or os.getenv("GEMINI_API_KEY") or ""
        self._model = model
        self._total_budget_seconds = max(0.1, float(total_budget_seconds))
        self._attempt_timeout_seconds = max(0.1, float(attempt_timeout_seconds))
        self._retry_min_remaining_seconds = max(0.0, float(retry_min_remaining_seconds))
        self._max_transient_retries = max(0, int(max_transient_retries))
        self._client = None
        if self._api_key:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def classify_intent(
        self,
        *,
        system_prompt: str,
        user_context_payload: str,
        timeout_seconds: float | None = None,
    ) -> IntentClassification | None:
        """Classify user intent with closed schema and bounded CL-17 timeout/retry budget."""
        if self._client is None:
            return None
        from google.genai import types

        total_budget = (
            min(self._total_budget_seconds, max(0.1, float(timeout_seconds)))
            if timeout_seconds is not None
            else self._total_budget_seconds
        )
        deadline = time.monotonic() + total_budget
        max_attempts = 1 + self._max_transient_retries

        for attempt in range(max_attempts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if attempt > 0 and remaining < self._retry_min_remaining_seconds:
                return None
            effective_timeout = min(self._attempt_timeout_seconds, remaining)
            timeout_ms = max(1, int(effective_timeout * 1000))
            server_timeout_seconds = str(max(10, math.ceil(effective_timeout)))
            config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_json_schema=_INTENT_CLASSIFICATION_JSON_SCHEMA,
                temperature=0.0,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                http_options=types.HttpOptions(
                    timeout=timeout_ms,
                    headers={"X-Server-Timeout": server_timeout_seconds},
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            try:
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=user_context_payload,
                    config=config,
                )
                raw_text = getattr(response, "text", None)
                if isinstance(raw_text, str) and raw_text.strip():
                    return IntentClassification.model_validate_json(raw_text)
                parsed = getattr(response, "parsed", None)
                if parsed is not None:
                    return IntentClassification.model_validate(parsed)
                return None
            except Exception as exc:  # noqa: BLE001 - fail-safe deterministic fallback (FR-044)
                if _is_timeout_error(exc):
                    logger.warning("Gemini classify_intent timed out; falling back to deterministic routing")
                    return None
                if _is_transient_retryable_error(exc) and attempt + 1 < max_attempts:
                    logger.warning("Gemini classify_intent transient error (%s); checking retry budget", _extract_status_code(exc))
                    continue
                logger.warning("Gemini classify_intent failed (%s); falling back to deterministic routing", type(exc).__name__)
                return None
        return None

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        if self._client is None:
            return user_prompt
        from google.genai import types

        response = self._client.models.generate_content(
            model=self._model,
            contents=user_prompt,
            config=types.GenerateContentConfig(system_instruction=system_prompt),
        )
        return response.text or user_prompt

    def generate_text_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        if self._client is None:
            yield user_prompt
            return
        from google.genai import types

        emitted = False
        for chunk in self._client.models.generate_content_stream(
            model=self._model,
            contents=user_prompt,
            config=types.GenerateContentConfig(system_instruction=system_prompt),
        ):
            text = getattr(chunk, "text", None)
            if text:
                emitted = True
                yield text
        if not emitted:
            yield user_prompt

