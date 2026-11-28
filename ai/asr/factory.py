from __future__ import annotations

from ai.asr.base import ASREngine, Diarizer
from backend.core.config import Settings, get_settings
from backend.core.errors import ValidationFailed


def get_asr(settings: Settings | None = None) -> ASREngine:
    cfg = (settings or get_settings()).asr
    if cfg.provider == "faster_whisper":
        from ai.asr.faster_whisper_engine import FasterWhisperEngine

        return FasterWhisperEngine(cfg)
    if cfg.provider == "fake":
        from ai.asr.fake import FakeASR

        return FakeASR()
    raise ValidationFailed(f"Unknown ASR provider '{cfg.provider}'")


def get_diarizer(settings: Settings | None = None) -> Diarizer | None:
    cfg = (settings or get_settings()).diarization
    if not cfg.enabled:
        return None
    if cfg.provider == "pyannote":
        from ai.asr.pyannote_diarizer import PyannoteDiarizer

        return PyannoteDiarizer(cfg)
    if cfg.provider == "fake":
        from ai.asr.fake import FakeDiarizer

        return FakeDiarizer()
    raise ValidationFailed(f"Unknown diarization provider '{cfg.provider}'")
