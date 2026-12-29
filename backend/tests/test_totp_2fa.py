"""TOTP two-factor authentication: secret handling, login challenge, management API."""

from __future__ import annotations

import httpx
import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI

from app.gateway.auth import login_throttle
from app.gateway.auth.errors import AuthErrorCode
from app.gateway.auth.models import User
from app.gateway.auth.password import hash_password
from harbor.config.credentials_key import CredentialsCipher
from harbor.persistence.login_throttle import MemoryLoginThrottleStore


@pytest.fixture(autouse=True)
def _cipher(monkeypatch):
    from app.gateway.auth import totp

    cipher = CredentialsCipher.from_keys([Fernet.generate_key()])
    monkeypatch.setattr(totp, "get_credentials_cipher", lambda: cipher)
    return cipher


@pytest.fixture(autouse=True)
def _throttle():
    store = MemoryLoginThrottleStore()
    login_throttle.install_login_throttle_store(store)
    try:
        yield store
    finally:
        login_throttle.reset_login_throttle_store()


def test_totp_secret_roundtrip_and_verification():
    from app.gateway.auth import totp

    secret = totp.generate_totp_secret()
    encrypted = totp.encrypt_totp_secret(secret)
    assert encrypted != secret
    assert totp.decrypt_totp_secret(encrypted) == secret
    assert totp.verify_totp_code(secret, pyotp.TOTP(secret).now())
    assert not totp.verify_totp_code(secret, "000000")
    assert not totp.verify_totp_code(secret, "not-a-code")
    assert totp.decrypt_totp_secret("fernet:v2:broken") is None


@pytest.mark.asyncio
async def test_login_requires_totp_after_password(monkeypatch):
    from app.gateway.routers import auth as auth_router

    secret = pyotp.random_base32(length=32)
    encrypted = auth_router.encrypt_totp_secret(secret)
    user = User(id="00000000-0000-0000-0000-000000000001", email="a@example.com", password_hash=hash_password("StrongPwd123!"), totp_enabled=True, totp_secret=encrypted)

    class _Provider:
        async def authenticate(self, credentials):
            return user if credentials["password"] == "StrongPwd123!" else None

    monkeypatch.setattr(auth_router, "get_local_provider", lambda: _Provider())
    app = FastAPI()
    app.include_router(auth_router.router)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        missing = await client.post("/api/v1/auth/login/local", data={"username": user.email, "password": "StrongPwd123!"})
        assert missing.status_code == 401
        assert missing.json()["detail"]["code"] == AuthErrorCode.TOTP_REQUIRED
        wrong = await client.post("/api/v1/auth/login/local", data={"username": user.email, "password": "StrongPwd123!", "totp_code": "000000"})
        assert wrong.status_code == 401
        assert wrong.json()["detail"]["code"] == AuthErrorCode.INVALID_TOTP
        good = await client.post("/api/v1/auth/login/local", data={"username": user.email, "password": "StrongPwd123!", "totp_code": pyotp.TOTP(secret).now()})
        assert good.status_code == 200


@pytest.mark.asyncio
async def test_totp_management_endpoints(monkeypatch):
    from app.gateway.auth import totp
    from app.gateway.routers import auth as auth_router

    user = User(id="00000000-0000-0000-0000-000000000002", email="b@example.com", password_hash=hash_password("StrongPwd123!"))

    class _Provider:
        async def update_totp(self, user_id, *, secret, enabled):
            user.totp_secret = secret
            user.totp_enabled = enabled
            return user

    monkeypatch.setattr(auth_router, "get_local_provider", lambda: _Provider())

    async def _current_user(request):
        return user

    monkeypatch.setattr(auth_router, "get_current_user_from_request", _current_user)
    from app.gateway.auth_disabled import AUTH_SOURCE_SESSION

    app = FastAPI()
    app.include_router(auth_router.router)

    @app.middleware("http")
    async def _mark_session(request, call_next):
        request.state.auth_source = AUTH_SOURCE_SESSION
        return await call_next(request)

    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
        status = await client.get("/api/v1/auth/2fa/status")
        assert status.json() == {"enabled": False}
        setup = await client.post("/api/v1/auth/2fa/setup")
        assert setup.status_code == 200
        payload = setup.json()
        assert payload["otpauth_uri"].startswith("otpauth://totp/")
        code = pyotp.TOTP(payload["secret"]).now()
        assert (await client.post("/api/v1/auth/2fa/enable", json={"code": "000000"})).status_code == 400
        enabled = await client.post("/api/v1/auth/2fa/enable", json={"code": code})
        assert enabled.status_code == 200 and enabled.json() == {"enabled": True}
        assert user.totp_enabled is True
        assert user.totp_secret != payload["secret"]
        assert totp.decrypt_totp_secret(user.totp_secret) == payload["secret"]
        bad_disable = await client.post("/api/v1/auth/2fa/disable", json={"password": "wrong"})
        assert bad_disable.status_code == 400
        assert bad_disable.json()["detail"]["code"] == AuthErrorCode.INVALID_CREDENTIALS
        disabled = await client.post("/api/v1/auth/2fa/disable", json={"password": "StrongPwd123!"})
        assert disabled.status_code == 200 and disabled.json() == {"enabled": False}
        assert user.totp_secret is None
