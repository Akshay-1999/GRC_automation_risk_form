"""Claude through the Anthropic API (official ``anthropic`` SDK).

Credentials are resolved by the SDK: ANTHROPIC_API_KEY, or an ``ant auth login`` profile.
"""

from __future__ import annotations

from grc.config import LlmSettings
from grc.llm.base import LlmError

DEFAULT_MODEL = "claude-opus-5-5"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: LlmSettings) -> None:
        try:
            import anthropic
        except ImportError as exc:
            raise LlmError("LLM_PROVIDER=anthropic needs the SDK: pip install -r requirements-llm.txt") from exc
        self._anthropic = anthropic
        self._client = anthropic.Anthropic(timeout=settings.timeout_s)
        self._model = settings.model or DEFAULT_MODEL
        self._effort = settings.effort or "high"

    def complete(self, prompt: str) -> str:
        anthropic = self._anthropic
        try:
            response = self._client.beta.messages.create(
                model=self._model,
                max_tokens=16000,
                output_config={"effort": self._effort},
                # If the model declines, the API retries on a fallback model in the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.AuthenticationError as exc:
            raise LlmError("Anthropic rejected the credentials: set ANTHROPIC_API_KEY or run `ant auth login`") from exc
        except anthropic.RateLimitError as exc:
            raise LlmError(f"Anthropic rate limit reached: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise LlmError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LlmError(f"Could not reach the Anthropic API: {exc}") from exc

        if response.stop_reason == "refusal":
            raise LlmError("The model declined the request")
        if response.stop_reason == "max_tokens":
            raise LlmError("The model's reply was cut off (max_tokens reached)")
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text.strip():
            raise LlmError("The model returned no text")
        return text
