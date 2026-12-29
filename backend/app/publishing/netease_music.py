"""NetEase Cloud Music daily sign-in and cloud-shell task maintenance.

The account is a logged-in browser session rather than a password login: the
operator exports the music.163.com cookies from the signed-in browser once and
stores them at ``$HARBOR_HOME/netease_music/session.json`` (mode 600). This
module implements the well-known ``weapi`` request encryption (AES-CBC +
RSA) with ``cryptography``, checks the daily sign-in progress, performs today's
sign-in when needed, and collects completed cloud-shell (云贝) task rewards.
It never shares songs, follows strangers, or spends cloud shells.
"""

from __future__ import annotations

import base64
import json
import logging
import random
import string
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

from harbor.config.paths import get_paths

from .jsonio import read_json, write_json
from .store import publishing_user_root

logger = logging.getLogger(__name__)

_CST = ZoneInfo("Asia/Shanghai")
_BASE_URL = "https://music.163.com"
_SIGNIN_MODULE = "1207signin-1207signin"
_MODULUS = (
    "00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7"
    "b725152b3ab17a876aea8a5aa76d2e417629ec4ee341f56135fccf695280"
    "104e0312ecbda92557c93870114af6c9d05c4f7f0c3685b7a46bee255932"
    "575cce10b424d813cfe4875d3e82047b97ddef52741d546b8e289dc6935b"
    "3ece0462db0a22b8e7"
)
_NONCE = b"0CoJUm6Qyw8W8jud"
_IV = b"0102030405060708"
_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_12_5) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/59.0.3071.115 Safari/537.36"
)


class NeteaseMusicError(RuntimeError):
    """Any recoverable failure from the NetEase session or API."""


class NeteaseSessionExpired(NeteaseMusicError):
    """The exported music.163.com session is missing or no longer valid."""


def _aes_encrypt(text: str, key: bytes) -> str:
    padder = PKCS7(128).padder()
    data = padder.update(text.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(_IV)).encryptor()
    return base64.b64encode(encryptor.update(data) + encryptor.finalize()).decode("ascii")


def encrypt_weapi(payload: dict[str, Any]) -> dict[str, str]:
    """Encrypt a JSON payload into the two form fields expected by /weapi/*."""
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    secret = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(16)).encode("ascii")
    params = _aes_encrypt(_aes_encrypt(text, _NONCE), secret)
    hex_key = secret[::-1].hex()
    enc_key = format(pow(int(hex_key, 16), 0x10001, int(_MODULUS, 16)), "x").zfill(256)
    return {"params": params, "encSecKey": enc_key}


def session_file() -> Path:
    return get_paths().base_dir / "netease_music" / "session.json"


def _load_cookie_header() -> tuple[str, str]:
    data = read_json(session_file())
    cookies: list[dict[str, Any]] = []
    if isinstance(data, dict):
        raw = data.get("cookies")
        if isinstance(raw, list):
            cookies = [item for item in raw if isinstance(item, dict) and item.get("name")]
        elif isinstance(data.get("cookie"), str):
            for part in data["cookie"].split(";"):
                if "=" in part:
                    name, value = part.split("=", 1)
                    cookies.append({"name": name.strip(), "value": value.strip()})
    if not cookies:
        raise NeteaseSessionExpired("网易云音乐未登录：缺少 netease_music/session.json，请从已登录浏览器导出 Cookie")
    names: dict[str, str] = {}
    for item in cookies:
        name = str(item.get("name") or "").strip()
        if name:
            names[name] = str(item.get("value") or "")
    csrf = names.get("__csrf", "")
    if not names.get("MUSIC_U"):
        raise NeteaseSessionExpired("网易云音乐登录 Cookie 缺少 MUSIC_U，请重新导出会话")
    names.setdefault("os", "pc")
    header = "; ".join(f"{key}={value}" for key, value in names.items())
    return header, csrf


def _call(client: httpx.Client, path: str, payload: dict[str, Any], csrf: str) -> dict[str, Any]:
    response = client.post(
        f"{path}?csrf_token={csrf}",
        data=encrypt_weapi(payload),
        headers={
            "Referer": "https://music.163.com/",
            "Origin": "https://music.163.com",
            "Cookie": client.headers.get("Cookie", ""),
        },
    )
    if response.status_code != 200:
        raise NeteaseMusicError(f"网易云接口 HTTP {response.status_code}：{path}")
    if not response.content:
        raise NeteaseMusicError(f"网易云接口返回空响应：{path}（登录态可能失效）")
    try:
        data = response.json()
    except ValueError as exc:
        raise NeteaseMusicError(f"网易云接口返回非 JSON：{path}") from exc
    if not isinstance(data, dict):
        raise NeteaseMusicError(f"网易云接口返回格式异常：{path}")
    return data


def _today_yunbei(progress: dict[str, Any]) -> int:
    total = 0
    today = (progress.get("data") or {}).get("today") or {}
    for stat in today.get("todayStats") or []:
        current = stat.get("currentProgress")
        for prize in stat.get("prizes") or []:
            if prize.get("obtained") and prize.get("progress") == current:
                try:
                    total += int(prize.get("amount") or 0)
                except (TypeError, ValueError):
                    continue
    return total


def _claim_task_rewards(
    client: httpx.Client,
    csrf: str,
    *,
    account_user_id: int | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Claim completed 云贝 task rewards; return (task summary, claim records)."""
    all_resp = _call(client, "/weapi/usertool/task/list/all", {}, csrf)
    tasks_raw = all_resp.get("data") if isinstance(all_resp.get("data"), list) else []
    todo_resp = _call(client, "/weapi/usertool/task/todo/query", {}, csrf)
    todo_raw = todo_resp.get("data") if isinstance(todo_resp.get("data"), list) else []
    tasks: list[dict[str, Any]] = []
    candidates: list[tuple[int, int, str]] = []
    seen: set[int] = set()
    for item in tasks_raw:
        if not isinstance(item, dict):
            continue
        try:
            user_task_id = int(item.get("userTaskId") or 0)
        except (TypeError, ValueError):
            user_task_id = 0
        completed = bool(item.get("completed"))
        tasks.append(
            {
                "task_id": item.get("taskId"),
                "user_task_id": user_task_id,
                "name": str(item.get("taskName") or "")[:40],
                "point": item.get("taskPoint"),
                "completed": completed,
                "description": str(item.get("taskDescription") or "")[:80],
            }
        )
        if user_task_id and completed and user_task_id not in seen:
            seen.add(user_task_id)
            candidates.append((user_task_id, 0, str(item.get("taskName") or "")))
    for item in todo_raw:
        if not isinstance(item, dict):
            continue
        try:
            user_task_id = int(item.get("userTaskId") or 0)
            deposit_code = int(item.get("depositCode") or 0)
        except (TypeError, ValueError):
            continue
        if user_task_id and user_task_id not in seen:
            seen.add(user_task_id)
            candidates.append((user_task_id, deposit_code, str(item.get("taskName") or "")))
    claims: list[dict[str, Any]] = []
    for user_task_id, deposit_code, name in candidates[:10]:
        try:
            result = _call(
                client,
                "/weapi/usertool/task/point/receive",
                {"userTaskId": user_task_id, "depositCode": deposit_code},
                csrf,
            )
            claims.append(
                {
                    "user_task_id": user_task_id,
                    "name": name[:40],
                    "code": result.get("code"),
                    "claimed": bool(result.get("data")),
                    "message": str(result.get("message") or "")[:80],
                }
            )
        except Exception as exc:  # noqa: BLE001 - one reward must not abort the daily run
            claims.append({"user_task_id": user_task_id, "name": name[:40], "error": str(exc)[:120]})
    return tasks, claims


def _state_path(user_id: str, date: str) -> Path:
    return publishing_user_root(user_id) / "netease_music" / f"{date}.json"


def run_netease_daily(user_id: str, *, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    """Run today's NetEase sign-in check and claim completed cloud-shell rewards."""
    date = datetime.now(_CST).strftime("%Y-%m-%d")
    state_path = _state_path(user_id, date)
    existing = read_json(state_path)
    if isinstance(existing, dict) and existing.get("status") in {"completed", "already_completed"} and not force:
        return {
            "ok": True,
            "status": "skipped",
            "reason": "今日网易云音乐任务已完成",
            "date": date,
            "actions": existing.get("actions") or {},
        }
    try:
        cookie_header, csrf = _load_cookie_header()
    except NeteaseSessionExpired as exc:
        return {"ok": False, "status": "failed", "date": date, "error": str(exc)}
    if dry_run:
        return {"ok": True, "status": "ready", "date": date, "dry_run": True, "session": "configured"}
    actions: dict[str, Any] = {}
    try:
        with httpx.Client(base_url=_BASE_URL, timeout=20.0, headers={"User-Agent": _UA, "Cookie": cookie_header}) as client:
            account_resp = _call(client, "/weapi/w/nuser/account/get", {}, csrf)
            account = account_resp.get("account") if isinstance(account_resp.get("account"), dict) else {}
            profile = account_resp.get("profile") if isinstance(account_resp.get("profile"), dict) else {}
            if account_resp.get("code") != 200 or not account.get("id"):
                raise NeteaseSessionExpired("网易云音乐登录态已失效，请从已登录浏览器重新导出 Cookie")
            actions["account"] = {
                "user_id": account.get("id"),
                "nickname": str(profile.get("nickname") or ""),
            }
            progress: dict[str, Any] | None = None
            try:
                progress = _call(client, "/weapi/act/modules/signin/v2/progress", {"moduleId": _SIGNIN_MODULE}, csrf)
            except Exception as exc:  # noqa: BLE001 - fall back to dailyTask
                actions["signin_progress_error"] = str(exc)[:120]
            today = ((progress or {}).get("data") or {}).get("today") or {}
            if today.get("todaySignedIn") is True:
                signin = {"status": "already_signed"}
                if progress is not None:
                    signin["yunbei_today"] = _today_yunbei(progress)
            else:
                resp = _call(client, "/weapi/point/dailyTask", {"type": 1}, csrf)
                code = resp.get("code")
                if code == -2:
                    signin = {"status": "already_signed", "message": str(resp.get("msg") or "")}
                elif code == 200:
                    signin = {"status": "signed"}
                else:
                    signin = {"status": "failed", "code": code, "message": str(resp.get("msg") or "")}
                try:
                    refreshed = _call(client, "/weapi/act/modules/signin/v2/progress", {"moduleId": _SIGNIN_MODULE}, csrf)
                    signin["yunbei_today"] = _today_yunbei(refreshed)
                except Exception:  # noqa: BLE001
                    pass
            actions["signin"] = signin
            try:
                tasks, claims = _claim_task_rewards(client, csrf, account_user_id=account.get("id"))
                actions["tasks"] = tasks
                actions["claims"] = claims
            except Exception as exc:  # noqa: BLE001 - cloud-shell tasks are secondary to sign-in
                actions["tasks_error"] = str(exc)[:160]
    except NeteaseSessionExpired as exc:
        return {"ok": False, "status": "failed", "date": date, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("NetEase daily task failed: %s", exc)
        return {"ok": False, "status": "failed", "date": date, "error": str(exc)[:200]}
    record = {"date": date, "status": "completed", "updated_at": datetime.now(_CST).isoformat(timespec="seconds"), "actions": actions}
    write_json(state_path, record, mode=0o600)
    return {"ok": True, "status": "completed", "date": date, "actions": actions}
