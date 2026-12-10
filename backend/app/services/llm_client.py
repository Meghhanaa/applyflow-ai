from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.config import settings
from app.core.security import encryptor
from app.models.user import UserIntegrationSettings


class LLMClient:
    """Unified LLM gateway supporting OpenAI, Google Gemini, and deterministic offline NLP fallback."""

    def __init__(self, integration: UserIntegrationSettings | None = None):
        self.provider = "builtin"
        self.model = "deterministic-nlp-v1"
        self.api_key: str | None = None

        if integration and integration.llm_provider in ("openai", "gemini"):
            decrypted_key = encryptor.decrypt_str(integration.llm_api_key_enc)
            if decrypted_key:
                self.provider = integration.llm_provider
                self.model = integration.llm_model or (
                    settings.OPENAI_MODEL if self.provider == "openai" else settings.GEMINI_MODEL
                )
                self.api_key = decrypted_key
        elif settings.OPENAI_API_KEY:
            self.provider = "openai"
            self.model = settings.OPENAI_MODEL
            self.api_key = settings.OPENAI_API_KEY
        elif settings.GEMINI_API_KEY:
            self.provider = "gemini"
            self.model = settings.GEMINI_MODEL
            self.api_key = settings.GEMINI_API_KEY

    @property
    def is_external_llm_active(self) -> bool:
        return self.provider in ("openai", "gemini") and bool(self.api_key)

    async def complete_json(self, system_prompt: str, user_prompt: str, timeout: float = 25.0) -> dict[str, Any] | None:
        if not self.is_external_llm_active:
            return None
        try:
            if self.provider == "openai":
                return await self._call_openai(system_prompt, user_prompt, timeout=timeout)
            if self.provider == "gemini":
                return await self._call_gemini(system_prompt, user_prompt, timeout=timeout)
        except Exception:
            return None
        return None

    async def _call_openai(self, system_prompt: str, user_prompt: str, timeout: float) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "temperature": 0.15,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return _extract_json_object(content)

    async def _call_gemini(self, system_prompt: str, user_prompt: str, timeout: float) -> dict[str, Any] | None:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                url,
                headers={"Content-Type": "application/json"},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "temperature": 0.15,
                        "responseMimeType": "application/json",
                    },
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return _extract_json_object(text)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None

