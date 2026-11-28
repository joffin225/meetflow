"""Offline ASR + diarization fakes for tests and UI demos (no models needed)."""
from __future__ import annotations

import json
import os

from ai.asr.base import ASREngine, ASRResult, ASRSegment, Diarizer, ProgressFn, SpeakerTurn, Word

DEFAULT_SCRIPT = [
    ("A", "Good morning everyone, let's review the data collection progress."),
    ("B", "Data collection is about eighty percent done."),
    ("A", "Okay, we agree to finish data collection by Friday."),
    ("B", "I will complete the data cleaning by next Wednesday."),
    ("A", "Priya, can you prepare the validation report by December 10?"),
    ("B", "Maybe we could also add a dashboard later."),
    ("A", "The risk is that the survey vendor may be late."),
]


def _script() -> list[tuple[str, str]]:
    path = os.getenv("MI_FAKE_SCRIPT")
    if path and os.path.exists(path):
        return [tuple(x) for x in json.load(open(path))]
    return DEFAULT_SCRIPT


def _timeline() -> list[tuple[str, float, float, str]]:
    t = 0.0
    out = []
    for spk, text in _script():
        dur = max(2.0, len(text.split()) * 0.4)
        out.append((spk, t, t + dur, text))
        t += dur + 0.5
    return out


class FakeASR(ASREngine):
    name = "fake"

    def transcribe(self, audio_path: str, language: str | None = None, progress: ProgressFn | None = None) -> ASRResult:
        segs = []
        for _, start, end, text in _timeline():
            words_txt = text.split()
            step = (end - start) / len(words_txt)
            words = [Word(start=start + i * step, end=start + (i + 1) * step, word=" " + w, probability=0.95)
                     for i, w in enumerate(words_txt)]
            segs.append(ASRSegment(start=start, end=end, text=text, words=words, avg_logprob=-0.1))
        if progress:
            progress(1.0, "Fake transcription done")
        return ASRResult(language=language or "en", language_probability=1.0,
                         duration=segs[-1].end if segs else 0, model="fake-asr", segments=segs)


class FakeDiarizer(Diarizer):
    name = "fake"

    def diarize(self, wav_path, num_speakers=None, min_speakers=None, max_speakers=None, progress=None):
        return [SpeakerTurn(start=s, end=e, speaker=f"SPK_{spk}") for spk, s, e, _ in _timeline()]
