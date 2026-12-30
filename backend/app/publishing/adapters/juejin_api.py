"""Juejin ImageX signing and content-image upload helpers.

Extracted from the Juejin adapter as part of the adapter responsibility split;
public adapter behavior is unchanged.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
import zlib
from datetime import UTC, datetime
from urllib.parse import parse_qsl, quote, urlsplit

import httpx

from .base import PlatformError
from .browser_support import safe_error

_JUEJIN_IMAGEX_AID = "2608"
_JUEJIN_IMAGEX_SERVICE_ID = "73owjymdk6"


def _juejin_sign_aws4(
    method: str,
    url: str,
    *,
    access_key_id: str,
    secret_access_key: str,
    session_token: str = "",
    region: str = "cn-north-1",
    service: str = "imagex",
    body: bytes = b"",
) -> dict[str, str]:
    parsed = urlsplit(url)
    canonical_query = "&".join(
        f"{quote(key, safe='-_.~')}={quote(value, safe='-_.~')}"
        for key, value in sorted(parse_qsl(parsed.query, keep_blank_values=True))
    )
    now = datetime.now(UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    signed_headers: dict[str, str] = {"x-amz-date": amz_date}
    if session_token:
        signed_headers["x-amz-security-token"] = session_token
    canonical_headers = "".join(
        f"{key.lower()}:{value.strip()}\n" for key, value in sorted(signed_headers.items(), key=lambda item: item[0].lower())
    )
    signed_names = ";".join(sorted(key.lower() for key in signed_headers))
    payload_hash = hashlib.sha256(body).hexdigest()
    canonical_request = "\n".join(
        [method.upper(), parsed.path or "/", canonical_query, canonical_headers, signed_names, payload_hash]
    )
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()]
    )

    def _hmac(key: bytes, message: str) -> bytes:
        return hmac.new(key, message.encode(), hashlib.sha256).digest()

    k_date = _hmac(("AWS4" + secret_access_key).encode(), date_stamp)
    k_region = _hmac(k_date, region)
    k_service = _hmac(k_region, service)
    k_signing = _hmac(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
    headers = {
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
            f"SignedHeaders={signed_names}, Signature={signature}"
        ),
        "x-amz-date": amz_date,
    }
    if session_token:
        headers["x-amz-security-token"] = session_token
    return headers


def _juejin_upload_image_bytes(client: httpx.Client, data: bytes, mime: str = "image/png") -> str:
    uuid_value = str(uuid.uuid4())
    try:
        token_res = client.get(
            f"https://api.juejin.cn/imagex/v2/gen_token?aid={_JUEJIN_IMAGEX_AID}&uuid={uuid_value}&client=web",
            headers={"Content-Type": "application/json"},
        )
        token_res.raise_for_status()
        token_json = token_res.json()
        token_data = ((token_json.get("data") or {}).get("token") if isinstance(token_json.get("data"), dict) else None) or {}
        access_key = str(token_data.get("AccessKeyId") or "")
        secret_key = str(token_data.get("SecretAccessKey") or "")
        session_token = str(token_data.get("SessionToken") or "")
        if token_json.get("err_no") not in (None, 0) or not access_key or not secret_key:
            raise PlatformError(f"掘金图片上传凭证获取失败：{str(token_json.get('err_msg') or '未返回凭证')[:160]}")
    except PlatformError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"掘金图片上传凭证获取失败：{safe_error(exc)}") from None

    signing = {
        "access_key_id": access_key,
        "secret_access_key": secret_key,
        "session_token": session_token,
    }
    try:
        apply_url = (
            "https://imagex.bytedanceapi.com/?Action=ApplyImageUpload&Version=2018-08-01"
            f"&ServiceId={_JUEJIN_IMAGEX_SERVICE_ID}"
        )
        apply_res = client.get(apply_url, headers=_juejin_sign_aws4("GET", apply_url, **signing))
        apply_res.raise_for_status()
        apply_json = apply_res.json()
        upload_address = ((apply_json.get("Result") or {}).get("UploadAddress") if isinstance(apply_json.get("Result"), dict) else None) or {}
        store_infos = upload_address.get("StoreInfos") or []
        upload_hosts = upload_address.get("UploadHosts") or []
        session_key = str(upload_address.get("SessionKey") or "")
        if not store_infos or not upload_hosts or not session_key:
            raise PlatformError("掘金图片上传申请未返回上传地址")
        store_info = store_infos[0] if isinstance(store_infos[0], dict) else {}
        store_uri = str(store_info.get("StoreUri") or "")
        if not store_uri:
            raise PlatformError("掘金图片上传申请缺少 StoreUri")
        upload_url = f"https://{upload_hosts[0]}/{store_uri.lstrip('/')}"
        put_res = client.put(
            upload_url,
            headers={
                "Authorization": str(store_info.get("Auth") or ""),
                "Content-Type": mime or "application/octet-stream",
                "Content-CRC32": f"{zlib.crc32(data) & 0xFFFFFFFF:08x}",
            },
            content=data,
        )
        put_res.raise_for_status()
        commit_url = (
            "https://imagex.bytedanceapi.com/?Action=CommitImageUpload&Version=2018-08-01"
            f"&SessionKey={quote(session_key)}&ServiceId={_JUEJIN_IMAGEX_SERVICE_ID}"
        )
        commit_res = client.post(
            commit_url,
            headers={**_juejin_sign_aws4("POST", commit_url, **signing), "Content-Length": "0"},
        )
        commit_res.raise_for_status()
        commit_json = commit_res.json()
        if not commit_json.get("Result"):
            raise PlatformError("掘金图片上传提交失败")
        url_res = client.get(
            f"https://api.juejin.cn/imagex/v2/get_img_url?aid={_JUEJIN_IMAGEX_AID}&uuid={uuid_value}"
            f"&uri={quote(store_uri)}&img_type=private",
            headers={"Content-Type": "application/json"},
        )
        url_res.raise_for_status()
        url_json = url_res.json()
        url_data = url_json.get("data") if isinstance(url_json.get("data"), dict) else {}
        image_url = str(url_data.get("main_url") or url_data.get("backup_url") or "").strip()
        if url_json.get("err_no") not in (None, 0) or not image_url:
            raise PlatformError(f"掘金图片地址获取失败：{str(url_json.get('err_msg') or '未返回图片地址')[:160]}")
        return image_url
    except PlatformError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"掘金图片上传失败：{safe_error(exc)}") from None
