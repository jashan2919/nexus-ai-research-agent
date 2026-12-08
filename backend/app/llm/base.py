"""Provider-neutral LLM client interface and error taxonomy."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Base class. ``user_message`` is safe to show to end users (no provider internals)."""

    user_message = "The language model request failed"

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        if user_message:
            self.user_message = user_message


class LLMTransientError(LLMError):
    """Retryable: rate limits, timeouts, connection errors, provider 5xx."""

    user_message = "The language model provider is temporarily unavailable"


class LLMConfigurationError(LLMError):
    user_message = "The language model is not configured correctly (check API key and model name)"


class LLMRefusalError(LLMError):
    user_message = "The model declined to answer this request"


class LLMOutputError(LLMError):
    """The model returned output that did not match the requested schema."""

    user_message = "The model returned an invalid structured response"


@dataclass
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    by_purpose: dict[str, dict[str, int]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, purpose: str, input_tokens: int, output_tokens: int) -> None:
        with self._lock:
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens
            self.calls += 1
            bucket = self.by_purpose.setdefault(purpose, {"input_tokens": 0, "output_tokens": 0, "calls": 0})
            bucket["input_tokens"] += input_tokens
            bucket["output_tokens"] += output_tokens
            bucket["calls"] += 1

    def as_dict(self) -> dict[str, object]:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens, "calls": self.calls,
                "by_purpose": self.by_purpose}


class LLMClient(Protocol):
    provider: str
    model: str

    def generate_json(self, *, system: str, prompt: str, schema: type[T], purpose: str,
                      usage: LLMUsage, max_tokens: int | None = None) -> T:
        """Return a schema-validated object. Raises an ``LLMError`` subclass on failure."""
        ...
