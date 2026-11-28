"""Web UI is served by the API, and sign-in is enforced once a password is configured."""
from __future__ import annotations

import os

import pytest


@pytest.fixture()
def password(client):
    from backend.core.config import reload_settings

    os.environ["MI_UI_PASSWORD"] = "s3cret"
    reload_settings()
    client.cookies.clear()
    yield "s3cret"
    os.environ["MI_UI_PASSWORD"] = ""
    reload_settings()
    client.cookies.clear()


def test_web_app_is_served_with_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "MeetFlow" in r.text and "assets/js/app.js" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/assets/js/core.js").status_code == 200


def test_open_access_when_no_password(client):
    assert client.get("/auth/status").json() == {"auth_required": False, "authenticated": True}
    assert client.get("/projects").status_code == 200


def test_password_protects_api_and_cookie_grants_access(client, password):
    assert client.get("/projects").status_code == 401
    health = client.get("/system/health").json()
    assert "checks" not in health  # no system details for anonymous callers
    assert client.post("/auth/login", json={"password": "nope"}).status_code == 401
    r = client.post("/auth/login", json={"password": password})
    assert r.status_code == 200
    assert "httponly" in r.headers["set-cookie"].lower()
    assert client.get("/projects").status_code == 200
    assert "checks" in client.get("/system/health").json()
    client.post("/auth/logout")
    client.cookies.clear()
    assert client.get("/projects").status_code == 401


def test_api_key_header_still_works(client, password):
    from backend.core.config import reload_settings

    os.environ["MI_API_KEY"] = "key-123"
    reload_settings()
    try:
        assert client.get("/projects", headers={"X-API-Key": "key-123"}).status_code == 200
        assert client.get("/projects", headers={"X-API-Key": "wrong"}).status_code == 401
    finally:
        os.environ["MI_API_KEY"] = ""
        reload_settings()


def test_tampered_session_cookie_is_rejected(client, password):
    from backend.core.security import COOKIE_NAME, make_session_token, session_valid

    token, _ = make_session_token()
    assert session_valid(token)
    version, expires, sig = token.split(".")
    assert not session_valid(f"{version}.{int(expires) + 999999}.{sig}")
    client.cookies.set(COOKIE_NAME, "v1.9999999999.deadbeef")
    assert client.get("/projects").status_code == 401
