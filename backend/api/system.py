from __future__ import annotations

import importlib.util
import os
import shutil
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.llm.factory import llm_is_local
from backend.core.config import get_settings, save_runtime_overrides
from backend.core.errors import ServiceUnavailable, ValidationFailed
from backend.schemas.api import ConfigUpdate
from backend.services.media_service import delete_meeting_files, ffmpeg_status
from database.connection import get_db
from database.models import Meeting

router = APIRouter(tags=["system"])
public_router = APIRouter(tags=["system"])

ASR_MODELS = ["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo", "distil-large-v3"]


def _llm_health() -> dict:
    s = get_settings()
    try:
        from ai.llm.factory import get_llm

        return get_llm(s).health()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "provider": s.llm.provider, "model": s.llm.model, "message": str(exc)}


@public_router.get("/system/health")
def health(request: Request):
    """Liveness + dependency checks. Public so load balancers can call it; details only for signed-in users."""
    from backend.core.security import is_authenticated

    s = get_settings()
    disk = shutil.disk_usage(s.storage_path if s.storage_path.exists() else ".")
    checks = {
        "ffmpeg": ffmpeg_status(),
        "asr": {"ok": s.asr.provider == "fake" or bool(importlib.util.find_spec("faster_whisper")),
                "provider": s.asr.provider, "model": s.asr.model},
        "diarization": {"ok": (not s.diarization.enabled) or s.diarization.provider == "fake"
                        or bool(importlib.util.find_spec("pyannote.audio")),
                        "enabled": s.diarization.enabled, "model": s.diarization.model,
                        "hf_token": bool(os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
                                         or os.path.exists(os.path.expanduser("~/.cache/huggingface/token")))},
        "llm": {**_llm_health(), "local": llm_is_local(s)},
        "storage": {"ok": disk.free > 2 * 1024**3, "free_gb": round(disk.free / 1024**3, 1)},
    }
    from backend.version import APP_NAME, VERSION

    ok = all(c.get("ok") for c in checks.values())
    if not is_authenticated(request, request.headers.get("x-api-key")):
        return {"ok": ok, "app": APP_NAME, "version": VERSION}
    return {"ok": ok, "app": APP_NAME, "version": VERSION, "checks": checks}


@router.get("/system/config")
def get_config():
    s = get_settings()
    data = s.model_dump()
    for secret in ("api_key", "ui_password", "session_secret"):
        data["app"].pop(secret, None)
    data["llm"].pop("api_key", None)
    data["llm_is_local"] = llm_is_local(s)
    data["desktop"] = os.getenv("MI_DESKTOP") == "1"
    data["asr_model_choices"] = ASR_MODELS
    return data


@router.put("/system/config")
def update_config(body: ConfigUpdate):
    save_runtime_overrides(body.model_dump(exclude_none=True))
    return get_config()


class HFTokenIn(BaseModel):
    token: str


@router.post("/system/hf-token")
def save_hf_token(body: HFTokenIn):
    """Connect speaker detection: verify a Hugging Face token can access the gated pyannote model, then store it
    where huggingface_hub looks for it (~/.cache/huggingface/token)."""
    token = body.token.strip()
    if not token.startswith("hf_"):
        raise ValidationFailed("That doesn't look like a Hugging Face token (it starts with hf_)", code="invalid_token")
    try:
        import huggingface_hub as hf
    except ImportError as exc:
        raise ServiceUnavailable("huggingface_hub is not installed") from exc
    model = get_settings().diarization.model
    try:
        user = hf.whoami(token=token).get("name", "")
    except Exception as exc:  # noqa: BLE001 - network or 401
        raise ValidationFailed(f"Hugging Face rejected the token: {str(exc)[:160]}", code="invalid_token") from exc
    try:
        hf.auth_check(model, token=token)
    except Exception as exc:  # noqa: BLE001 - GatedRepoError etc.
        raise ValidationFailed(f"The token works, but access to {model} isn't granted yet. Open the model page on "
                               "Hugging Face, accept the conditions, then try again.", code="model_not_accepted") from exc
    hf.login(token=token, add_to_git_credential=False)
    os.environ["HF_TOKEN"] = token
    return {"ok": True, "user": user}


@router.post("/system/retention/run")
def run_retention(db: Session = Depends(get_db)):
    return {"deleted_media_for": apply_retention(db)}


def apply_retention(db: Session) -> list[str]:
    days = get_settings().app.delete_media_after_days
    if days <= 0:
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = []
    for m in db.scalars(select(Meeting).where(Meeting.media_deleted.is_(False))):
        created = m.created_at if m.created_at.tzinfo else m.created_at.replace(tzinfo=timezone.utc)
        if created < cutoff and m.status not in {"queued", "processing", "analysing"}:
            delete_meeting_files(m.id, media_only=True)
            m.media_deleted, m.media_path, m.audio_path, m.preview_path = True, None, None, None
            deleted.append(m.id)
    db.commit()
    return deleted
