"""LLM adapter for Google Gemini API with deterministic offline/test fallback (DEC-02, NFR-001)."""

from __future__ import annotations

import os
from typing import Protocol


class LLMClient(Protocol):
    """Minimal text-generation interface for explanation/summarization."""

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        """Generate natural-language explanation from verified deterministic data."""
        ...


class DeterministicFallbackLLMClient:
    """Offline/test LLM double that never invents numbers and returns clean summaries."""

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return user_prompt


class GeminiLLMClient:
    """Google Gemini API client reading GEMINI_API_KEY strictly from environment (NFR-001)."""

    def __init__(self, api_key: str | None = None, model: str = "gemini-2.5-flash") -> None:
        self._api_key = api_key or os.getenv("GEMINI_API_KEY") or ""
        self._model = model
        self._client = None
        if self._api_key:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        if self._client is None:
            return user_prompt
        response = self._client.models.generate_content(
            model=self._model,
            contents=f"{system_prompt}\n\n{user_prompt}",
        )
        return response.text or user_prompt

