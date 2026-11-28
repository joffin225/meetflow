"""Speech-recognition and speaker-diarization interfaces."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

ProgressFn = Callable[[float, str | None], None]


@dataclass
class Word:
    start: float
    end: float
    word: str
    probability: float | None = None


@dataclass
class ASRSegment:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    avg_logprob: float | None = None


@dataclass
class ASRResult:
    language: str | None
    language_probability: float | None
    duration: float | None
    model: str
    segments: list[ASRSegment]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ASRResult":
        segs = [ASRSegment(start=s["start"], end=s["end"], text=s["text"], avg_logprob=s.get("avg_logprob"),
                           words=[Word(**w) for w in s.get("words", [])]) for s in d["segments"]]
        return cls(language=d.get("language"), language_probability=d.get("language_probability"),
                   duration=d.get("duration"), model=d.get("model", ""), segments=segs)


@dataclass
class SpeakerTurn:
    start: float
    end: float
    speaker: str


class ASREngine(ABC):
    name: str = "asr"

    @abstractmethod
    def transcribe(self, audio_path: str, language: str | None = None, progress: ProgressFn | None = None) -> ASRResult: ...

    def release(self) -> None:
        """Free model memory after use (16 GB machines cannot keep ASR + LLM loaded together)."""


class Diarizer(ABC):
    name: str = "diarizer"

    @abstractmethod
    def diarize(self, wav_path: str, num_speakers: int | None = None, min_speakers: int | None = None,
                max_speakers: int | None = None, progress: ProgressFn | None = None) -> list[SpeakerTurn]: ...

    def release(self) -> None:
        pass
