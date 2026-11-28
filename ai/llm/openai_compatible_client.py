"""Any OpenAI-compatible chat endpoint: LM Studio, llama.cpp server, vLLM, Groq, OpenAI, etc."""
from __future__ import annotations

import json

import httpx

from ai.llm.base import LLMClient, LLMError


class OpenAICompatibleClient(LLMClient):
    provider = "openai_compatible"

    def __init__(self, model: str, base_url: str, api_key: str | None = None, *, temperature: float = 0.1,
                 timeout_s: int = 900, max_retries: int = 2):
        super().__init__(model, max_retries)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.temperature = temperature
        self.timeout_s = timeout_s

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def chat(self, system: str, user: str, json_schema: dict | None = None) -> str:
        if json_schema is not None:
            system = (
                f"{system}\n\nRespond with a single JSON object that matches this JSON schema exactly:\n"
                f"{json.dumps(json_schema)}"
            )
        payload: dict = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if json_schema is not None:
            payload["response_format"] = {"type": "json_object"}
        try:
            resp = httpx.post(f"{self.base_url}/chat/completions", json=payload, headers=self._headers(),
                              timeout=self.timeout_s)
            resp.raise_for_status()
        except httpx.ConnectError as exc:
            raise LLMError(f"Cannot reach LLM endpoint {self.base_url}: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"LLM endpoint error {exc.response.status_code}: {exc.response.text[:500]}") from exc
        return resp.json()["choices"][0]["message"]["content"] or ""

    def health(self) -> dict:
        try:
            resp = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=5)
            resp.raise_for_status()
            models = [m.get("id") for m in resp.json().get("data", [])]
            return {"ok": True, "provider": self.provider, "model": self.model, "available_models": models}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "provider": self.provider, "model": self.model, "message": str(exc)}
