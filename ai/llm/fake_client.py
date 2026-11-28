"""Deterministic offline LLM used by tests and the demo mode. Builds schema-valid answers from the prompt."""
from __future__ import annotations

import json
import re

from ai.llm.base import LLMClient


def _segments(prompt: str) -> list[tuple[str, str, str]]:
    """Return (segment_id, speaker, text) from transcript lines '[SEG_001 00:00:01 SPEAKER_01 (Name)] text'."""
    out = []
    for m in re.finditer(r"\[(SEG_\d+)\s+\S+\s+(SPEAKER_\d+)[^\]]*\]\s*(.+)", prompt):
        out.append((m.group(1), m.group(2), m.group(3).strip()))
    return out


class FakeLLMClient(LLMClient):
    provider = "fake"

    def __init__(self, model: str = "fake-llm", max_retries: int = 0):
        super().__init__(model, max_retries)

    def chat(self, system: str, user: str, json_schema: dict | None = None) -> str:
        title = (json_schema or {}).get("title", "")
        segs = _segments(user)
        ids = [s[0] for s in segs] or ["SEG_001"]
        if title == "LLMMinutes":
            return json.dumps({
                "title": "Project sync",
                "executive_summary": "The team reviewed progress and agreed next steps. " + (segs[0][2] if segs else ""),
                "objectives": ["Review progress", "Agree next steps"],
                "discussion_topics": [{"topic": "Progress review", "summary": "Status of current work.",
                                       "source_segments": ids[:2]}],
                "important_observations": [],
                "key_outcomes": ["Next steps agreed"],
                "unresolved_issues": [],
                "risks": [{"issue": "Timeline is tight", "impact": "Possible delay", "mitigation": None,
                           "source_segments": ids[-1:]}],
                "open_questions": [],
            })
        if title == "LLMDecisions":
            decs = []
            for sid, spk, text in segs:
                low = text.lower()
                if "agree" in low or "decided" in low or "let's go with" in low:
                    decs.append({"description": text, "category": "decision", "certainty": "confirmed",
                                 "decided_by": spk, "evidence_segments": [sid], "supporting_quote": text})
                elif "maybe" in low or "suggest" in low or "could" in low:
                    decs.append({"description": text, "category": "proposal", "certainty": "uncertain",
                                 "decided_by": None, "evidence_segments": [sid], "supporting_quote": text})
            return json.dumps({"decisions": decs})
        if title == "LLMActions":
            actions = []
            for sid, spk, text in segs:
                low = text.lower()
                if " i will " in f" {low} " or " i'll " in f" {low} " or "can you" in low:
                    m = re.search(r"\b(by (?:next |this )?[A-Za-z]+(?: \d{1,2})?|tomorrow|next week|end of the month)\b",
                                  text, re.I)
                    name = re.search(r"\b([A-Z][a-z]+), can you", text)
                    actions.append({
                        "description": text.rstrip("."),
                        "owner": name.group(1) if name else spk,
                        "owner_speaker_id": None if name else spk,
                        "mentioned_by_speaker_id": spk,
                        "deadline_expression": m.group(1) if m else None,
                        "priority": "medium",
                        "commitment_status": "proposed" if name else "accepted",
                        "statement_type": "explicit",
                        "depends_on": [0] if actions else [],
                        "evidence_segments": [sid],
                        "supporting_quote": text,
                        "confidence": 0.8,
                    })
            return json.dumps({"action_items": actions})
        if title == "LLMRoadmap":
            task_ids = list(dict.fromkeys(re.findall(r"\b(TASK_[A-Z0-9]+)\b", user)))
            deps = [{"task_id": task_ids[1], "depends_on": task_ids[0], "rationale": "Sequential work"}] if len(task_ids) > 1 else []
            return json.dumps({
                "workstreams": [{"name": "Delivery", "description": "Core delivery work", "task_ids": task_ids}],
                "inferred_dependencies": deps,
                "milestones": [{"name": "Delivery complete", "task_id": task_ids[-1], "rationale": "Last task"}] if task_ids else [],
                "recommended_tasks": [{"description": "Schedule a follow-up review", "rationale": "Confirm progress",
                                       "suggested_workstream": "Delivery"}],
                "missing_prerequisites": [],
            })
        # generic: echo an empty-but-valid object
        return json.dumps({})
