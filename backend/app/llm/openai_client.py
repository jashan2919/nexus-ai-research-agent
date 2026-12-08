"""OpenAI client using strict JSON-schema structured outputs."""

from __future__ import annotations

import json
import logging
from typing import Any

import openai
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


class OpenAILLMClient:
    provider = "openai"

    def __init__(self, *, api_key: str, model: str, max_tokens: int = 16000, timeout: float = 120.0,
                 max_retries: int = 2, client: Any | None = None) -> None:
        self.model = model
        self._max_tokens = max_tokens
        self._client = client or openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=max_retries)

    def generate_json(self, *, system: str, prompt: str, schema: type[T], purpose: str,
                      usage: LLMUsage, max_tokens: int | None = None) -> T:
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                response_format={"type": "json_schema", "json_schema": {
                    "name": schema.__name__, "schema": strict_json_schema(schema), "strict": True}},
                max_completion_tokens=max_tokens or self._max_tokens,
            )
        except (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError,
                openai.InternalServerError) as exc:
            raise LLMTransientError(f"openai transient error: {type(exc).__name__}") from exc
        except (openai.AuthenticationError, openai.PermissionDeniedError, openai.NotFoundError) as exc:
            raise LLMConfigurationError(f"openai configuration error: {type(exc).__name__}") from exc
        except openai.BadRequestError as exc:
            raise LLMError(f"openai rejected the request: {exc.message}") from exc
        except openai.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMTransientError(f"openai server error {exc.status_code}") from exc
            raise LLMError(f"openai API error {exc.status_code}") from exc

        in_tok = getattr(response.usage, "prompt_tokens", 0) or 0
        out_tok = getattr(response.usage, "completion_tokens", 0) or 0
        usage.add(purpose, in_tok, out_tok)
        choice = response.choices[0]
        logger.info("llm_call", extra={"provider": "openai", "model": self.model, "purpose": purpose,
                                       "input_tokens": in_tok, "output_tokens": out_tok,
                                       "finish_reason": choice.finish_reason})
        if getattr(choice.message, "refusal", None):
            raise LLMRefusalError("openai refusal")
        if choice.finish_reason == "length":
            raise LLMOutputError("openai output truncated")
        try:
            return schema.model_validate(json.loads(choice.message.content or ""))
        except (json.JSONDecodeError, ValidationError) as exc:
            raise LLMOutputError(f"structured output did not match {schema.__name__}") from exc
