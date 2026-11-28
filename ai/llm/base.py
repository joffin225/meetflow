"""Text-generation / structured-extraction interface. Business logic depends only on this."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMClient(ABC):
    provider: str = "base"

    def __init__(self, model: str, max_retries: int = 2):
        self.model = model
        self.max_retries = max_retries

    @abstractmethod
    def chat(self, system: str, user: str, json_schema: dict | None = None) -> str:
        """Return the raw assistant text. When json_schema is given the model must return JSON."""

    def generate_text(self, system: str, user: str) -> str:
        return self.chat(system, user, None)

    def generate_json(self, system: str, user: str, schema: type[T]) -> T:
        """Ask for JSON matching `schema`; re-ask with the validation error if it does not validate."""
        json_schema = schema.model_json_schema()
        prompt = user
        last_error = ""
        for _ in range(self.max_retries + 1):
            raw = self.chat(system, prompt, json_schema)
            try:
                return schema.model_validate(extract_json(raw))
            except (ValidationError, ValueError) as exc:
                last_error = str(exc)[:2000]
                prompt = (
                    f"{user}\n\nYour previous answer was not valid for the required JSON schema.\n"
                    f"Error: {last_error}\nReturn ONLY corrected JSON that matches the schema."
                )
        raise LLMError(f"Model output failed validation after {self.max_retries + 1} attempts: {last_error}")

    def health(self) -> dict:
        return {"ok": True, "provider": self.provider, "model": self.model}

    def unload(self) -> None:
        """Free model memory where the backend supports it."""


def extract_json(raw: str) -> dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise ValueError("No JSON object found in model output")
