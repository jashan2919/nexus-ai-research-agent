"""Construct the configured LLM client. Returns ``None`` for demo (extractive) mode."""

from __future__ import annotations

from app.core.config import Settings
from app.llm.base import LLMClient, LLMConfigurationError


def resolve_model(settings: Settings, provider: str | None, model: str | None) -> tuple[str, str]:
    """Validate a user's provider/model choice against what the server has configured."""
    available = settings.available_models()
    chosen_provider = provider if provider in available else settings.llm_provider
    if chosen_provider not in available:
        chosen_provider = "demo"
    models = available[chosen_provider]
    chosen_model = model if model in models else settings.default_model_for(chosen_provider)
    if chosen_model not in models:
        chosen_model = models[0]
    return chosen_provider, chosen_model


def build_llm_client(settings: Settings, provider: str, model: str) -> LLMClient | None:
    if provider == "demo":
        return None
    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise LLMConfigurationError("ANTHROPIC_API_KEY is not configured")
        from app.llm.anthropic_client import AnthropicLLMClient

        return AnthropicLLMClient(
            api_key=settings.anthropic_api_key.get_secret_value(), model=model, effort=settings.anthropic_effort,
            max_tokens=settings.llm_max_output_tokens, timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries, refusal_fallback=settings.anthropic_refusal_fallback,
        )
    if provider == "openai":
        if not settings.openai_api_key:
            raise LLMConfigurationError("OPENAI_API_KEY is not configured")
        from app.llm.openai_client import OpenAILLMClient

        return OpenAILLMClient(api_key=settings.openai_api_key.get_secret_value(), model=model,
                               max_tokens=settings.llm_max_output_tokens, timeout=settings.llm_timeout_seconds,
                               max_retries=settings.llm_max_retries)
    raise LLMConfigurationError(f"Unknown LLM provider '{provider}'")
