"""Provider clients, tested against fake SDK transports (no network, no keys)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from pydantic import BaseModel, Field

from app.agents import schemas as agent_schemas
from app.agents.schemas import ResearchPlan, SynthesizedAnswer
from app.core.config import Settings
from app.llm.anthropic_client import AnthropicLLMClient
from app.llm.base import (
    LLMConfigurationError,
    LLMOutputError,
    LLMRefusalError,
    LLMTransientError,
    LLMUsage,
)
from app.llm.factory import build_llm_client, resolve_model
from app.llm.openai_client import OpenAILLMClient
from app.llm.schema import strict_json_schema

ANSWER = {"answer_markdown": "Revenue grew 18% [1].", "key_points": [{"statement": "Growth [1]", "refs": [1]}],
          "confidence": "high", "limitations": [], "follow_up_questions": []}


def _walk(node: Any) -> list[dict]:
    found = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for v in node.values():
            found += _walk(v)
    elif isinstance(node, list):
        for v in node:
            found += _walk(v)
    return found


@pytest.mark.parametrize("model", [ResearchPlan, SynthesizedAnswer])
def test_strict_schema_requires_all_fields_and_forbids_extras(model) -> None:  # type: ignore[no-untyped-def]
    schema = strict_json_schema(model)
    objects = _walk(schema)
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    for node in _nodes(schema):
        assert "default" not in node and "title" not in node


def _nodes(node: Any) -> list[dict]:
    """Every subschema, skipping the name level of properties/$defs (field names are not keywords)."""
    found = []
    if isinstance(node, dict):
        found.append(node)
        for key, value in node.items():
            if key in ("properties", "$defs") and isinstance(value, dict):
                for sub in value.values():
                    found += _nodes(sub)
            else:
                found += _nodes(value)
    elif isinstance(node, list):
        for value in node:
            found += _nodes(value)
    return found


def _agent_models() -> list[type[BaseModel]]:
    return [obj for obj in vars(agent_schemas).values()
            if isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel
            and obj.__module__ == agent_schemas.__name__]


def _resolve(schema: dict, node: dict) -> dict:
    ref = node.get("$ref")
    return schema["$defs"][ref.rsplit("/", 1)[-1]] if ref else node


@pytest.mark.parametrize("model", _agent_models(), ids=lambda m: m.__name__)
def test_strict_schema_keeps_every_field(model) -> None:  # type: ignore[no-untyped-def]
    """Fields named like JSON Schema keywords (title, format, pattern...) must not be dropped:
    in strict mode the provider could then never return them and Pydantic validation would fail."""
    original, strict = model.model_json_schema(), strict_json_schema(model)
    assert set(strict["properties"]) == set(original.get("properties", {}))
    for name, sub in original.get("$defs", {}).items():
        assert set(strict["$defs"][name]["properties"]) == set(sub.get("properties", {}))


def test_strict_schema_keeps_keyword_named_fields() -> None:
    class Inner(BaseModel):
        format: str
        pattern: str = Field(default="x", min_length=1)

    class Outer(BaseModel):
        title: str = Field(title="Title", max_length=80)
        default: int = 0
        inner: Inner

    schema = strict_json_schema(Outer)
    assert schema["required"] == ["title", "default", "inner"]
    assert schema["properties"]["title"] == {"type": "string"}
    inner = _resolve(schema, schema["properties"]["inner"])
    assert inner["required"] == ["format", "pattern"]
    assert inner["properties"]["pattern"] == {"type": "string"}
    Outer.model_validate({"title": "t", "default": 1, "inner": {"format": "f", "pattern": "p"}})


class _FakeAnthropicMessages:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response, self.error, self.calls = response, error, []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def _anthropic_response(text: str, stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(stop_reason=stop_reason, stop_details=None,
                           usage=SimpleNamespace(input_tokens=120, output_tokens=45),
                           content=[SimpleNamespace(type="thinking", thinking=""),
                                    SimpleNamespace(type="text", text=text)])


def _anthropic_client(messages: _FakeAnthropicMessages, model: str = "claude-opus-5-5",
                      fallback: bool = True) -> tuple[AnthropicLLMClient, Any]:
    fake = SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))
    return AnthropicLLMClient(api_key="x", model=model, client=fake, refusal_fallback=fallback), fake


def test_anthropic_structured_output_request_and_parse() -> None:
    messages = _FakeAnthropicMessages(_anthropic_response(json.dumps(ANSWER)))
    client, _ = _anthropic_client(messages)
    usage = LLMUsage()
    result = client.generate_json(system="sys", prompt="p", schema=SynthesizedAnswer, purpose="answer", usage=usage)
    assert result.confidence == "high"
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["output_config"]["effort"] == "medium"
    assert "temperature" not in call  # sampling params are rejected by current models
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert usage.input_tokens == 120 and usage.output_tokens == 45 and usage.calls == 1
    assert usage.by_purpose["answer"]["calls"] == 1


def test_anthropic_fallback_not_sent_for_unsupported_models() -> None:
    messages = _FakeAnthropicMessages(_anthropic_response(json.dumps(ANSWER)))
    client, _ = _anthropic_client(messages, model="claude-haiku-5-5")
    client.generate_json(system="s", prompt="p", schema=SynthesizedAnswer, purpose="x", usage=LLMUsage())
    assert "fallbacks" not in messages.calls[0]


@pytest.mark.parametrize(("stop_reason", "error"), [("refusal", LLMRefusalError), ("max_tokens", LLMOutputError)])
def test_anthropic_stop_reasons(stop_reason, error) -> None:  # type: ignore[no-untyped-def]
    client, _ = _anthropic_client(_FakeAnthropicMessages(_anthropic_response("{}", stop_reason)))
    with pytest.raises(error):
        client.generate_json(system="s", prompt="p", schema=SynthesizedAnswer, purpose="x", usage=LLMUsage())


def test_anthropic_invalid_json_is_output_error() -> None:
    client, _ = _anthropic_client(_FakeAnthropicMessages(_anthropic_response('{"answer_markdown": 1}')))
    with pytest.raises(LLMOutputError):
        client.generate_json(system="s", prompt="p", schema=SynthesizedAnswer, purpose="x", usage=LLMUsage())


def _http_response(status: int) -> httpx2.Response:
    return httpx2.Response(status, request=httpx2.Request("POST", "https://api.example.test/v1/messages"))


@pytest.mark.parametrize(("exc", "expected"), [
    (anthropic.RateLimitError("slow down", response=_http_response(429), body=None), LLMTransientError),
    (anthropic.InternalServerError("boom", response=_http_response(500), body=None), LLMTransientError),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x.test")), LLMTransientError),
    (anthropic.AuthenticationError("bad key", response=_http_response(401), body=None), LLMConfigurationError),
    (anthropic.NotFoundError("no model", response=_http_response(404), body=None), LLMConfigurationError),
])
def test_anthropic_error_mapping(exc, expected) -> None:  # type: ignore[no-untyped-def]
    client, _ = _anthropic_client(_FakeAnthropicMessages(error=exc))
    with pytest.raises(expected):
        client.generate_json(system="s", prompt="p", schema=SynthesizedAnswer, purpose="x", usage=LLMUsage())


class _FakeOpenAICompletions:
    def __init__(self, content: str | None = None, finish: str = "stop", refusal: str | None = None,
                 error: Exception | None = None) -> None:
        self.content, self.finish, self.refusal, self.error, self.calls = content, finish, refusal, error, []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        message = SimpleNamespace(content=self.content, refusal=self.refusal)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=self.finish)],
                               usage=SimpleNamespace(prompt_tokens=50, completion_tokens=20))


def _openai(completions: _FakeOpenAICompletions) -> OpenAILLMClient:
    return OpenAILLMClient(api_key="x", model="gpt-test",
                           client=SimpleNamespace(chat=SimpleNamespace(completions=completions)))


def test_openai_structured_output() -> None:
    completions = _FakeOpenAICompletions(json.dumps(ANSWER))
    usage = LLMUsage()
    result = _openai(completions).generate_json(system="s", prompt="p", schema=SynthesizedAnswer, purpose="a",
                                                usage=usage)
    assert result.key_points[0].refs == [1]
    fmt = completions.calls[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert completions.calls[0]["messages"][0]["role"] == "system"
    assert usage.input_tokens == 50


def test_openai_refusal_truncation_and_errors() -> None:
    with pytest.raises(LLMRefusalError):
        _openai(_FakeOpenAICompletions(None, refusal="no")).generate_json(
            system="s", prompt="p", schema=SynthesizedAnswer, purpose="a", usage=LLMUsage())
    with pytest.raises(LLMOutputError):
        _openai(_FakeOpenAICompletions("{", finish="length")).generate_json(
            system="s", prompt="p", schema=SynthesizedAnswer, purpose="a", usage=LLMUsage())
    err = openai.RateLimitError("slow", response=_http_response(429), body=None)
    with pytest.raises(LLMTransientError):
        _openai(_FakeOpenAICompletions(error=err)).generate_json(
            system="s", prompt="p", schema=SynthesizedAnswer, purpose="a", usage=LLMUsage())


def test_model_resolution_only_allows_configured_providers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    demo = Settings(app_env="test", data_dir=tmp_path)
    assert resolve_model(demo, "anthropic", "claude-opus-5-5") == ("demo", "extractive-demo")
    configured = Settings(app_env="test", data_dir=tmp_path, llm_provider="anthropic", anthropic_api_key="k")
    assert resolve_model(configured, None, None) == ("anthropic", "claude-opus-5-5")
    assert resolve_model(configured, "anthropic", "claude-haiku-5-5") == ("anthropic", "claude-haiku-5-5")
    assert resolve_model(configured, "anthropic", "made-up-model") == ("anthropic", "claude-opus-5-5")
    assert build_llm_client(demo, "demo", "extractive-demo") is None
    with pytest.raises(LLMConfigurationError):
        build_llm_client(demo, "anthropic", "claude-opus-5-5")


def test_production_settings_require_secrets(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(app_env="production", data_dir=tmp_path)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        Settings(app_env="production", data_dir=tmp_path, secret_key="x" * 40, llm_provider="anthropic")
    ok = Settings(app_env="production", data_dir=tmp_path, secret_key="x" * 40)
    assert ok.llm_provider == "demo"
