from ai.asr.base import ASRResult, ASRSegment, SpeakerTurn, Word
from backend.services.alignment_service import align, speaker_stats


def _asr(words):
    return ASRResult(language="en", language_probability=1.0, duration=20, model="test",
                     segments=[ASRSegment(start=words[0][0], end=words[-1][1], text="",
                                          words=[Word(s, e, " " + w, 0.9) for s, e, w in words])])


def test_splits_whisper_segment_at_speaker_change():
    asr = _asr([(0.0, 0.5, "Hello"), (0.5, 1.0, "there."), (1.2, 1.6, "Hi"), (1.6, 2.0, "back.")])
    turns = [SpeakerTurn(0.0, 1.1, "spk_b"), SpeakerTurn(1.1, 2.5, "spk_a")]
    segs = align(asr, turns)
    assert [(s["speaker_id"], s["text"]) for s in segs] == [("SPEAKER_01", "Hello there."), ("SPEAKER_02", "Hi back.")]
    assert segs[0]["segment_id"] == "SEG_001" and segs[1]["start_time"] == 1.2


def test_without_diarization_uses_single_speaker_and_splits_on_pauses():
    asr = _asr([(0.0, 0.5, "One."), (5.0, 5.5, "Two.")])
    segs = align(asr, [])
    assert {s["speaker_id"] for s in segs} == {"SPEAKER_01"}
    assert len(segs) == 2


def test_word_in_gap_takes_nearest_turn():
    asr = _asr([(0.0, 0.4, "a"), (2.05, 2.2, "b")])
    turns = [SpeakerTurn(0.0, 0.5, "x"), SpeakerTurn(2.3, 3.0, "y")]
    segs = align(asr, turns)
    assert segs[-1]["speaker_id"] == "SPEAKER_02"


def test_speaker_stats():
    stats = speaker_stats([{"speaker_id": "A", "start_time": 0, "end_time": 2},
                           {"speaker_id": "A", "start_time": 3, "end_time": 4}])
    assert stats == {"A": 3}
