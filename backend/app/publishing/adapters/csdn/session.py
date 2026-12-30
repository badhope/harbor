# ruff: noqa: F401, F403, F405
"""Auto-split csdn session mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class SessionMixin:

        def _api_account(self) -> dict[str, Any]:
            state = load_storage_state(self.id) or {}
            cookies = state.get("cookies") or []
            username = _cookie_value(cookies, "UserName")
            nickname = _cookie_value(cookies, "UserNick") or username
            if not username:
                return {"authenticated": False, "error": "CSDN 登录会话缺少用户名", "username": "", "nickname": ""}
            try:
                from ...structure_health import build_signature

                with http_client(self.id, referer=f"https://blog.csdn.net/{username}") as client:
                    response = client.get(
                        _API_LIST,
                        params={
                            "page": 1,
                            "size": 1,
                            "businessType": "blog",
                            "username": username,
                            "noMore": "false",
                        },
                    )
                data = response.json() if response.status_code == 200 else {}
                if response.status_code == 200 and data.get("code") == 200:
                    inner = data.get("data")
                    nested_keys = list(inner.keys()) if isinstance(inner, dict) else []
                    if isinstance(inner, dict) and isinstance(inner.get("data"), list) and inner["data"]:
                        first = inner["data"][0]
                        if isinstance(first, dict):
                            nested_keys.extend(first.keys())
                    if isinstance(inner, list) and inner and isinstance(inner[0], dict):
                        nested_keys.extend(inner[0].keys())
                    signature = build_signature(list(data.keys()), {"data": nested_keys})
                    return {
                        "authenticated": True,
                        "error": None,
                        "username": username,
                        "nickname": nickname,
                        "structure_signature": signature,
                    }
                return {
                    "authenticated": False,
                    "error": f"CSDN 账号校验失败（HTTP {response.status_code}）",
                    "username": username,
                    "nickname": nickname,
                }
            except Exception as exc:  # noqa: BLE001
                return {"authenticated": False, "error": safe_error(exc, "CSDN 账号校验失败"), "username": username, "nickname": nickname}

        def _upload_image_bytes(self, user_id: str, data: bytes, suffix: str, name: str = "image") -> dict[str, Any]:
            if not data:
                raise PlatformError("正文图片内容为空")
            if len(data) > 10 * 1024 * 1024:
                raise PlatformError("正文图片超过 10MB，未上传")
            with http_client(self.id, referer="https://editor.csdn.net/") as client:
                url = _csdn_upload_image_bytes(client, data, suffix)
            return {"ok": True, "url": url, "name": name}

        def upload_content_image(self, user_id: str, image_path: str) -> dict[str, Any]:
            path = Path(image_path).expanduser()
            if not path.is_file():
                raise PlatformError("正文图片文件不存在")
            suffix = path.suffix.lower().lstrip(".") or "png"
            return self._upload_image_bytes(user_id, path.read_bytes(), suffix, path.name)

        def _upload_local_content_source(self, user_id: str, source: str) -> dict[str, Any]:
            parsed = urlparse(source)
            if parsed.scheme in {"http", "https"}:
                validate_outbound_url(source, label="正文图片地址")
                with httpx.Client(timeout=15, follow_redirects=True) as client:
                    response = client.get(source)
                    response.raise_for_status()
                    content_type = str(response.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if not content_type.startswith("image/"):
                        raise PlatformError("正文图片地址返回的不是图片")
                    data = response.content
                name = Path(unquote(parsed.path)).name or "image.png"
                suffix = Path(name).suffix.lower().lstrip(".") or mimetypes.guess_type(name)[0]
                if not isinstance(suffix, str) or not suffix:
                    suffix = "png"
                suffix = suffix.split("/")[-1]
                return self._upload_image_bytes(user_id, data, suffix, name)
            raw_path = unquote(parsed.path) if parsed.scheme == "file" else source
            path = Path(raw_path).expanduser()
            if not path.is_file():
                raise PlatformError("正文图片文件不存在")
            return self.upload_content_image(user_id, str(path))

        def check_account(self, user_id: str) -> dict[str, Any]:
            base = {
                "platform": self.id,
                "name": self.name,
                "authenticated": False,
                "configured": session_configured(self.id),
                "display_name": "",
                "alias": "",
                "blog_title": "CSDN 博客",
                "blog_url": "",
                "checked_at": _now(),
                "error": None,
            }
            if not base["configured"]:
                base["error"] = "尚未保存 CSDN 登录会话"
                return base
            result = self._api_account()
            username = result.get("username") or ""
            authenticated = bool(result.get("authenticated"))
            identity_mismatch = False
            error = result.get("error")
            if authenticated and username:
                binding = bind_session_identity(self.id, {"username": username})
                if binding.get("mismatch"):
                    authenticated = False
                    identity_mismatch = True
                    error = "当前登录的 CSDN 账号与已绑定会话不一致，请确认账号后重新导出会话"
            base.update(
                {
                    "authenticated": authenticated,
                    "identity_mismatch": identity_mismatch,
                    "display_name": str(result.get("nickname") or username),
                    "alias": username,
                    "username": username,
                    "blog_url": f"https://blog.csdn.net/{username}" if username else "",
                    "error": error,
                    "structure_signature": result.get("structure_signature"),
                }
            )
            return base
