"""Sign-in for the web UI (only enforced when MI_UI_PASSWORD or MI_API_KEY is set)."""
from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from backend.core import security
from backend.core.errors import AppError

router = APIRouter(tags=["auth"])


class LoginIn(BaseModel):
    password: str


def _is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


@router.get("/auth/status")
def auth_status(request: Request):
    return {"auth_required": security.auth_required(),
            "authenticated": security.is_authenticated(request, request.headers.get("x-api-key"))}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response):
    ip = request.client.host if request.client else "unknown"
    security.throttle(ip)
    if security.auth_required() and not security.check_password(body.password):
        security.record_failure(ip)
        raise AppError("Wrong password", code="wrong_password", status_code=401)
    token, max_age = security.make_session_token()
    response.set_cookie(security.COOKIE_NAME, token, max_age=max_age, httponly=True, samesite="lax",
                        secure=_is_https(request), path="/")
    return {"authenticated": True}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(security.COOKIE_NAME, path="/")
    return {"authenticated": False}
