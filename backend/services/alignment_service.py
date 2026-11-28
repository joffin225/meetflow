"""Merge ASR words with diarization turns into speaker-attributed transcript segments."""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from ai.asr.base import ASRResult, SpeakerTurn

UNKNOWN = "SPEAKER_00"


@dataclass
class _W:
    start: float
    end: float
    text: str
    prob: float | None


def _words(asr: ASRResult) -> list[_W]:
    out: list[_W] = []
    for seg in asr.segments:
        if seg.words:
            out.extend(_W(w.start, w.end, w.word, w.probability) for w in seg.words if w.word.strip())
        elif seg.text.strip():
            out.append(_W(seg.start, seg.end, " " + seg.text.strip(), None))
    return out


def _speaker_for(start: float, end: float, turns: list[SpeakerTurn], starts: list[float]) -> str | None:
    if not turns:
        return None
    mid = (start + end) / 2
    i = bisect.bisect_right(starts, mid) - 1
    best, best_overlap, best_dist = None, 0.0, float("inf")
    for j in range(max(i - 2, 0), min(i + 3, len(turns))):
        t = turns[j]
        if t.start <= mid <= t.end:
            return t.speaker
        overlap = min(end, t.end) - max(start, t.start)
        if overlap > best_overlap:
            best, best_overlap = t.speaker, overlap
        dist = min(abs(mid - t.start), abs(mid - t.end))
        if best_overlap == 0 and dist < best_dist:
            best_dist = dist
            if dist <= 1.0:
                best = t.speaker
    return best


def align(asr: ASRResult, turns: list[SpeakerTurn], *, max_gap_s: float = 1.5, soft_max_s: float = 30.0,
          hard_max_s: float = 45.0) -> list[dict]:
    """Assign each word to a speaker, then group consecutive words into segments.

    A new segment starts when the speaker changes, after a long pause, or when a segment
    gets long (preferably at a sentence boundary). Speakers are renamed SPEAKER_01, SPEAKER_02...
    in order of first appearance.
    """
    turns = sorted(turns, key=lambda t: t.start)
    starts = [t.start for t in turns]
    words = _words(asr)
    groups: list[dict] = []
    prev_speaker = None
    for w in words:
        spk = _speaker_for(w.start, w.end, turns, starts) or prev_speaker or UNKNOWN
        cur = groups[-1] if groups else None
        new = (
            cur is None
            or spk != cur["speaker"]
            or w.start - cur["end"] > max_gap_s
            or (cur["end"] - cur["start"] > soft_max_s and re.search(r"[.!?]$", cur["text"].strip()))
            or cur["end"] - cur["start"] > hard_max_s
        )
        if new:
            groups.append({"speaker": spk, "start": w.start, "end": w.end, "text": w.text, "probs": [w.prob]})
        else:
            cur["end"] = w.end
            cur["text"] += w.text
            cur["probs"].append(w.prob)
        prev_speaker = spk

    rename: dict[str, str] = {}
    segments = []
    for i, g in enumerate(groups, start=1):
        if g["speaker"] not in rename:
            rename[g["speaker"]] = f"SPEAKER_{len(rename) + 1:02d}"
        probs = [p for p in g["probs"] if p is not None]
        segments.append({
            "segment_id": f"SEG_{i:03d}",
            "speaker_id": rename[g["speaker"]],
            "start_time": round(g["start"], 2),
            "end_time": round(g["end"], 2),
            "text": re.sub(r"\s+", " ", g["text"]).strip(),
            "language": asr.language,
            "confidence": round(sum(probs) / len(probs), 3) if probs else None,
        })
    return segments


def speaker_stats(segments: list[dict]) -> dict[str, float]:
    stats: dict[str, float] = {}
    for s in segments:
        stats[s["speaker_id"]] = stats.get(s["speaker_id"], 0.0) + max(0.0, s["end_time"] - s["start_time"])
    return stats
