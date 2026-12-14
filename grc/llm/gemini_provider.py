"""Gemini models through the Google Gen AI SDK (``google-genai``). Reads GEMINI_API_KEY."""

from __future__ import annotations

from grc.config import LlmSettings
from grc.llm.base import LlmError


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: LlmSettings) -> None:
        if not settings.model:
            raise LlmError("LLM_PROVIDER=gemini needs LLM_MODEL (the Gemini model name to use)")
        try:
            from google import genai
        except ImportError as exc:
            raise LlmError("LLM_PROVIDER=gemini needs the SDK: pip install -r requirements-llm.txt") from exc
        self._client = genai.Client()
        self._model = settings.model

    def complete(self, prompt: str) -> str:
        try:
            response = self._client.models.generate_content(model=self._model, contents=prompt)
        except Exception as exc:  # the SDK raises several unrelated error types
            raise LlmError(f"Gemini API error: {exc}") from exc
        text = response.text or ""
        if not text.strip():
            raise LlmError("The model returned no text")
        return text
