from datetime import date

import pytest

from ai.evaluation import metrics
from ai.llm.base import LLMClient, LLMError, extract_json
from ai.prompts.loader import load_prompt
from backend.schemas.llm_outputs import LLMActions
from backend.services import evidence_service as ev

SEGS = {
    "SEG_001": {"segment_id": "SEG_001", "speaker_id": "SPEAKER_01", "start_time": 0, "end_time": 4,
                "text": "Asha, can you send the survey report by Friday?"},
    "SEG_002": {"segment_id": "SEG_002", "speaker_id": "SPEAKER_02", "start_time": 4, "end_time": 7,
                "text": "Yes, I will send it by Friday."},
}
TEXT = " ".join(s["text"] for s in SEGS.values())


def test_evidence_valid_invalid_and_relinked():
    assert ev.validate_evidence(["SEG_001"], None, SEGS) == (["SEG_001"], [])
    valid, flags = ev.validate_evidence(["SEG_999"], "I will send it by Friday", SEGS)
    assert valid == ["SEG_002"] and "evidence_relinked" in flags and "invalid_segment_reference" in flags
    valid, flags = ev.validate_evidence([], "completely unrelated words here", SEGS)
    assert valid == [] and "no_evidence" in flags


def test_owner_rules():
    names = {"SPEAKER_01": "Ravi", "SPEAKER_02": None}
    # owner named in transcript, accepted
    assert ev.validate_owner("Asha", None, "accepted", TEXT, names)[:3] == ("Asha", None, "confirmed")
    # invented owner is dropped
    name, _, status, flags = ev.validate_owner("Bob", None, "accepted", TEXT, names)
    assert name == ev.UNASSIGNED and status == "unassigned" and "owner_not_supported_by_transcript" in flags
    # "the team" is not an owner
    assert ev.validate_owner("the team", None, "accepted", TEXT, names)[0] == ev.UNASSIGNED
    # speaker label resolves to mapped name; proposed stays proposed; unconfirmed identity flagged
    name, spk, status, flags = ev.validate_owner("SPEAKER_01", None, "proposed", TEXT, names)
    assert (name, spk, status) == ("Ravi", "SPEAKER_01", "proposed") and "speaker_identity_unconfirmed" in flags
    assert "speaker_identity_unconfirmed" not in ev.validate_owner("SPEAKER_01", None, "proposed", TEXT, names, {"SPEAKER_01"})[3]


def test_deadline_rules():
    expr, d, status, flags = ev.validate_deadline("by Friday", SEGS["SEG_002"]["text"], TEXT, date(2026, 11, 25))
    assert (expr, d, status) == ("by Friday", date(2026, 11, 27), "confirmed")
    # invented deadline (not in transcript) is removed
    expr, d, status, flags = ev.validate_deadline("by March 3", TEXT, TEXT, date(2026, 11, 25))
    assert expr is None and "deadline_not_in_transcript" in flags
    assert "missing_deadline" in ev.validate_deadline(None, "", TEXT, date(2026, 11, 25))[3]


def test_duplicates_and_contradictions():
    items = [{"description": "Send the survey report", "owner_name": "Asha", "deadline_date": date(2026, 11, 27)},
             {"description": "Send the survey report.", "owner_name": "Asha", "deadline_date": date(2026, 11, 27)},
             {"description": "Send survey report to client", "owner_name": "Ravi", "deadline_date": date(2026, 12, 1)}]
    assert ev.find_duplicates(items) == {1: 0}
    kinds = {k for _, _, k in ev.find_contradictions(items)}
    assert {"different_owners", "different_deadlines"} <= kinds


def test_confidence_penalties():
    assert ev.adjust_confidence(0.9, ["no_evidence"]) == 0.3
    assert ev.adjust_confidence(0.9, []) == 0.9


def test_wer_cer_rouge():
    assert metrics.wer("the cat sat", "the cat sat") == 0
    assert metrics.wer("the cat sat", "the bat sat") == pytest.approx(1 / 3)
    assert metrics.cer("abc", "abd") == pytest.approx(1 / 3)
    assert metrics.rouge_n("the cat sat on the mat", "the cat sat", 1) > 0.6
    assert metrics.rouge_l("a b c d", "a c d") > 0.8


def test_action_metrics():
    ref = [{"description": "Send survey report", "owner": "Asha", "deadline": "2026-11-27", "evidence": ["SEG_002"]},
           {"description": "Book the venue", "owner": None, "deadline": None, "evidence": ["SEG_009"]}]
    pred = [{"description": "Send the survey report", "owner": "Asha", "deadline": "2026-11-27", "evidence": ["SEG_002"]},
            {"description": "Write a blog post", "owner": "Ravi", "deadline": None, "evidence": []}]
    m = metrics.action_metrics(ref, pred)
    assert m["precision"] == 0.5 and m["recall"] == 0.5
    assert m["owner_accuracy"] == 1.0 and m["deadline_accuracy"] == 1.0
    assert m["unsupported_commitment_rate"] == 0.5


def test_dependency_metrics_and_consistency():
    assert metrics.dependency_metrics([("b", "a")], [("b", "a"), ("c", "a")])["precision"] == 0.5
    assert metrics.deadline_consistency({"a": date(2026, 1, 2), "b": date(2026, 1, 1)}, [("b", "a")]) == 0.0


def test_prompts_load_with_versions():
    for name in ("meeting_summary", "minutes_merge", "decision_extraction", "action_extraction", "roadmap_generation"):
        p = load_prompt(name)
        assert p.version and p.system and "$" in p.user


def test_extract_json_and_retry_on_invalid_output():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! {"a": 2} hope that helps') == {"a": 2}

    class Flaky(LLMClient):
        provider = "test"

        def __init__(self):
            super().__init__("m", max_retries=1)
            self.calls = 0

        def chat(self, system, user, json_schema=None):
            self.calls += 1
            return '{"action_items": [{"description": 5}]}' if self.calls == 1 else '{"action_items": []}'

    client = Flaky()
    assert client.generate_json("s", "u", LLMActions).action_items == [] and client.calls == 2

    class Broken(Flaky):
        def chat(self, system, user, json_schema=None):
            return "not json"

    with pytest.raises(LLMError):
        Broken().generate_json("s", "u", LLMActions)
