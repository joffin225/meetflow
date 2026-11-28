"""Evaluation metrics (spec section 13). Dependency-free except optional pyannote.metrics for DER."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from backend.services.evidence_service import normalize, similarity


# ---------------------------------------------------------------- transcription
def _norm_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[^\w\s']", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def edit_distance(ref: list, hyp: list) -> int:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def wer(reference: str, hypothesis: str) -> float:
    ref, hyp = _norm_text(reference).split(), _norm_text(hypothesis).split()
    return edit_distance(ref, hyp) / max(len(ref), 1)


def cer(reference: str, hypothesis: str) -> float:
    ref, hyp = list(_norm_text(reference).replace(" ", "")), list(_norm_text(hypothesis).replace(" ", ""))
    return edit_distance(ref, hyp) / max(len(ref), 1)


def der(reference_turns: list[dict], hypothesis_turns: list[dict], collar: float = 0.25) -> float | None:
    """Diarization error rate via pyannote.metrics. Turns: [{start, end, speaker}]."""
    try:
        from pyannote.core import Annotation, Segment
        from pyannote.metrics.diarization import DiarizationErrorRate
    except ImportError:
        return None

    def ann(turns):
        a = Annotation()
        for t in turns:
            a[Segment(t["start"], t["end"])] = t["speaker"]
        return a

    return float(DiarizationErrorRate(collar=collar)(ann(reference_turns), ann(hypothesis_turns)))


def speaker_attribution_accuracy(reference: list[dict], hypothesis: list[dict], mapping: dict[str, str]) -> float:
    """Share of reference segments whose (mapped) hypothesis speaker at the segment midpoint is correct."""
    if not reference:
        return 0.0
    correct = 0
    for r in reference:
        mid = (r["start"] + r["end"]) / 2
        h = next((x for x in hypothesis if x["start"] <= mid <= x["end"]), None)
        if h and mapping.get(h["speaker"], h["speaker"]) == r["speaker"]:
            correct += 1
    return correct / len(reference)


# ---------------------------------------------------------------- action items
def match_items(reference: list[dict], predicted: list[dict], threshold: float = 0.55) -> list[tuple[int, int]]:
    """Greedy one-to-one matching on description similarity."""
    pairs = sorted(((similarity(r["description"], p["description"]), i, j)
                    for i, r in enumerate(reference) for j, p in enumerate(predicted)), reverse=True)
    used_r, used_p, out = set(), set(), []
    for score, i, j in pairs:
        if score < threshold:
            break
        if i not in used_r and j not in used_p:
            used_r.add(i)
            used_p.add(j)
            out.append((i, j))
    return out


def _same_owner(a: str | None, b: str | None) -> bool:
    return normalize(a or "unassigned") == normalize(b or "unassigned")


def action_metrics(reference: list[dict], predicted: list[dict]) -> dict:
    """reference/predicted items: {description, owner, deadline (ISO or None), evidence (list of segment ids),
    commitment_status}. Predicted items may also carry `supported` (False when they have no evidence)."""
    matches = match_items(reference, predicted)
    tp = len(matches)
    precision = tp / len(predicted) if predicted else 0.0
    recall = tp / len(reference) if reference else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    def rate(pred) -> float | None:
        vals = [pred(reference[i], predicted[j]) for i, j in matches]
        vals = [v for v in vals if v is not None]
        return sum(vals) / len(vals) if vals else None

    explicit_owner = lambda r, p: _same_owner(r.get("owner"), p.get("owner")) if r.get("owner") else None  # noqa: E731
    deadline = lambda r, p: (r.get("deadline") == p.get("deadline")) if r.get("deadline") else None  # noqa: E731
    evidence = lambda r, p: bool(set(r.get("evidence", [])) & set(p.get("evidence", []))) if r.get("evidence") else None  # noqa: E731
    commit = lambda r, p: (r.get("commitment_status") == p.get("commitment_status")) if r.get("commitment_status") else None  # noqa: E731
    unsupported = [p for p in predicted if not p.get("evidence")]
    return {
        "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
        "owner_accuracy": rate(explicit_owner), "deadline_accuracy": rate(deadline),
        "evidence_accuracy": rate(evidence), "commitment_accuracy": rate(commit),
        "unsupported_commitment_rate": round(len(unsupported) / len(predicted), 4) if predicted else 0.0,
        "evidence_traceability": round(1 - len(unsupported) / len(predicted), 4) if predicted else 1.0,
        "true_positives": tp, "predicted": len(predicted), "reference": len(reference),
    }


# ---------------------------------------------------------------- roadmap
def dependency_metrics(reference: list[tuple[str, str]], predicted: list[tuple[str, str]]) -> dict:
    ref, pred = set(reference), set(predicted)
    tp = len(ref & pred)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(ref) if ref else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0}


def deadline_consistency(tasks: dict[str, date | None], deps: list[tuple[str, str]]) -> float:
    """Share of dependency edges (task, prerequisite) where the task is not due before its prerequisite."""
    checked = [(t, d) for t, d in deps if tasks.get(t) and tasks.get(d)]
    if not checked:
        return 1.0
    return sum(1 for t, d in checked if tasks[t] >= tasks[d]) / len(checked)


# ---------------------------------------------------------------- summaries
def rouge_n(reference: str, candidate: str, n: int = 1) -> float:
    def grams(text):
        toks = _norm_text(text).split()
        return [tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)]

    ref, cand = grams(reference), grams(candidate)
    if not ref or not cand:
        return 0.0
    from collections import Counter

    overlap = sum((Counter(ref) & Counter(cand)).values())
    p, r = overlap / len(cand), overlap / len(ref)
    return round(2 * p * r / (p + r), 4) if p + r else 0.0


def rouge_l(reference: str, candidate: str) -> float:
    a, b = _norm_text(reference).split(), _norm_text(candidate).split()
    if not a or not b:
        return 0.0
    dp = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            dp[i][j] = dp[i - 1][j - 1] + 1 if a[i - 1] == b[j - 1] else max(dp[i - 1][j], dp[i][j - 1])
    lcs = dp[-1][-1]
    p, r = lcs / len(b), lcs / len(a)
    return round(2 * p * r / (p + r), 4) if p + r else 0.0
