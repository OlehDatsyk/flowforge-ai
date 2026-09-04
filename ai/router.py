"""
FlowForge AI - Multi-provider AI router with cost-aware fallback.

"Automatic" mode tries providers in the configured PRIMARY / FALLBACK /
SECONDARY_FALLBACK order, moving to the next provider only when the
current one actually fails (missing key, invalid key, rate limit, quota,
timeout, network failure, malformed response, provider outage). A single
explicitly-selected provider is never silently substituted -- fallback
only applies in "automatic" mode, and the number of providers tried is
capped by MAX_AI_RETRIES so a broken account can't rack up unnecessary
calls to every configured vendor.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ai.anthropic_provider import AnthropicProvider
from ai.base import AIProvider, AIProviderError, AIResult
from ai.gemini_provider import GeminiProvider
from ai.openai_provider import OpenAIProvider
from config import settings

PROVIDER_ALIASES = {
    "openai": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "gemini": "gemini",
    "google": "gemini",
}

_providers: dict[str, AIProvider] = {
    "openai": OpenAIProvider(),
    "anthropic": AnthropicProvider(),
    "gemini": GeminiProvider(),
}


@dataclass
class AICallOutcome:
    result: AIResult | None
    provider_configured: str
    provider_used: str | None
    fallback_used: bool
    success: bool
    error: str | None = None
    duration_ms: int = 0
    attempts: list[dict[str, Any]] = field(default_factory=list)


def get_provider(name: str) -> AIProvider:
    key = PROVIDER_ALIASES.get(name.lower(), name.lower())
    if key not in _providers:
        raise AIProviderError("UNKNOWN_PROVIDER", f"Unknown AI provider '{name}'.", retryable=False)
    return _providers[key]


def list_providers() -> list[dict[str, Any]]:
    return [
        {"id": key, "name": key.title(), "configured": p.is_configured()}
        for key, p in _providers.items()
    ]


def _fallback_chain() -> list[str]:
    order = [settings.PRIMARY_AI_PROVIDER, settings.FALLBACK_AI_PROVIDER, settings.SECONDARY_FALLBACK_AI_PROVIDER]
    resolved = []
    for name in order:
        try:
            key = PROVIDER_ALIASES.get(name.lower(), name.lower())
        except AttributeError:
            continue
        if key in _providers and key not in resolved:
            resolved.append(key)
    for key in _providers:
        if key not in resolved:
            resolved.append(key)
    return resolved


async def call(
    *,
    provider: str = "automatic",
    system: str,
    prompt: str,
    temperature: float = 0.3,
    max_tokens: int = 800,
    structured_schema: dict[str, Any] | None = None,
) -> AICallOutcome:
    start = time.monotonic()

    if provider == "automatic":
        chain = _fallback_chain()
        max_attempts = min(len(chain), settings.MAX_AI_RETRIES + 1)
        chain = chain[:max_attempts]
    else:
        chain = [PROVIDER_ALIASES.get(provider.lower(), provider.lower())]

    if not any(_providers.get(p) and _providers[p].is_configured() for p in chain):
        return AICallOutcome(
            result=None,
            provider_configured=provider,
            provider_used=None,
            fallback_used=False,
            success=False,
            error="No AI provider configured.",
            duration_ms=int((time.monotonic() - start) * 1000),
        )

    attempts: list[dict[str, Any]] = []
    for idx, name in enumerate(chain):
        p = _providers.get(name)
        if p is None:
            continue
        if not p.is_configured():
            attempts.append({"provider": name, "error": "No API key configured."})
            continue
        try:
            if structured_schema is not None:
                result = await p.generate_structured(
                    system=system, prompt=prompt, schema=structured_schema, temperature=temperature, max_tokens=max_tokens
                )
            else:
                result = await p.generate(system=system, prompt=prompt, temperature=temperature, max_tokens=max_tokens)
            return AICallOutcome(
                result=result,
                provider_configured=provider,
                provider_used=name,
                fallback_used=idx > 0,
                success=True,
                duration_ms=int((time.monotonic() - start) * 1000),
                attempts=attempts,
            )
        except AIProviderError as exc:
            attempts.append({"provider": name, "error": exc.message, "code": exc.code})
            continue

    return AICallOutcome(
        result=None,
        provider_configured=provider,
        provider_used=None,
        fallback_used=len(attempts) > 1,
        success=False,
        error="All configured AI providers failed: " + "; ".join(f"{a['provider']}: {a['error']}" for a in attempts),
        duration_ms=int((time.monotonic() - start) * 1000),
        attempts=attempts,
    )
