"""Media ingestion with FFmpeg: validation, audio extraction from video, conversion for ASR."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import BinaryIO

from backend.core.config import get_settings
from backend.core.errors import ServiceUnavailable, ValidationFailed

AUDIO_EXTENSIONS = {"wav", "mp3", "m4a", "flac", "aac", "ogg", "opus"}
VIDEO_EXTENSIONS = {"mp4", "mov", "mkv", "webm"}
SUPPORTED_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


def storage_dir(kind: str, meeting_id: str) -> Path:
    p = get_settings().storage_path / kind / meeting_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_filename(name: str) -> str:
    name = Path(name or "upload").name
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip() or "upload"
    return name[:200]


def extension_of(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


def check_extension(name: str) -> str:
    ext = extension_of(name)
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValidationFailed(f"Unsupported file type '.{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
                               code="unsupported_format")
    return ext


def save_upload(fileobj: BinaryIO, filename: str, meeting_id: str) -> tuple[Path, int]:
    limit = get_settings().app.max_upload_mb * 1024 * 1024
    dest = storage_dir("uploads", meeting_id) / safe_filename(filename)
    size = 0
    with dest.open("wb") as out:
        while chunk := fileobj.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                out.close()
                dest.unlink(missing_ok=True)
                raise ValidationFailed(f"File exceeds the {limit // (1024 * 1024)} MB upload limit", code="file_too_large")
            out.write(chunk)
    return dest, size


def copy_local_file(src: Path, meeting_id: str) -> tuple[Path, int]:
    dest = storage_dir("uploads", meeting_id) / safe_filename(src.name)
    shutil.copy2(src, dest)
    return dest, dest.stat().st_size


def ffmpeg_exe() -> str | None:
    """System FFmpeg if installed, otherwise the static build shipped in the imageio-ffmpeg package (desktop app)."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - package missing or binary unavailable
        return None


def _probe_available() -> bool:
    if shutil.which("ffprobe"):
        return True
    try:
        import av  # noqa: F401  (PyAV bundles FFmpeg's libraries; installed with faster-whisper)

        return True
    except ImportError:
        return False


def ffmpeg_status() -> dict:
    exe = ffmpeg_exe()
    return {"ok": bool(exe and _probe_available()),
            "source": "system" if shutil.which("ffmpeg") else ("bundled" if exe else "missing")}


def _require_ffmpeg() -> str:
    exe = ffmpeg_exe()
    if not exe:
        raise ServiceUnavailable("FFmpeg not found. Install it (macOS: brew install ffmpeg) or pip install imageio-ffmpeg.",
                                 code="ffmpeg_missing")
    return exe


def _probe_with_av(path: Path) -> dict:
    """Same shape as ffprobe's JSON (the parts we use), via PyAV."""
    import av

    try:
        with av.open(str(path)) as c:
            streams = []
            for s in c.streams:
                attached = 1 if s.type == "video" and getattr(s, "disposition", 0) and \
                    "attached_pic" in str(getattr(s, "disposition", "")).lower() else 0
                streams.append({"codec_type": s.type, "disposition": {"attached_pic": attached}})
            duration = c.duration / 1_000_000 if c.duration else None
            if not duration:
                durs = [float(s.duration * s.time_base) for s in c.streams if s.duration and s.time_base]
                duration = max(durs) if durs else None
            return {"streams": streams, "format": {"duration": duration, "format_name": c.format.name,
                                                   "size": path.stat().st_size}}
    except (av.error.FFmpegError, OSError, ValueError) as exc:
        raise ValidationFailed(f"File could not be read as media (corrupt or unsupported): {exc}"[:400],
                               code="invalid_media") from exc


def probe(path: Path) -> dict:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        try:
            return _probe_with_av(path)
        except ImportError as exc:
            raise ServiceUnavailable("ffprobe not found. Install FFmpeg (macOS: brew install ffmpeg).",
                                     code="ffmpeg_missing") from exc
    cmd = [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise ValidationFailed(f"File could not be read as media (corrupt or unsupported): {res.stderr.strip()[:300]}",
                               code="invalid_media")
    return json.loads(res.stdout or "{}")


def media_info(path: Path) -> dict:
    data = probe(path)
    streams = data.get("streams", [])
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    has_video = any(s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1 for s in streams)
    duration = float(data.get("format", {}).get("duration") or 0) or None
    if not has_audio:
        raise ValidationFailed("The file has no audio track", code="no_audio")
    if not duration or duration < 0.5:
        raise ValidationFailed("The recording is empty or too short", code="empty_media")
    return {"duration_s": duration, "has_audio": has_audio, "has_video": has_video,
            "format_name": data.get("format", {}).get("format_name"), "size_bytes": int(data.get("format", {}).get("size") or 0)}


def _ffmpeg(args: list[str]) -> None:
    res = subprocess.run([_require_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *args],
                         capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {res.stderr.strip()[:500]}")


def extract_audio(video_path: Path, meeting_id: str) -> Path:
    dest = storage_dir("audio", meeting_id) / "extracted.wav"
    _ffmpeg(["-i", str(video_path), "-vn", "-map", "0:a:0", "-c:a", "pcm_s16le", str(dest)])
    return dest


def preprocess_audio(src: Path, meeting_id: str) -> tuple[Path, Path | None]:
    """16 kHz mono 16-bit PCM WAV for ASR/diarization, plus a small MP3 preview for playback."""
    out_dir = storage_dir("audio", meeting_id)
    wav = out_dir / "audio_16k.wav"
    _ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
    preview: Path | None = out_dir / "preview.mp3"
    try:
        _ffmpeg(["-i", str(wav), "-ac", "1", "-b:a", "48k", str(preview)])
    except RuntimeError:
        preview = None
    return wav, preview


def delete_meeting_files(meeting_id: str, *, media_only: bool = False) -> None:
    root = get_settings().storage_path
    kinds = ["uploads", "audio"] if media_only else ["uploads", "audio", "transcripts", "exports"]
    for kind in kinds:
        shutil.rmtree(root / kind / meeting_id, ignore_errors=True)
