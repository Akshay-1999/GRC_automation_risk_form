"""ChatGPT models through the OpenAI API (official ``openai`` SDK). Reads OPENAI_API_KEY."""

from __future__ import annotations

from grc.config import LlmSettings
from grc.llm.base import LlmError


class OpenAIProvider:
    name = "openai"

    def __init__(self, settings: LlmSettings) -> None:
        if not settings.model:
            raise LlmError("LLM_PROVIDER=openai needs LLM_MODEL (the OpenAI model name to use)")
        try:
            import openai
        except ImportError as exc:
            raise LlmError("LLM_PROVIDER=openai needs the SDK: pip install -r requirements-llm.txt") from exc
        self._openai = openai
        self._client = openai.OpenAI(timeout=settings.timeout_s)
        self._model = settings.model

    def complete(self, prompt: str) -> str:
        try:
            response = self._client.responses.create(model=self._model, input=prompt)
        except self._openai.OpenAIError as exc:
            raise LlmError(f"OpenAI API error: {exc}") from exc
        text = response.output_text or ""
        if not text.strip():
            raise LlmError("The model returned no text")
        return text
