"""NetEase Cloud Music daily sign-in module: weapi encryption and daily state."""

from __future__ import annotations

import base64
import json

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.publishing import netease_music as nm


def _decrypt(text: str, key: bytes) -> bytes:
    raw = base64.b64decode(text)
    decryptor = Cipher(algorithms.AES(key), modes.CBC(nm._IV)).decryptor()
    padded = decryptor.update(raw) + decryptor.finalize()
    pad = padded[-1]
    return padded[:-pad]


def test_weapi_encryption_roundtrip(monkeypatch):
    monkeypatch.setattr(nm.random, "choice", lambda _chars: "a")
    payload = {"type": 1, "name": "中文"}
    result = nm.encrypt_weapi(payload)
    assert set(result) == {"params", "encSecKey"}
    assert len(result["encSecKey"]) == 256
    inner = _decrypt(result["params"], b"a" * 16)
    decrypted = _decrypt(inner.decode("ascii"), b"0CoJUm6Qyw8W8jud")
    assert json.loads(decrypted.decode("utf-8")) == payload


def test_daily_signin_claims_completed_reward(monkeypatch, tmp_path):
    monkeypatch.setattr(nm, "publishing_user_root", lambda _user_id: tmp_path)
    monkeypatch.setattr(nm, "_load_cookie_header", lambda: ("MUSIC_U=token; __csrf=csrf", "csrf"))
    calls: list[tuple[str, dict]] = []
    progress_count = {"value": 0}

    def fake_call(_client, path, payload, _csrf):
        calls.append((path, payload))
        if path.endswith("/account/get"):
            return {"code": 200, "account": {"id": 123}, "profile": {"nickname": "Wyyyy"}}
        if path.endswith("/signin/v2/progress"):
            progress_count["value"] += 1
            if progress_count["value"] == 1:
                return {"code": 200, "data": {"today": {"todaySignedIn": False, "todayStats": []}}}
            return {
                "code": 200,
                "data": {
                    "today": {
                        "todaySignedIn": True,
                        "todayStats": [
                            {"currentProgress": 1, "prizes": [{"obtained": True, "progress": 1, "amount": 4}]}
                        ],
                    }
                },
            }
        if path.endswith("/point/dailyTask"):
            return {"code": 200}
        if path.endswith("/task/list/all"):
            return {
                "code": 200,
                "data": [
                    {
                        "taskId": 1,
                        "userTaskId": 42,
                        "taskName": "探索小众歌曲",
                        "taskPoint": 150,
                        "completed": True,
                        "taskDescription": "听歌",
                    }
                ],
            }
        if path.endswith("/task/todo/query"):
            return {"code": 200, "data": []}
        if path.endswith("/task/point/receive"):
            return {"code": 200, "data": True}
        raise AssertionError(path)

    monkeypatch.setattr(nm, "_call", fake_call)
    result = nm.run_netease_daily("user-1")
    assert result["ok"] is True and result["status"] == "completed"
    assert result["actions"]["signin"]["status"] == "signed"
    assert result["actions"]["signin"]["yunbei_today"] == 4
    assert result["actions"]["claims"][0]["claimed"] is True
    assert any(path.endswith("/point/dailyTask") and payload == {"type": 1} for path, payload in calls)
    # Second call on the same day is a no-op; force re-runs.
    skipped = nm.run_netease_daily("user-1")
    assert skipped["status"] == "skipped"
    assert nm.run_netease_daily("user-1", force=True)["status"] == "completed"


def test_already_signed_does_not_call_daily_task(monkeypatch, tmp_path):
    monkeypatch.setattr(nm, "publishing_user_root", lambda _user_id: tmp_path)
    monkeypatch.setattr(nm, "_load_cookie_header", lambda: ("MUSIC_U=token; __csrf=csrf", "csrf"))

    def fake_call(_client, path, payload, _csrf):
        if path.endswith("/account/get"):
            return {"code": 200, "account": {"id": 123}, "profile": {"nickname": "Wyyyy"}}
        if path.endswith("/signin/v2/progress"):
            return {"code": 200, "data": {"today": {"todaySignedIn": True, "todayStats": []}}}
        if path.endswith("/task/list/all") or path.endswith("/task/todo/query"):
            return {"code": 200, "data": []}
        raise AssertionError(path)

    monkeypatch.setattr(nm, "_call", fake_call)
    result = nm.run_netease_daily("user-2")
    assert result["actions"]["signin"]["status"] == "already_signed"


def test_missing_session_reports_expired(monkeypatch, tmp_path):
    monkeypatch.setattr(nm, "publishing_user_root", lambda _user_id: tmp_path)
    monkeypatch.setattr(nm, "_load_cookie_header", lambda: (_ for _ in ()).throw(nm.NeteaseSessionExpired("未登录")))
    result = nm.run_netease_daily("user-3")
    assert result["ok"] is False and "未登录" in result["error"]
