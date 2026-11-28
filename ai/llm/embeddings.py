"""Embedding interface (optional). Used for semantic task matching across meetings when enabled."""
from __future__ import annotations

import math
from abc import ABC, abstractmethod

from backend.core.config import get_settings


class EmbeddingModel(ABC):
    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbeddings(EmbeddingModel):
    def __init__(self, model: str, base_url: str):
        from ai.llm.ollama_client import OllamaClient

        self._client = OllamaClient(model, base_url)
        self.model = model

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._client.embed(self.model, texts)


def get_embedder() -> EmbeddingModel | None:
    s = get_settings()
    if not s.embeddings.enabled or s.llm.provider != "ollama":
        return None
    return OllamaEmbeddings(s.embeddings.model, s.llm.base_url)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
