"""Loads version-controlled prompt files.

File format:
    ---
    name: action_extraction
    version: 1.0.0
    ---
    ## SYSTEM
    ...
    ## USER
    ... $transcript ...

Variables use string.Template syntax ($name) so JSON braces in prompts need no escaping.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

import yaml

PROMPT_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    system: str
    user: str

    def render(self, **variables) -> tuple[str, str]:
        return Template(self.system).safe_substitute(**variables), Template(self.user).safe_substitute(**variables)


@lru_cache(maxsize=None)
def load_prompt(name: str) -> Prompt:
    path = PROMPT_DIR / f"{name}.md"
    raw = path.read_text()
    meta: dict = {}
    m = re.match(r"^---\n(.*?)\n---\n", raw, re.DOTALL)
    if m:
        meta = yaml.safe_load(m.group(1)) or {}
        raw = raw[m.end():]
    parts = re.split(r"^## (SYSTEM|USER)\s*$", raw, flags=re.MULTILINE)
    sections = {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    return Prompt(name=meta.get("name", name), version=str(meta.get("version", "0")),
                  system=sections.get("SYSTEM", ""), user=sections.get("USER", ""))
