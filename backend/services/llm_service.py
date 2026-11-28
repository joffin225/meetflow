"""Runs a versioned prompt through the configured LLM and records model + prompt metadata in model_runs."""
from __future__ import annotations

import logging
import time
from typing import TypeVar

from pydantic import BaseModel

from ai.llm.factory import get_llm
from ai.prompts.loader import load_prompt
from database.connection import session_scope
from database.models import ModelRun, new_id

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)


def run_structured(*, stage: str, prompt_name: str, variables: dict, schema: type[T],
                   meeting_id: str | None = None, project_id: str | None = None) -> tuple[T, str]:
    """Return (validated output, model_run_id). Every call is logged to model_runs, success or not."""
    client = get_llm()
    prompt = load_prompt(prompt_name)
    system, user = prompt.render(**variables)
    run_id = new_id("RUN")
    started = time.perf_counter()
    success, error, out_chars = False, None, None
    try:
        result = client.generate_json(system, user, schema)
        success, out_chars = True, len(result.model_dump_json())
        return result, run_id
    except Exception as exc:
        error = str(exc)[:2000]
        raise
    finally:
        duration = round(time.perf_counter() - started, 2)
        with session_scope() as db:
            db.add(ModelRun(id=run_id, meeting_id=meeting_id, project_id=project_id, stage=stage,
                            provider=client.provider, model=client.model, prompt_name=prompt.name,
                            prompt_version=prompt.version, duration_s=duration, input_chars=len(system) + len(user),
                            output_chars=out_chars, success=success, error=error))
        log.info("LLM %s (%s v%s) via %s:%s took %.1fs ok=%s", stage, prompt.name, prompt.version,
                 client.provider, client.model, duration, success)


def unload_llm() -> None:
    """Free LLM memory before loading speech models (16 GB unified memory)."""
    try:
        get_llm().unload()
    except Exception:  # noqa: BLE001
        pass
