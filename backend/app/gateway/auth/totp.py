"""TOTP two-factor authentication helpers (RFC 6238 via pyotp)."""

from __future__ import annotations

import logging

import pyotp

from harbor.config.credentials_key import CredentialsDecryptError, get_credentials_cipher

logger = logging.getLogger(__name__)

TOTP_ISSUER = "Harbor"


def generate_totp_secret() -> str:
    return pyotp.random_base32(length=32)


def encrypt_totp_secret(secret: str) -> str:
    return get_credentials_cipher().encrypt_text(secret)


def decrypt_totp_secret(ciphertext: str | None) -> str | None:
    if not ciphertext:
        return None
    try:
        return get_credentials_cipher().decrypt_text(ciphertext)
    except CredentialsDecryptError:
        logger.error("Stored TOTP secret cannot be decrypted with the configured credentials key")
        return None


def verify_totp_code(secret: str | None, code: str) -> bool:
    normalized = "".join(code.split())
    if not secret or len(normalized) != 6 or not normalized.isdigit():
        return False
    return bool(pyotp.TOTP(secret).verify(normalized, valid_window=1))


def build_totp_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=TOTP_ISSUER)
