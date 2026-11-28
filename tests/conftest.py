"""Test setup: fake ASR/diarization/LLM providers, inline jobs, and a throwaway storage folder per test session."""
from __future__ import annotations

import math
import os
import struct
import sys
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session", autouse=True)
def _env(tmp_path_factory):
    storage = tmp_path_factory.mktemp("storage")
    os.environ.update({
        "MI_STORAGE_DIR": str(storage),
        "MI_DATABASE_URL": f"sqlite:///{storage / 'test.db'}",
        "MI_SYNC_JOBS": "true",
        "MI_ASR_PROVIDER": "fake",
        "MI_DIARIZATION_PROVIDER": "fake",
        "MI_DIARIZATION_ENABLED": "true",
        "MI_LLM_PROVIDER": "fake",
        "MI_API_KEY": "",
        "MI_ALLOW_PATH_IMPORT": "true",
    })
    from backend.core.config import reload_settings
    from database.connection import reset_engine

    reload_settings()
    reset_engine()
    yield storage


@pytest.fixture(scope="session")
def sample_wav(tmp_path_factory) -> Path:
    """A 6-second 440 Hz tone; the fake ASR ignores the content but FFmpeg must accept the file."""
    path = tmp_path_factory.mktemp("media") / "sample_meeting.wav"
    sr = 16000
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / sr))) for i in range(sr * 6))
        wf.writeframes(frames)
    return path


@pytest.fixture(scope="session")
def client(_env):
    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as c:
        yield c
