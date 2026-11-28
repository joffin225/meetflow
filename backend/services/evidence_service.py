"""Deterministic checks that keep AI output honest (spec 5.3 assignment rules).

- every item must link to real transcript segments
- owners only when the transcript supports them; otherwise "Unassigned"
- deadline words must appear in the evidence; resolved dates may be ambiguous
- duplicates and contradictory commitments are flagged
"""
from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher

from backend.services.date_resolver import resolve_deadline

UNASSIGNED = "Unassigned"
COLLECTIVE = {"we", "us", "team", "the team", "everyone", "all", "everybody", "group", "both"}
NO_OWNER = {"", "none", "null", "unknown", "unassigned", "tbd", "n/a", "na", "someone", "somebody", "anyone"}


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (text or "").lower()).strip()


def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    return max(seq, jac)


def validate_evidence(segment_ids: list[str], quote: str | None, segments: dict[str, dict]) -> tuple[list[str], list[str]]:
    """Return (valid segment ids, flags). Re-links evidence by quote when IDs are wrong."""
    flags: list[str] = []
    valid = [s for s in dict.fromkeys(segment_ids or []) if s in segments]
    if len(valid) < len(set(segment_ids or [])):
        flags.append("invalid_segment_reference")
    if not valid and quote:
        best_id, best = None, 0.0
        nq = normalize(quote)
        for sid, seg in segments.items():
            nt = normalize(seg["text"])
            score = 1.0 if nq and nq in nt else SequenceMatcher(None, nq, nt).ratio()
            if score > best:
                best_id, best = sid, score
        if best_id and best >= 0.6:
            valid = [best_id]
            flags.append("evidence_relinked")
    if not valid:
        flags.append("no_evidence")
    elif quote:
        text = " ".join(segments[s]["text"] for s in valid)
        nq, nt = normalize(quote), normalize(text)
        if nq and nq not in nt and SequenceMatcher(None, nq, nt).ratio() < 0.5:
            words = set(nq.split())
            if words and len(words & set(nt.split())) / len(words) < 0.6:
                flags.append("quote_not_found_in_evidence")
    return valid, flags


def evidence_payload(valid_ids: list[str], quote: str | None, segments: dict[str, dict]) -> dict:
    if not valid_ids:
        return {"segment_ids": [], "timestamp_start": None, "timestamp_end": None, "quote": quote}
    segs = [segments[s] for s in valid_ids]
    return {
        "segment_ids": valid_ids,
        "timestamp_start": min(s["start_time"] for s in segs),
        "timestamp_end": max(s["end_time"] for s in segs),
        "quote": quote,
        "speakers": sorted({s["speaker_id"] for s in segs}),
    }


def _name_in_text(name: str, text: str) -> bool:
    tokens = [t for t in re.findall(r"[a-zA-Z]+", name) if len(t) >= 3 and t.lower() not in {"the", "and", "team"}]
    low = text.lower()
    return any(re.search(rf"\b{re.escape(t.lower())}\b", low) for t in tokens)


def validate_owner(owner: str | None, owner_speaker_id: str | None, commitment_status: str,
                   transcript_text: str, speaker_names: dict[str, str | None],
                   confirmed_speakers: set[str] | frozenset[str] = frozenset()) -> tuple[str, str | None, str, list[str]]:
    """Return (owner_name, owner_speaker_id, owner_status, flags).

    speaker_names maps speaker_id -> mapped participant name (or None if not mapped yet).
    """
    flags: list[str] = []
    name = (owner or "").strip()
    spk = owner_speaker_id if owner_speaker_id and owner_speaker_id in speaker_names else None

    if re.fullmatch(r"SPEAKER_\d+", name):
        if name in speaker_names:
            spk = name
        name = ""
    if name.lower() in COLLECTIVE:
        flags.append("collective_owner")
        name = ""
    if name.lower() in NO_OWNER:
        name = ""

    if name:
        known = {v.lower() for v in speaker_names.values() if v}
        if name.lower() not in known and not _name_in_text(name, transcript_text):
            flags.append("owner_not_supported_by_transcript")
            name, spk = "", None
    if not name and spk:
        name = speaker_names.get(spk) or spk
    if not name:
        flags.append("missing_owner")
        return UNASSIGNED, None, "unassigned", flags
    status = "confirmed" if commitment_status == "accepted" else "proposed"
    if spk and spk not in confirmed_speakers:
        flags.append("speaker_identity_unconfirmed")
    return name, spk, status, flags


def validate_deadline(expression: str | None, evidence_text: str, transcript_text: str,
                      meeting_date: date) -> tuple[str | None, date | None, str, list[str]]:
    """Return (expression, resolved date, status, flags). Drops deadlines that are not in the transcript."""
    flags: list[str] = []
    if not expression or not expression.strip():
        flags.append("missing_deadline")
        return None, None, "none", flags
    expr = expression.strip()
    core = normalize(re.sub(r"^(by|before|on|until|due)\s+", "", expr, flags=re.I))
    if core and core not in normalize(evidence_text) and core not in normalize(transcript_text):
        flags.append("deadline_not_in_transcript")
        return None, None, "none", flags
    resolved, status = resolve_deadline(expr, meeting_date)
    if status == "needs_confirmation":
        flags.append("ambiguous_deadline")
    return expr, resolved, status, flags


def adjust_confidence(confidence: float | None, flags: list[str]) -> float:
    c = 0.5 if confidence is None else float(confidence)
    if "no_evidence" in flags:
        c = min(c, 0.3)
    for f, penalty in (("quote_not_found_in_evidence", 0.15), ("owner_not_supported_by_transcript", 0.1),
                       ("deadline_not_in_transcript", 0.1), ("evidence_relinked", 0.05)):
        if f in flags:
            c -= penalty
    return round(max(0.0, min(1.0, c)), 2)


def find_duplicates(items: list[dict], threshold: float = 0.85) -> dict[int, int]:
    """Return {index_of_duplicate: index_of_original} for near-identical descriptions."""
    dup: dict[int, int] = {}
    for i in range(len(items)):
        if i in dup:
            continue
        for j in range(i + 1, len(items)):
            if j not in dup and similarity(items[i]["description"], items[j]["description"]) >= threshold:
                dup[j] = i
    return dup


def find_contradictions(items: list[dict], threshold: float = 0.7) -> list[tuple[int, int, str]]:
    """Similar tasks with different owners or deadlines."""
    out = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if similarity(a["description"], b["description"]) < threshold:
                continue
            if a.get("owner_name") not in (None, UNASSIGNED) and b.get("owner_name") not in (None, UNASSIGNED) \
                    and normalize(a["owner_name"]) != normalize(b["owner_name"]):
                out.append((i, j, "different_owners"))
            if a.get("deadline_date") and b.get("deadline_date") and a["deadline_date"] != b["deadline_date"]:
                out.append((i, j, "different_deadlines"))
    return out
