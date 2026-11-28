"""Access control.

Nothing is required on a personal machine. As soon as MI_UI_PASSWORD or MI_API_KEY is set (any shared or cloud
deployment) every API call must carry either:
  * an `X-API-Key` header (scripts, integrations), or
  * the signed, HttpOnly session cookie the web UI receives after signing in with the password.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from collections import defaultdict, deque

from fastapi import Header, Request

from backend.core.config import get_settings
from backend.core.errors import AppError

COOKIE_NAME = "meetflow_session"
_FAILED: dict[str, deque] = defaultdict(deque)
MAX_FAILED_PER_5_MIN = 10


def auth_required() -> bool:
    app = get_settings().app
    return bool(app.ui_password or app.api_key)


def _secret() -> bytes:
    app = get_settings().app
    if app.session_secret:
        return app.session_secret.encode()
    # Derived from the credentials, so changing the password signs everyone out.
    return hashlib.sha256(f"meetflow|{app.ui_password or ''}|{app.api_key or ''}".encode()).digest()


def make_session_token(now: float | None = None) -> tuple[str, int]:
    max_age = get_settings().app.session_days * 86400
    expires = int((now or time.time()) + max_age)
    sig = hmac.new(_secret(), f"v1.{expires}".encode(), hashlib.sha256).hexdigest()
    return f"v1.{expires}.{sig}", max_age


def session_valid(token: str | None) -> bool:
    if not token:
        return False
    try:
        version, expires, sig = token.split(".")
        if version != "v1" or int(expires) < time.time():
            return False
    except ValueError:
        return False
    expected = hmac.new(_secret(), f"v1.{expires}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def check_password(password: str) -> bool:
    app = get_settings().app
    candidates = [c for c in (app.ui_password, app.api_key) if c]
    return any(hmac.compare_digest(password.encode(), c.encode()) for c in candidates)


def throttle(client_ip: str) -> None:
    """Slow down password guessing: at most 10 failed sign-ins per client every 5 minutes."""
    q, now = _FAILED[client_ip], time.time()
    while q and q[0] < now - 300:
        q.popleft()
    if len(q) >= MAX_FAILED_PER_5_MIN:
        raise AppError("Too many failed sign-in attempts. Wait a few minutes and try again.",
                       code="too_many_attempts", status_code=429)


def record_failure(client_ip: str) -> None:
    _FAILED[client_ip].append(time.time())


def is_authenticated(request: Request, x_api_key: str | None = None) -> bool:
    if not auth_required():
        return True
    key = get_settings().app.api_key
    if key and x_api_key and hmac.compare_digest(x_api_key, key):
        return True
    return session_valid(request.cookies.get(COOKIE_NAME))


def require_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    if not is_authenticated(request, x_api_key):
        raise AppError("Sign in first (or send a valid X-API-Key header)", code="unauthorized", status_code=401)
