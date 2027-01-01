"""Safety and boundary tests for publishing outbound HTTP fetches."""

from __future__ import annotations

import socket

import httpx
import pytest

from app.publishing import net_guard
from app.publishing.adapters.utils import image_suffix


def _fake_public_dns(monkeypatch: pytest.MonkeyPatch, host: str = "example.com") -> None:
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(hostname: str, port: int, *args: object, **kwargs: object):
        if str(hostname).lower() == host:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]
        return real_getaddrinfo(hostname, port, *args, **kwargs)

    monkeypatch.setattr(net_guard.socket, "getaddrinfo", fake_getaddrinfo)


def test_fetch_outbound_bytes_blocks_private_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_public_dns(monkeypatch)
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://127.0.0.1:8080/secret"})

    with pytest.raises(ValueError, match="不允许访问内网"):
        net_guard.fetch_outbound_bytes(
            "https://example.com/cover.png",
            label="封面地址",
            transport=httpx.MockTransport(handler),
        )
    assert requested == ["https://example.com/cover.png"]


def test_fetch_outbound_bytes_follows_public_redirect_and_returns_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_public_dns(monkeypatch)
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final.png"})
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png-bytes")

    data, content_type = net_guard.fetch_outbound_bytes(
        "https://example.com/start",
        label="封面地址",
        allowed_content_types=("image/",),
        transport=httpx.MockTransport(handler),
    )
    assert data == b"png-bytes"
    assert content_type == "image/png"
    assert requested == ["https://example.com/start", "https://example.com/final.png"]


def test_fetch_outbound_bytes_rejects_wrong_type_and_oversize(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_public_dns(monkeypatch)

    def html_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>")

    with pytest.raises(ValueError, match="内容类型"):
        net_guard.fetch_outbound_bytes(
            "https://example.com/cover.png",
            allowed_content_types=("image/",),
            transport=httpx.MockTransport(html_handler),
        )

    def large_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"12345")

    with pytest.raises(ValueError, match="超过 2 字节"):
        net_guard.fetch_outbound_bytes(
            "https://example.com/cover.png",
            allowed_content_types=("image/",),
            max_bytes=2,
            transport=httpx.MockTransport(large_handler),
        )


def test_fetch_outbound_bytes_limits_redirect_loops(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_public_dns(monkeypatch)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"location": "/loop"})

    with pytest.raises(ValueError, match="重定向次数过多"):
        net_guard.fetch_outbound_bytes(
            "https://example.com/loop",
            transport=httpx.MockTransport(handler),
        )
    assert calls == net_guard._MAX_REDIRECTS + 1


def test_image_suffix_prefers_content_type_then_url() -> None:
    assert image_suffix("image/jpeg", "https://example.com/cover") == ".jpg"
    assert image_suffix("image/png", "https://example.com/cover.jpg") == ".png"
    assert image_suffix("", "https://example.com/cover.webp") == ".webp"
    assert image_suffix("", "https://example.com/cover.unknown") == ".png"
