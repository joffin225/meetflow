"""Ollama native API client with grammar-constrained JSON output (`format` = JSON schema)."""
from __future__ import annotations

import json

import httpx

from ai.llm.base import LLMClient, LLMError


def _schema_instruction(schema: dict) -> str:
    return ("Respond with ONLY a single JSON object (no markdown, no commentary) that matches this JSON schema "
            f"exactly:\n{json.dumps(schema)}")


class OllamaClient(LLMClient):
    provider = "ollama"

    def __init__(self, model: str, base_url: str, *, temperature: float = 0.1, num_ctx: int = 32768,
                 think: bool | None = False, timeout_s: int = 900, keep_alive: str = "5m", max_retries: int = 2):
        super().__init__(model, max_retries)
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self.num_ctx = num_ctx
        self.think = think
        self.timeout_s = timeout_s
        self.keep_alive = keep_alive

    # Models for which Ollama rejected grammar-constrained output (e.g. some NVFP4/MLX builds return
    # 501 "structured output is unavailable"). For these we put the schema in the prompt instead.
    _no_structured_output: set[str] = set()

    def chat(self, system: str, user: str, json_schema: dict | None = None) -> str:
        constrained = json_schema is not None and self.model not in self._no_structured_output
        if json_schema is not None and not constrained:
            system = f"{system}\n\n{_schema_instruction(json_schema)}"
        payload: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        if constrained:
            payload["format"] = json_schema
        if self.think is not None:
            payload["think"] = self.think
        try:
            resp = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout_s)
            if resp.status_code == 400 and "think" in resp.text.lower() and "think" in payload:
                payload.pop("think")  # model has no thinking switch
                resp = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout_s)
            if constrained and resp.status_code in (400, 501) and "structured output" in resp.text.lower():
                self._no_structured_output.add(self.model)
                return self.chat(system, user, json_schema)
            if resp.status_code == 404:
                raise LLMError(f"Ollama model '{self.model}' not found. Run: ollama pull {self.model}")
            resp.raise_for_status()
        except httpx.ConnectError as exc:
            raise LLMError(f"Cannot reach Ollama at {self.base_url}. Is it running? ({exc})") from exc
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"Ollama error {exc.response.status_code}: {exc.response.text[:500]}") from exc
        return resp.json().get("message", {}).get("content", "")

    def list_models(self) -> list[str]:
        resp = httpx.get(f"{self.base_url}/api/tags", timeout=3)
        resp.raise_for_status()
        return [m["name"] for m in resp.json().get("models", [])]

    def health(self) -> dict:
        try:
            models = self.list_models()
            return {"ok": self.model in models, "provider": self.provider, "model": self.model,
                    "available_models": models,
                    "message": None if self.model in models else f"Model not pulled. Run: ollama pull {self.model}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "provider": self.provider, "model": self.model, "message": f"Ollama unreachable: {exc}"}

    def unload(self) -> None:
        try:
            httpx.post(f"{self.base_url}/api/generate", json={"model": self.model, "keep_alive": 0}, timeout=10)
        except Exception:  # noqa: BLE001
            pass

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        resp = httpx.post(f"{self.base_url}/api/embed", json={"model": model, "input": texts}, timeout=120)
        resp.raise_for_status()
        return resp.json()["embeddings"]
