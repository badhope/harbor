"""CSDN API signing and content-image upload helpers.

Extracted from the CSDN adapter as part of the adapter responsibility split
(session / options / content_editor / publish / verify). Public adapter
behavior is unchanged.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid

import httpx

from .base import PlatformError
from .browser_support import safe_error

_CSDN_API_KEY = "203803574"
_CSDN_API_SECRET = "9znpamsyl2c7cdrr9sas0le9vbc3r6ba"
_CSDN_BIZAPI = "https://bizapi.csdn.net"
_CSDN_IMAGE_SUFFIXES = {"jpg", "jpeg", "png", "gif", "webp"}


def _csdn_signed_headers(api_path: str, method: str = "POST") -> dict[str, str]:
    nonce = str(uuid.uuid4())
    if method == "GET":
        sign_str = f"GET\n*/*\n\n\n\nx-ca-key:{_CSDN_API_KEY}\nx-ca-nonce:{nonce}\n{api_path}"
    else:
        sign_str = (
            f"POST\n*/*\n\napplication/json\n\n"
            f"x-ca-key:{_CSDN_API_KEY}\nx-ca-nonce:{nonce}\n{api_path}"
        )
    signature = base64.b64encode(
        hmac.new(_CSDN_API_SECRET.encode("utf-8"), sign_str.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii")
    headers = {
        "Accept": "*/*",
        "x-ca-key": _CSDN_API_KEY,
        "x-ca-nonce": nonce,
        "x-ca-signature": signature,
        "x-ca-signature-headers": "x-ca-key,x-ca-nonce",
        "Origin": "https://editor.csdn.net",
        "Referer": "https://editor.csdn.net/",
    }
    if method == "POST":
        headers["Content-Type"] = "application/json"
    return headers


def _csdn_upload_image_bytes(client: httpx.Client, data: bytes, suffix: str = "png") -> str:
    ext = suffix.lower().lstrip(".")
    if ext not in _CSDN_IMAGE_SUFFIXES:
        ext = "png"
    api_path = "/resource-api/v1/image/direct/upload/signature"
    try:
        signature_res = client.post(
            f"{_CSDN_BIZAPI}{api_path}",
            headers=_csdn_signed_headers(api_path, "POST"),
            json={"imageTemplate": "", "appName": "direct_blog_markdown", "imageSuffix": ext},
        )
        signature_res.raise_for_status()
        signature_json = signature_res.json()
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"CSDN 图片上传签名获取失败：{safe_error(exc)}") from None
    if signature_json.get("code") != 200 or not isinstance(signature_json.get("data"), dict):
        raise PlatformError(f"CSDN 图片上传签名失败：{str(signature_json.get('msg') or signature_json.get('message') or '未知错误')[:160]}")
    upload_data = signature_json["data"]
    custom_param = upload_data.get("customParam") if isinstance(upload_data.get("customParam"), dict) else {}
    form = {
        "key": str(upload_data.get("filePath") or ""),
        "policy": str(upload_data.get("policy") or ""),
        "signature": str(upload_data.get("signature") or ""),
        "callbackBody": str(upload_data.get("callbackBody") or ""),
        "callbackBodyType": str(upload_data.get("callbackBodyType") or ""),
        "callbackUrl": str(upload_data.get("callbackUrl") or ""),
        "AccessKeyId": str(upload_data.get("accessId") or ""),
        "x:rtype": str(custom_param.get("rtype") or ""),
        "x:filePath": str(custom_param.get("filePath") or ""),
        "x:isAudit": str(custom_param.get("isAudit", 0)),
        "x:x-image-app": str(custom_param.get("x-image-app") or ""),
        "x:type": str(custom_param.get("type") or ""),
        "x:x-image-suffix": str(custom_param.get("x-image-suffix") or ext),
        "x:username": str(custom_param.get("username") or ""),
    }
    host = str(upload_data.get("host") or "").strip()
    if not host:
        raise PlatformError("CSDN 图片上传签名缺少上传地址")
    try:
        obs_res = client.post(
            host,
            data=form,
            files={"file": (f"image.{ext}", data, "application/octet-stream")},
            headers={"Origin": "https://editor.csdn.net", "Referer": "https://editor.csdn.net/"},
        )
        obs_res.raise_for_status()
        obs_json = obs_res.json()
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"CSDN 图片上传失败：{safe_error(exc)}") from None
    image_url = str(((obs_json.get("data") or {}).get("imageUrl") if isinstance(obs_json.get("data"), dict) else "") or "").strip()
    if obs_json.get("code") != 200 or not image_url:
        raise PlatformError(f"CSDN 图片上传失败：{str(obs_json.get('msg') or obs_json.get('message') or '未返回图片地址')[:160]}")
    return image_url
