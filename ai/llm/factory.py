"""Build the configured LLM client. Enforces the privacy rule: no external API unless explicitly allowed."""
from __future__ import annotations

from ai.llm.base import LLMClient
from backend.core.config import Settings, get_settings, is_local_url
from backend.core.errors import Forbidden, ValidationFailed


def llm_is_local(settings: Settings) -> bool:
    cfg = settings.llm
    if cfg.provider == "fake":
        return True
    return is_local_url(cfg.base_url)


def get_llm(settings: Settings | None = None) -> LLMClient:
    settings = settings or get_settings()
    cfg = settings.llm
    if not llm_is_local(settings) and not settings.app.allow_external_llm:
        raise Forbidden(
            f"The LLM endpoint {cfg.base_url} is not local. Transcripts are only sent to external APIs when "
            "MI_ALLOW_EXTERNAL_LLM=true is set explicitly.",
            code="external_llm_not_permitted",
        )
    if cfg.provider == "ollama":
        from ai.llm.ollama_client import OllamaClient

        return OllamaClient(cfg.model, cfg.base_url, temperature=cfg.temperature, num_ctx=cfg.num_ctx,
                            think=cfg.think, timeout_s=cfg.timeout_s, keep_alive=cfg.keep_alive,
                            max_retries=cfg.max_retries)
    if cfg.provider == "openai_compatible":
        from ai.llm.openai_compatible_client import OpenAICompatibleClient

        return OpenAICompatibleClient(cfg.model, cfg.base_url, cfg.api_key, temperature=cfg.temperature,
                                      timeout_s=cfg.timeout_s, max_retries=cfg.max_retries)
    if cfg.provider == "fake":
        from ai.llm.fake_client import FakeLLMClient

        return FakeLLMClient()
    raise ValidationFailed(f"Unknown LLM provider '{cfg.provider}'")
