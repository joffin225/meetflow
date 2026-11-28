"""Read the preprocessed 16 kHz mono 16-bit WAV straight into memory (no FFmpeg/PyAV decoding needed)."""
from __future__ import annotations

import wave

import numpy as np


def load_wav_mono(path: str) -> tuple[np.ndarray, int]:
    """Return (float32 samples in [-1, 1], sample_rate). Raises ValueError for anything but 16-bit PCM WAV."""
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())
    if width != 2:
        raise ValueError("Expected 16-bit PCM WAV (run audio preprocessing first)")
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio, sr
