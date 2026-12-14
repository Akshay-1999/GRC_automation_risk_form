"""LLM providers, chosen by LLM_PROVIDER.

Interface: ``get_provider(settings.llm).complete(prompt) -> str``.
To add a provider, write a class with ``name`` and ``complete(prompt)`` that takes
LlmSettings in its constructor, and register it in PROVIDERS. Each provider imports
its SDK only when it is chosen, so only that SDK needs to be installed.
"""

from __future__ import annotations

from importlib import import_module

from grc.config import LlmSettings
from grc.llm.base import LlmError, LlmProvider

__all__ = ["LlmError", "LlmProvider", "PROVIDERS", "get_provider"]

# name -> "module:Class", imported on demand
PROVIDERS: dict[str, str] = {
    "anthropic": "grc.llm.anthropic_provider:AnthropicProvider",
    "openai": "grc.llm.openai_provider:OpenAIProvider",
    "gemini": "grc.llm.gemini_provider:GeminiProvider",
    "cli": "grc.llm.cli_provider:CliProvider",
}


def get_provider(settings: LlmSettings) -> LlmProvider:
    if not settings.provider:
        raise LlmError(f"Set LLM_PROVIDER in .env to one of: {', '.join(PROVIDERS)}")
    target = PROVIDERS.get(settings.provider)
    if target is None:
        raise LlmError(f"Unknown LLM_PROVIDER '{settings.provider}'. Available: {', '.join(PROVIDERS)}")
    module_name, class_name = target.split(":")
    return getattr(import_module(module_name), class_name)(settings)
