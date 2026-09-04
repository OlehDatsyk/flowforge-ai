"""
FlowForge AI - OpenAI provider.

Talks to the OpenAI Chat Completions REST API directly over httpx (no
heavy SDK dependency) so the same timeout/size-limit infrastructure used
for the HTTP node applies here too.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from ai.base import AIProvider, AIProviderError, AIResult
from config import settings

API_URL = "https://api.openai.com/v1/chat/completions"


class OpenAIProvider(AIProvider):
    name = "openai"

    def is_configured(self) -> bool:
        return bool(settings.OPENAI_API_KEY)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"}

    async def _call(self, messages: list[dict], temperature: float, max_tokens: int, json_mode: bool) -> dict:
        if not self.is_configured():
            raise AIProviderError("NO_API_KEY", "OpenAI API key is not configured.", retryable=False)

        body: dict[str, Any] = {
            "model": settings.OPENAI_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(API_URL, headers=self._headers(), json=body)
        except httpx.TimeoutException:
            raise AIProviderError("TIMEOUT", "OpenAI request timed out.", retryable=True)
        except httpx.RequestError as exc:
            raise AIProviderError("NETWORK_ERROR", f"OpenAI network error: {exc}", retryable=True)

        if resp.status_code == 401:
            raise AIProviderError("INVALID_KEY", "OpenAI rejected the API key.", retryable=False)
        if resp.status_code == 429:
            raise AIProviderError("RATE_LIMIT", "OpenAI rate limit or quota exceeded.", retryable=True)
        if resp.status_code >= 500:
            raise AIProviderError("PROVIDER_OUTAGE", f"OpenAI service error ({resp.status_code}).", retryable=True)
        if resp.status_code >= 400:
            raise AIProviderError("REQUEST_ERROR", f"OpenAI rejected the request ({resp.status_code}): {resp.text[:300]}", retryable=False)

        return resp.json()

    async def generate(self, *, system: str, prompt: str, temperature: float = 0.3, max_tokens: int = 800) -> AIResult:
        data = await self._call(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            temperature,
            max_tokens,
            json_mode=False,
        )
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise AIProviderError("MALFORMED_RESPONSE", "OpenAI returned an unexpected response shape.", retryable=True)
        return AIResult(text=text, raw=data, usage=data.get("usage", {}))

    async def generate_structured(self, *, system: str, prompt: str, schema: dict[str, Any], temperature: float = 0.2, max_tokens: int = 800) -> AIResult:
        schema_instruction = (
            f"{system}\n\nRespond with ONLY a single valid JSON object (no markdown, no commentary) "
            f"matching this shape: {json.dumps(schema)}"
        )
        data = await self._call(
            [{"role": "system", "content": schema_instruction}, {"role": "user", "content": prompt}],
            temperature,
            max_tokens,
            json_mode=True,
        )
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise AIProviderError("MALFORMED_RESPONSE", "OpenAI returned an unexpected response shape.", retryable=True)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            raise AIProviderError("MALFORMED_STRUCTURED_OUTPUT", "OpenAI did not return valid JSON.", retryable=True)
        return AIResult(text=text, raw=data, structured=parsed, usage=data.get("usage", {}))

    async def health_check(self) -> dict[str, Any]:
        if not self.is_configured():
            return {"provider": "openai", "configured": False, "healthy": False, "message": "No API key configured."}
        try:
            await self.generate(system=SAFE_HEALTH_SYSTEM, prompt="Reply with OK.", max_tokens=5)
            return {"provider": "openai", "configured": True, "healthy": True}
        except AIProviderError as exc:
            return {"provider": "openai", "configured": True, "healthy": False, "message": exc.message}


SAFE_HEALTH_SYSTEM = "You are a health check. Reply with the single word OK."
