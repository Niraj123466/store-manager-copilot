"""LLM adapter for Google Gemini API with deterministic offline/test fallback (DEC-02, NFR-001)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Protocol


class LLMClient(Protocol):
    """Minimal text-generation interface for explanation/summarization."""

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        """Generate natural-language explanation from verified deterministic data."""
        ...

    def generate_text_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        """Stream natural-language explanation chunks from verified deterministic data."""
        ...


class DeterministicFallbackLLMClient:
    """Offline/test LLM double that never invents numbers and returns clean summaries."""

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return user_prompt

    def generate_text_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        parts = user_prompt.split(" ")
        for i, part in enumerate(parts):
            yield part if i == len(parts) - 1 else f"{part} "


class GeminiLLMClient:
    """Google Gemini API client reading GEMINI_API_KEY strictly from environment (NFR-001)."""

    def __init__(self, api_key: str | None = None, model: str = "gemini-3.5-flash-lite") -> None:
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

