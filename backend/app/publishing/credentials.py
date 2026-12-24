"""Per-user encrypted platform credentials for the publishing domain.

Only adapters in ``credentials`` account mode use this store. Passwords are
encrypted with Harbor's existing deployment credentials cipher
(``HARBOR_CREDENTIALS_KEY`` or the shared ``.credentials_key`` file), never
written in plaintext and never returned by the API.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harbor.config.credentials_key import (
    CredentialsDecryptError,
    CredentialsKeyError,
    get_credentials_cipher,
)

from .adapters.base import PlatformError
from .store import publishing_user_root

logger = logging.getLogger(__name__)
_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _credentials_path(user_id: str) -> Path:
    return publishing_user_root(user_id) / "credentials" / "metaweblog.json"


def _read_record(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("Ignoring unreadable publishing credentials record: %s", path)
        raise PlatformError("平台凭据文件无法读取，请重新填写并保存") from None
    if not isinstance(data, dict):
        raise PlatformError("平台凭据文件格式无效，请重新填写并保存")
    return data


def _write_private_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass


def metaweblog_credentials_meta(user_id: str) -> dict[str, Any] | None:
    """Return non-secret metadata for UI prefill, or None when not configured."""
    path = _credentials_path(user_id)
    record = _read_record(path)
    if record is None:
        return None
    return {
        "endpoint": str(record.get("endpoint") or ""),
        "username": str(record.get("username") or ""),
        "updated_at": str(record.get("updated_at") or ""),
    }


def load_metaweblog_credentials(user_id: str) -> dict[str, Any] | None:
    """Load and decrypt MetaWeblog credentials for adapter use only."""
    path = _credentials_path(user_id)
    record = _read_record(path)
    if record is None:
        return None
    endpoint = str(record.get("endpoint") or "").strip()
    username = str(record.get("username") or "").strip()
    ciphertext = str(record.get("password_ciphertext") or "").strip()
    if not endpoint or not username or not ciphertext:
        raise PlatformError("自建博客凭据不完整，请重新填写")
    try:
        password = get_credentials_cipher().decrypt_text(ciphertext)
    except (CredentialsDecryptError, CredentialsKeyError):
        raise PlatformError("自建博客凭据无法解密，请重新填写并保存") from None
    return {
        "endpoint": endpoint,
        "username": username,
        "password": password,
        "updated_at": str(record.get("updated_at") or ""),
    }


def save_metaweblog_credentials(user_id: str, *, endpoint: str, username: str, password: str) -> dict[str, Any]:
    endpoint = (endpoint or "").strip()
    username = (username or "").strip()
    password = password or ""
    if not endpoint or not username or not password:
        raise PlatformError("endpoint、username、password 都必须填写")
    try:
        ciphertext = get_credentials_cipher().encrypt_text(password)
    except CredentialsKeyError:
        raise PlatformError("Harbor 凭据加密密钥不可用，无法保存平台账号") from None
    now = _now()
    record = {
        "version": 1,
        "platform": "metaweblog",
        "endpoint": endpoint,
        "username": username,
        "password_ciphertext": ciphertext,
        "updated_at": now,
    }
    with _LOCK:
        _write_private_json(_credentials_path(user_id), record)
    return {"endpoint": endpoint, "username": username, "updated_at": now}


def delete_metaweblog_credentials(user_id: str) -> bool:
    with _LOCK:
        try:
            _credentials_path(user_id).unlink()
            return True
        except FileNotFoundError:
            return False
