"""Speaker diarization stage, checkpointed to disk."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ai.asr.base import ProgressFn, SpeakerTurn
from ai.asr.factory import get_diarizer
from backend.core.config import get_settings
from backend.services.media_service import storage_dir


def diarization_path(meeting_id: str) -> Path:
    return storage_dir("transcripts", meeting_id) / "diarization.json"


def diarize(meeting_id: str, wav_path: str, *, num_speakers: int | None = None, min_speakers: int | None = None,
            max_speakers: int | None = None, progress: ProgressFn | None = None) -> tuple[list[SpeakerTurn], str | None]:
    """Return (turns, model name). Empty turns + None model when diarization is disabled."""
    diarizer = get_diarizer()
    if diarizer is None:
        diarization_path(meeting_id).write_text(json.dumps({"model": None, "turns": []}))
        return [], None
    try:
        turns = diarizer.diarize(wav_path, num_speakers=num_speakers, min_speakers=min_speakers,
                                 max_speakers=max_speakers, progress=progress)
    finally:
        diarizer.release()
    model = get_settings().diarization.model if diarizer.name == "pyannote" else diarizer.name
    diarization_path(meeting_id).write_text(json.dumps({"model": model, "turns": [asdict(t) for t in turns]}))
    return turns, model


def load_diarization(meeting_id: str) -> tuple[list[SpeakerTurn], str | None]:
    p = diarization_path(meeting_id)
    if not p.exists():
        return [], None
    data = json.loads(p.read_text())
    return [SpeakerTurn(**t) for t in data.get("turns", [])], data.get("model")
