"""What every LLM provider looks like to the rest of the code."""

from __future__ import annotations

from typing import Protocol


class LlmError(Exception):
    """The LLM could not be reached, refused, or returned nothing usable."""


class LlmProvider(Protocol):
    name: str

    def complete(self, prompt: str) -> str:
        """Send one prompt and return the model's text reply. Raise LlmError on failure."""
        ...
