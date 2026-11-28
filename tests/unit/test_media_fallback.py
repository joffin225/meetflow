"""Desktop app path: no system ffprobe -> media is probed with PyAV; same answers as ffprobe."""
from __future__ import annotations

import pytest

from backend.services import media_service


def test_pyav_probe_matches_ffprobe(sample_wav, monkeypatch):
    pytest.importorskip("av")
    via_av = media_service._probe_with_av(sample_wav)
    assert [s["codec_type"] for s in via_av["streams"]] == ["audio"]
    assert via_av["format"]["duration"] == pytest.approx(6.0, abs=0.1)

    real_which = media_service.shutil.which
    monkeypatch.setattr(media_service.shutil, "which", lambda b: None if b == "ffprobe" else real_which(b))
    info = media_service.media_info(sample_wav)
    assert info["has_audio"] and not info["has_video"]
    assert info["duration_s"] == pytest.approx(6.0, abs=0.1)


def test_corrupt_file_is_rejected_without_ffprobe(tmp_path, monkeypatch):
    pytest.importorskip("av")
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not really audio" * 100)
    monkeypatch.setattr(media_service.shutil, "which", lambda b: None)
    with pytest.raises(media_service.ValidationFailed):
        media_service.media_info(bad)
