"""pyannote.audio speaker diarization ("who spoke when").

Audio is passed as an in-memory waveform so the pipeline does not need torchcodec/ffmpeg decoding.
"""
from __future__ import annotations

import gc
import os

import numpy as np

from ai.asr.audio import load_wav_mono as _load_wav
from ai.asr.base import Diarizer, ProgressFn, SpeakerTurn
from backend.core.config import DiarizationConfig


class DiarizationError(RuntimeError):
    pass


def load_wav_mono(path: str) -> tuple[np.ndarray, int]:
    try:
        return _load_wav(path)
    except ValueError as exc:
        raise DiarizationError(str(exc)) from exc


class PyannoteDiarizer(Diarizer):
    name = "pyannote"

    def __init__(self, cfg: DiarizationConfig):
        self.cfg = cfg
        self._pipeline = None

    def _device(self):
        import torch

        if self.cfg.device != "auto":
            return torch.device(self.cfg.device)
        if torch.cuda.is_available():
            return torch.device("cuda")
        if torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")

    def _load(self):
        if self._pipeline is None:
            from pyannote.audio import Pipeline

            token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN") or None
            pipeline = Pipeline.from_pretrained(self.cfg.model, token=token)
            if pipeline is None:
                raise DiarizationError(
                    f"Could not load {self.cfg.model}. Accept the model terms on Hugging Face and set HF_TOKEN.")
            self._pipeline = pipeline
        return self._pipeline

    def diarize(self, wav_path: str, num_speakers: int | None = None, min_speakers: int | None = None,
                max_speakers: int | None = None, progress: ProgressFn | None = None) -> list[SpeakerTurn]:
        import torch

        pipeline = self._load()
        audio, sr = load_wav_mono(wav_path)
        waveform = torch.from_numpy(audio).unsqueeze(0)
        kwargs = {k: v for k, v in {"num_speakers": num_speakers, "min_speakers": min_speakers,
                                     "max_speakers": max_speakers}.items() if v}

        def hook(step_name, step_artifact, file=None, total=None, completed=None):  # noqa: ARG001
            if progress and total:
                progress(min((completed or 0) / total, 1.0), f"Diarization: {step_name}")

        device = self._device()
        try:
            pipeline.to(device)
            output = pipeline({"waveform": waveform, "sample_rate": sr}, hook=hook, **kwargs)
        except Exception:
            if device.type == "cpu":
                raise
            pipeline.to(torch.device("cpu"))  # some ops are unsupported on MPS; fall back
            output = pipeline({"waveform": waveform, "sample_rate": sr}, hook=hook, **kwargs)

        annotation = getattr(output, "exclusive_speaker_diarization", None) or getattr(output, "speaker_diarization", output)
        return [SpeakerTurn(start=float(seg.start), end=float(seg.end), speaker=str(label))
                for seg, _, label in annotation.itertracks(yield_label=True)]

    def release(self) -> None:
        self._pipeline = None
        gc.collect()
        try:
            import torch

            if torch.backends.mps.is_available():
                torch.mps.empty_cache()
        except Exception:  # noqa: BLE001
            pass
