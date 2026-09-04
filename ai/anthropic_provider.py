"""
FlowForge AI - Anthropic (Claude) provider, via direct REST calls.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from ai.base import AIProvider, AIProviderError, AIResult
from config import settings

API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider(AIProvider):
    name = "anthropic"

    def is_configured(self) -> bool:
        return bool(settings.ANTHROPIC_API_KEY)

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": settings.ANTHROPIC_API_KEY,
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    async def _call(self, system: str, prompt: str, temperature: float, max_tokens: int) -> dict:
        if not self.is_configured():
            raise AIProviderError("NO_API_KEY", "Anthropic API key is not configured.", retryable=False)

        body = {
            "model": settings.ANTHROPIC_MODEL,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(API_URL, headers=self._headers(), json=body)
        except httpx.TimeoutException:
            raise AIProviderError("TIMEOUT", "Anthropic request timed out.", retryable=True)
        except httpx.RequestError as exc:
            raise AIProviderError("NETWORK_ERROR", f"Anthropic network error: {exc}", retryable=True)

        if resp.status_code == 401:
            raise AIProviderError("INVALID_KEY", "Anthropic rejected the API key.", retryable=False)
        if resp.status_code == 429:
            raise AIProviderError("RATE_LIMIT", "Anthropic rate limit or quota exceeded.", retryable=True)
        if resp.status_code >= 500:
            raise AIProviderError("PROVIDER_OUTAGE", f"Anthropic service error ({resp.status_code}).", retryable=True)
        if resp.status_code >= 400:
            raise AIProviderError("REQUEST_ERROR", f"Anthropic rejected the request ({resp.status_code}): {resp.text[:300]}", retryable=False)

        return resp.json()

    async def generate(self, *, system: str, prompt: str, temperature: float = 0.3, max_tokens: int = 800) -> AIResult:
        data = await self._call(system, prompt, temperature, max_tokens)
        try:
            text = "".join(block.get("text", "") for block in data.get("content", []))
        except Exception:
            raise AIProviderError("MALFORMED_RESPONSE", "Anthropic returned an unexpected response shape.", retryable=True)
        return AIResult(text=text, raw=data, usage=data.get("usage", {}))

    async def generate_structured(self, *, system: str, prompt: str, schema: dict[str, Any], temperature: float = 0.2, max_tokens: int = 800) -> AIResult:
        schema_instruction = (
            f"{system}\n\nRespond with ONLY a single valid JSON object (no markdown fencing, no commentary) "
            f"matching this shape: {json.dumps(schema)}"
        )
        data = await self._call(schema_instruction, prompt, temperature, max_tokens)
        try:
            text = "".join(block.get("text", "") for block in data.get("content", []))
        except Exception:
            raise AIProviderError("MALFORMED_RESPONSE", "Anthropic returned an unexpected response shape.", retryable=True)
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            cleaned = cleaned.split("\n", 1)[-1] if "\n" in cleaned else cleaned
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            raise AIProviderError("MALFORMED_STRUCTURED_OUTPUT", "Anthropic did not return valid JSON.", retryable=True)
        return AIResult(text=text, raw=data, structured=parsed, usage=data.get("usage", {}))

    async def health_check(self) -> dict[str, Any]:
        if not self.is_configured():
            return {"provider": "anthropic", "configured": False, "healthy": False, "message": "No API key configured."}
        try:
            await self.generate(system="You are a health check. Reply with the single word OK.", prompt="Reply with OK.", max_tokens=5)
            return {"provider": "anthropic", "configured": True, "healthy": True}
        except AIProviderError as exc:
            return {"provider": "anthropic", "configured": True, "healthy": False, "message": exc.message}
