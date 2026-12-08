"""Anthropic Claude client using native structured outputs (``output_config.format``)."""

from __future__ import annotations

import json
import logging
from typing import Any

import anthropic
from pydantic import ValidationError

from app.llm.base import (
    LLMConfigurationError,
    LLMError,
    LLMOutputError,
    LLMRefusalError,
    LLMTransientError,
    LLMUsage,
    T,
)
from app.llm.schema import strict_json_schema

logger = logging.getLogger(__name__)

# Models that accept the server-side refusal fallback (``fallbacks: "default"``).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicLLMClient:
    provider = "anthropic"

    def __init__(self, *, api_key: str, model: str, effort: str | None = "medium", max_tokens: int = 16000,
                 timeout: float = 120.0, max_retries: int = 2, refusal_fallback: bool = True,
                 client: Any | None = None) -> None:
        self.model = model
        self._effort = effort or None
        self._max_tokens = max_tokens
        self._refusal_fallback = refusal_fallback and model in _FALLBACK_MODELS
        # The SDK retries 408/409/429/5xx with backoff itself; agent-level retries sit above this.
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=max_retries)

    def generate_json(self, *, system: str, prompt: str, schema: type[T], purpose: str,
                      usage: LLMUsage, max_tokens: int | None = None) -> T:
        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": strict_json_schema(schema)}}
        if self._effort:
            output_config["effort"] = self._effort
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens or self._max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": output_config,
        }
        try:
            if self._refusal_fallback:
                response = self._client.beta.messages.create(**request, betas=[_FALLBACK_BETA], fallbacks="default")
            else:
                response = self._client.messages.create(**request)
        except (anthropic.RateLimitError, anthropic.APITimeoutError, anthropic.APIConnectionError,
                anthropic.InternalServerError) as exc:
            raise LLMTransientError(f"anthropic transient error: {type(exc).__name__}") from exc
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError) as exc:
            raise LLMConfigurationError(f"anthropic configuration error: {type(exc).__name__}") from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(f"anthropic rejected the request: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMTransientError(f"anthropic server error {exc.status_code}") from exc
            raise LLMError(f"anthropic API error {exc.status_code}") from exc

        in_tok = getattr(response.usage, "input_tokens", 0) or 0
        out_tok = getattr(response.usage, "output_tokens", 0) or 0
        usage.add(purpose, in_tok, out_tok)
        logger.info("llm_call", extra={"provider": "anthropic", "model": self.model, "purpose": purpose,
                                       "input_tokens": in_tok, "output_tokens": out_tok,
                                       "stop_reason": response.stop_reason,
                                       "request_id": getattr(response, "_request_id", None)})

        if response.stop_reason == "refusal":
            category = getattr(getattr(response, "stop_details", None), "category", None)
            raise LLMRefusalError(f"anthropic refusal (category={category})")
        if response.stop_reason == "max_tokens":
            raise LLMOutputError("anthropic output truncated at max_tokens")
        text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", None) == "text")
        return _parse(text, schema)


def _parse(text: str, schema: type[T]) -> T:
    try:
        return schema.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise LLMOutputError(f"structured output did not match {schema.__name__}: {type(exc).__name__}") from exc
