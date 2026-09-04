"""
FlowForge AI - Google Gemini provider, via direct REST calls.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from ai.base import AIProvider, AIProviderError, AIResult
from config import settings

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiProvider(AIProvider):
    name = "gemini"

    def is_configured(self) -> bool:
        return bool(settings.GEMINI_API_KEY)

    async def _call(self, system: str, prompt: str, temperature: float, max_tokens: int, json_mode: bool) -> dict:
        if not self.is_configured():
            raise AIProviderError("NO_API_KEY", "Gemini API key is not configured.", retryable=False)

        url = f"{BASE_URL}/{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}"
        body: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if json_mode:
            body["generationConfig"]["response_mime_type"] = "application/json"

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(url, json=body)
        except httpx.TimeoutException:
            raise AIProviderError("TIMEOUT", "Gemini request timed out.", retryable=True)
        except httpx.RequestError as exc:
            raise AIProviderError("NETWORK_ERROR", f"Gemini network error: {exc}", retryable=True)

        if resp.status_code in (401, 403):
            raise AIProviderError("INVALID_KEY", "Gemini rejected the API key.", retryable=False)
        if resp.status_code == 429:
            raise AIProviderError("RATE_LIMIT", "Gemini rate limit or quota exceeded.", retryable=True)
        if resp.status_code >= 500:
            raise AIProviderError("PROVIDER_OUTAGE", f"Gemini service error ({resp.status_code}).", retryable=True)
        if resp.status_code >= 400:
            raise AIProviderError("REQUEST_ERROR", f"Gemini rejected the request ({resp.status_code}): {resp.text[:300]}", retryable=False)

        return resp.json()

    def _extract_text(self, data: dict) -> str:
        try:
            candidates = data.get("candidates", [])
            if not candidates:
                raise KeyError("no candidates")
            parts = candidates[0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
        except Exception:
            raise AIProviderError("MALFORMED_RESPONSE", "Gemini returned an unexpected response shape.", retryable=True)

    async def generate(self, *, system: str, prompt: str, temperature: float = 0.3, max_tokens: int = 800) -> AIResult:
        data = await self._call(system, prompt, temperature, max_tokens, json_mode=False)
        text = self._extract_text(data)
        return AIResult(text=text, raw=data, usage=data.get("usageMetadata", {}))

    async def generate_structured(self, *, system: str, prompt: str, schema: dict[str, Any], temperature: float = 0.2, max_tokens: int = 800) -> AIResult:
        schema_instruction = (
            f"{system}\n\nRespond with ONLY a single valid JSON object (no markdown, no commentary) "
            f"matching this shape: {json.dumps(schema)}"
        )
        data = await self._call(schema_instruction, prompt, temperature, max_tokens, json_mode=True)
        text = self._extract_text(data)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            raise AIProviderError("MALFORMED_STRUCTURED_OUTPUT", "Gemini did not return valid JSON.", retryable=True)
        return AIResult(text=text, raw=data, structured=parsed, usage=data.get("usageMetadata", {}))

    async def health_check(self) -> dict[str, Any]:
        if not self.is_configured():
            return {"provider": "gemini", "configured": False, "healthy": False, "message": "No API key configured."}
        try:
            await self.generate(system="You are a health check. Reply with the single word OK.", prompt="Reply with OK.", max_tokens=5)
            return {"provider": "gemini", "configured": True, "healthy": True}
        except AIProviderError as exc:
            return {"provider": "gemini", "configured": True, "healthy": False, "message": exc.message}
