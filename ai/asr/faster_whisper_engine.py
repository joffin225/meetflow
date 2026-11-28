"""faster-whisper (CTranslate2) speech recognition with word timestamps."""
from __future__ import annotations

import gc

from ai.asr.audio import load_wav_mono
from ai.asr.base import ASREngine, ASRResult, ASRSegment, ProgressFn, Word
from backend.core.config import ASRConfig


class FasterWhisperEngine(ASREngine):
    name = "faster_whisper"

    def __init__(self, cfg: ASRConfig):
        self.cfg = cfg
        self._model = None

    def _device(self) -> str:
        if self.cfg.device != "auto":
            return self.cfg.device
        try:
            import ctranslate2

            return "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:  # noqa: BLE001
            return "cpu"

    def load(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            device = self._device()
            compute = self.cfg.compute_type
            if device == "cpu" and compute == "float16":
                compute = "int8"  # float16 is not supported on CPU
            self._model = WhisperModel(self.cfg.model, device=device, compute_type=compute,
                                       cpu_threads=self.cfg.cpu_threads or 0)
        return self._model

    @staticmethod
    def _audio_input(audio_path: str):
        """Pass the preprocessed 16 kHz WAV as samples: avoids faster-whisper's PyAV decoding, whose API changes
        between PyAV releases. Anything else is handed over as a path."""
        if str(audio_path).lower().endswith(".wav"):
            try:
                audio, sr = load_wav_mono(audio_path)
                if sr == 16000:
                    return audio
            except (ValueError, OSError, EOFError):
                pass
        return audio_path

    def transcribe(self, audio_path: str, language: str | None = None, progress: ProgressFn | None = None) -> ASRResult:
        model = self.load()
        segments_iter, info = model.transcribe(
            self._audio_input(audio_path),
            language=language or self.cfg.language,
            beam_size=self.cfg.beam_size,
            vad_filter=self.cfg.vad_filter,
            word_timestamps=True,
            condition_on_previous_text=self.cfg.condition_on_previous_text,
        )
        duration = float(info.duration or 0) or None
        segments: list[ASRSegment] = []
        for seg in segments_iter:
            words = [Word(start=float(w.start), end=float(w.end), word=w.word, probability=float(w.probability))
                     for w in (seg.words or [])]
            segments.append(ASRSegment(start=float(seg.start), end=float(seg.end), text=seg.text.strip(),
                                       words=words, avg_logprob=float(seg.avg_logprob)))
            if progress and duration:
                progress(min(seg.end / duration, 1.0), f"Transcribed {seg.end:.0f}s of {duration:.0f}s")
        return ASRResult(language=info.language, language_probability=float(info.language_probability or 0),
                         duration=duration, model=f"faster-whisper/{self.cfg.model}", segments=segments)

    def release(self) -> None:
        self._model = None
        gc.collect()
