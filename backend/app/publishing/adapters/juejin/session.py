# ruff: noqa: F401, F403, F405
"""Auto-split juejin session mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class SessionMixin:

        def _api_user(self) -> dict[str, Any]:
            try:
                from ...structure_health import build_signature

                with http_client(self.id, referer=_HOME) as client:
                    response = client.get(f"{_API}/user_api/v1/user/get?aid={_AID}")
                payload = response.json() if response.status_code == 200 else {}
                data = payload.get("data") or {}
                if response.status_code == 200 and payload.get("err_no") == 0 and data.get("user_id"):
                    return {
                        "authenticated": True,
                        "user_id": str(data.get("user_id")),
                        "user_name": str(data.get("user_name") or ""),
                        "error": None,
                        "structure_signature": build_signature(
                            list(payload.keys()), {"data": list(data.keys())}
                        ),
                    }
                return {
                    "authenticated": False,
                    "user_id": "",
                    "user_name": "",
                    "error": f"掘金账号校验失败（HTTP {response.status_code}）",
                }
            except Exception as exc:  # noqa: BLE001
                return {"authenticated": False, "user_id": "", "user_name": "", "error": safe_error(exc, "掘金账号校验失败")}

        def _upload_image_bytes(self, user_id: str, data: bytes, mime: str, name: str = "image") -> dict[str, Any]:
            if not data:
                raise PlatformError("正文图片内容为空")
            if len(data) > 10 * 1024 * 1024:
                raise PlatformError("正文图片超过 10MB，未上传")
            with http_client(self.id, referer="https://juejin.cn/") as client:
                url = _juejin_upload_image_bytes(client, data, mime)
            return {"ok": True, "url": url, "name": name}

        def upload_content_image(self, user_id: str, image_path: str) -> dict[str, Any]:
            path = Path(image_path).expanduser()
            if not path.is_file():
                raise PlatformError("正文图片文件不存在")
            mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            return self._upload_image_bytes(user_id, path.read_bytes(), mime, path.name)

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
                mime = content_type if content_type.startswith("image/") else "image/png"
                return self._upload_image_bytes(user_id, data, mime, name)
            raw_path = unquote(parsed.path) if parsed.scheme == "file" else source
            path = Path(raw_path).expanduser()
            if not path.is_file():
                raise PlatformError("正文图片文件不存在")
            return self.upload_content_image(user_id, str(path))

        def check_account(self, user_id: str) -> dict[str, Any]:
            configured = session_configured(self.id)
            base = {
                "platform": self.id,
                "name": self.name,
                "authenticated": False,
                "configured": configured,
                "display_name": "",
                "alias": "",
                "blog_title": "稀土掘金",
                "blog_url": "",
                "checked_at": _now(),
                "error": None,
            }
            if not configured:
                base["error"] = "尚未保存掘金登录会话"
                return base
            result = self._api_user()
            uid = result.get("user_id") or ""
            authenticated = bool(result.get("authenticated"))
            identity_mismatch = False
            error = result.get("error")
            if authenticated and uid:
                binding = bind_session_identity(self.id, {"user_id": uid})
                if binding.get("mismatch"):
                    authenticated = False
                    identity_mismatch = True
                    error = "当前登录的掘金账号与已绑定会话不一致，请确认账号后重新导出会话"
            base.update(
                {
                    "authenticated": authenticated,
                    "identity_mismatch": identity_mismatch,
                    "display_name": str(result.get("user_name") or ""),
                    "alias": uid,
                    "username": uid,
                    "blog_url": f"https://juejin.cn/user/{uid}" if uid else "",
                    "error": error,
                    "structure_signature": result.get("structure_signature"),
                }
            )
            return base
