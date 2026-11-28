"""Configuration loading.

Precedence (lowest to highest):
  1. configs/settings.yaml and configs/models.yaml
  2. environment variables (MI_*, also read from a local .env file)
  3. runtime overrides saved from the Settings page (storage/runtime_config.json)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

ROOT_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path(os.getenv("MI_CONFIG_DIR", str(ROOT_DIR / "configs")))


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader; never overrides variables already set. MI_ENV_FILE points elsewhere (desktop app)."""
    path = path or Path(os.getenv("MI_ENV_FILE") or ROOT_DIR / ".env")
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


class ASRConfig(BaseModel):
    provider: str = "faster_whisper"
    model: str = "large-v3-turbo"
    device: str = "auto"
    compute_type: str = "int8"
    beam_size: int = 5
    vad_filter: bool = True
    condition_on_previous_text: bool = False
    language: str | None = None
    cpu_threads: int = 0


class DiarizationConfig(BaseModel):
    enabled: bool = True
    provider: str = "pyannote"
    model: str = "pyannote/speaker-diarization-community-1"
    device: str = "auto"


class LLMConfig(BaseModel):
    provider: str = "ollama"
    model: str = "qwen3.5:4b"
    base_url: str = "http://localhost:11434"
    api_key: str | None = None
    temperature: float = 0.1
    num_ctx: int = 32768
    think: bool | None = False
    timeout_s: int = 900
    keep_alive: str = "5m"
    max_chunk_chars: int = 40000
    max_retries: int = 2


class EmbeddingConfig(BaseModel):
    enabled: bool = False
    model: str = "nomic-embed-text"


class AppConfig(BaseModel):
    storage_dir: str = "storage"
    database_url: str | None = None
    max_upload_mb: int = 4096
    delete_media_after_days: int = 0
    api_key: str | None = None
    ui_password: str | None = None
    session_secret: str | None = None
    session_days: int = 7
    allow_external_llm: bool = False
    allow_path_import: bool = False
    sync_jobs: bool = False
    overload_threshold: int = 5
    log_level: str = "INFO"


class Settings(BaseModel):
    app: AppConfig = AppConfig()
    asr: ASRConfig = ASRConfig()
    diarization: DiarizationConfig = DiarizationConfig()
    llm: LLMConfig = LLMConfig()
    embeddings: EmbeddingConfig = EmbeddingConfig()

    @property
    def storage_path(self) -> Path:
        p = Path(self.app.storage_dir)
        return p if p.is_absolute() else ROOT_DIR / p

    @property
    def database_url(self) -> str:
        if self.app.database_url:
            return self.app.database_url
        return f"sqlite:///{self.storage_path / 'meeting_intelligence.db'}"


# env var -> (section, key)
ENV_MAP: dict[str, tuple[str, str]] = {
    "MI_STORAGE_DIR": ("app", "storage_dir"),
    "MI_DATABASE_URL": ("app", "database_url"),
    "MI_MAX_UPLOAD_MB": ("app", "max_upload_mb"),
    "MI_DELETE_MEDIA_AFTER_DAYS": ("app", "delete_media_after_days"),
    "MI_API_KEY": ("app", "api_key"),
    "MI_UI_PASSWORD": ("app", "ui_password"),
    "MI_SESSION_SECRET": ("app", "session_secret"),
    "MI_ALLOW_EXTERNAL_LLM": ("app", "allow_external_llm"),
    "MI_ALLOW_PATH_IMPORT": ("app", "allow_path_import"),
    "MI_SYNC_JOBS": ("app", "sync_jobs"),
    "MI_OVERLOAD_THRESHOLD": ("app", "overload_threshold"),
    "MI_LOG_LEVEL": ("app", "log_level"),
    "MI_ASR_PROVIDER": ("asr", "provider"),
    "MI_ASR_MODEL": ("asr", "model"),
    "MI_ASR_DEVICE": ("asr", "device"),
    "MI_ASR_COMPUTE_TYPE": ("asr", "compute_type"),
    "MI_ASR_LANGUAGE": ("asr", "language"),
    "MI_DIARIZATION_ENABLED": ("diarization", "enabled"),
    "MI_DIARIZATION_PROVIDER": ("diarization", "provider"),
    "MI_DIARIZATION_DEVICE": ("diarization", "device"),
    "MI_LLM_PROVIDER": ("llm", "provider"),
    "MI_LLM_MODEL": ("llm", "model"),
    "MI_LLM_BASE_URL": ("llm", "base_url"),
    "MI_LLM_API_KEY": ("llm", "api_key"),
    "MI_LLM_NUM_CTX": ("llm", "num_ctx"),
    "MI_LLM_THINK": ("llm", "think"),
    "MI_LLM_TIMEOUT_S": ("llm", "timeout_s"),
    "MI_EMBEDDINGS_ENABLED": ("embeddings", "enabled"),
    "MI_EMBEDDINGS_MODEL": ("embeddings", "model"),
}

# Only these keys may be changed from the UI at runtime.
RUNTIME_EDITABLE: dict[str, set[str]] = {
    "asr": {"model", "language", "beam_size", "compute_type"},
    "diarization": {"enabled"},
    "llm": {"provider", "model", "base_url", "temperature", "num_ctx", "think"},
    "embeddings": {"enabled", "model"},
}


def _read_yaml(name: str) -> dict[str, Any]:
    path = CONFIG_DIR / name
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text()) or {}


def _deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def runtime_config_path(storage_path: Path) -> Path:
    return storage_path / "runtime_config.json"


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = _build_settings()
    return _settings


def reload_settings() -> Settings:
    global _settings
    _settings = None
    return get_settings()


def _build_settings() -> Settings:
    load_dotenv()
    data = _deep_merge(_read_yaml("settings.yaml"), _read_yaml("models.yaml"))
    for env, (section, key) in ENV_MAP.items():
        if env in os.environ:
            value: Any = os.environ[env]
            if value == "" or value.lower() in {"null", "none"}:
                value = None
            data.setdefault(section, {})[key] = value
    # drop None for non-nullable fields so defaults apply
    base = Settings.model_validate(_strip_invalid_nones(data))
    rt_path = runtime_config_path(base.storage_path)
    if rt_path.exists():
        try:
            overrides = json.loads(rt_path.read_text())
            data = _deep_merge(data, overrides)
        except json.JSONDecodeError:
            pass
    return Settings.model_validate(_strip_invalid_nones(data))


_NULLABLE = {("app", "database_url"), ("app", "api_key"), ("app", "ui_password"), ("app", "session_secret"), ("asr", "language"), ("llm", "api_key"), ("llm", "think")}


def _strip_invalid_nones(data: dict) -> dict:
    out: dict = {}
    for section, values in data.items():
        if not isinstance(values, dict):
            continue
        out[section] = {k: v for k, v in values.items() if v is not None or (section, k) in _NULLABLE}
    return out


def save_runtime_overrides(changes: dict[str, dict[str, Any]]) -> Settings:
    settings = get_settings()
    path = runtime_config_path(settings.storage_path)
    current: dict = {}
    if path.exists():
        try:
            current = json.loads(path.read_text())
        except json.JSONDecodeError:
            current = {}
    for section, values in changes.items():
        allowed = RUNTIME_EDITABLE.get(section, set())
        for key, value in (values or {}).items():
            if key in allowed:
                current.setdefault(section, {})[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2))
    return reload_settings()


def is_local_url(url: str) -> bool:
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal", "ollama"}
