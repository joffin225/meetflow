"""ASR stage. Raw output is saved to disk as a checkpoint so later stages never re-run transcription."""
from __future__ import annotations

import json
from pathlib import Path

from ai.asr.base import ASRResult, ProgressFn
from ai.asr.factory import get_asr
from backend.services.llm_service import unload_llm
from backend.services.media_service import storage_dir


def asr_path(meeting_id: str) -> Path:
    return storage_dir("transcripts", meeting_id) / "asr_raw.json"


def transcribe(meeting_id: str, wav_path: str, language: str | None, progress: ProgressFn | None = None) -> ASRResult:
    unload_llm()  # avoid holding the LLM and Whisper in memory together
    engine = get_asr()
    try:
        result = engine.transcribe(wav_path, language=language, progress=progress)
    finally:
        engine.release()
    asr_path(meeting_id).write_text(json.dumps(result.to_dict()))
    return result


def load_asr(meeting_id: str) -> ASRResult:
    return ASRResult.from_dict(json.loads(asr_path(meeting_id).read_text()))
