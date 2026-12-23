"""Tests for the CNBlogs MetaWeblog publishing skill script."""

from __future__ import annotations

import json
import sys
import xmlrpc.client
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_loader import load  # noqa: E402

cnblogs = load("cnblogs-publish")


def test_config_derives_endpoint_from_blog_name():
    cfg = cnblogs.load_config(
        {
            "CNBLOGS_BLOG_NAME": "badhope",
            "CNBLOGS_METAWEBLOG_USERNAME": "badhope",
            "CNBLOGS_METAWEBLOG_TOKEN": "real-token-value",
        }
    )
    assert cfg["endpoint"] == "https://rpc.cnblogs.com/metaweblog/badhope"
    assert cfg["blog_name"] == "badhope"


def test_config_rejects_missing_and_placeholder_and_http():
    with pytest.raises(cnblogs.CnblogsError, match="缺少博客园配置"):
        cnblogs.load_config({})
    with pytest.raises(cnblogs.CnblogsError, match="占位符"):
        cnblogs.load_config(
            {
                "CNBLOGS_BLOG_NAME": "badhope",
                "CNBLOGS_METAWEBLOG_USERNAME": "your-user",
                "CNBLOGS_METAWEBLOG_TOKEN": "real-token-value",
            }
        )
    with pytest.raises(cnblogs.CnblogsError, match="https"):
        cnblogs.load_config(
            {
                "CNBLOGS_METAWEBLOG_ENDPOINT": "http://rpc.cnblogs.com/metaweblog/badhope",
                "CNBLOGS_METAWEBLOG_USERNAME": "badhope",
                "CNBLOGS_METAWEBLOG_TOKEN": "real-token-value",
            }
        )
    with pytest.raises(cnblogs.CnblogsError, match="rpc.cnblogs.com"):
        cnblogs.load_config(
            {
                "CNBLOGS_METAWEBLOG_ENDPOINT": "https://evil.example/metaweblog/x",
                "CNBLOGS_METAWEBLOG_USERNAME": "badhope",
                "CNBLOGS_METAWEBLOG_TOKEN": "real-token-value",
            }
        )


def test_normalize_tags_handles_separators_and_deduplicates():
    assert cnblogs.normalize_tags("Python， 自动化; Python\n#Harbor") == [
        "Python",
        "自动化",
        "Harbor",
    ]
    assert cnblogs.normalize_tags(["a", "a", " b "]) == ["a", "b"]


def test_build_post_struct_adds_markdown_and_uses_tags_as_categories():
    post = cnblogs.build_post_struct({"title": "标题", "content_md": "# 正文", "tags": ["后端", "Agent"]})
    assert post["title"] == "标题"
    assert post["description"] == "# 正文"
    assert post["categories"] == ["[Markdown]", "后端", "Agent"]
    assert post["mt_keywords"] == "后端,Agent"
    with pytest.raises(ValueError, match="title"):
        cnblogs.build_post_struct({"content": "正文"})
    with pytest.raises(ValueError, match="content_md"):
        cnblogs.build_post_struct({"title": "标题", "content": "  "})


class FakeMetaWeblog:
    def __init__(self, *, fail: Exception | None = None):
        self.calls: list[tuple[str, tuple]] = []
        self.fail = fail

    def newPost(self, *args):
        self.calls.append(("newPost", args))
        if self.fail:
            raise self.fail
        return "123456"

    def editPost(self, *args):
        self.calls.append(("editPost", args))
        return True

    def getPost(self, *args):
        self.calls.append(("getPost", args))
        return {"link": "https://www.cnblogs.com/badhope/p/123456.html"}

    def getRecentPosts(self, *args):
        self.calls.append(("getRecentPosts", args))
        return [{"postid": "123456", "title": "标题", "link": "https://www.cnblogs.com/badhope/p/123456.html"}]

    def getCategories(self, *args):
        self.calls.append(("getCategories", args))
        return []

    def newMediaObject(self, *args):
        self.calls.append(("newMediaObject", args))
        return {"url": "https://img2024.cnblogs.com/blog/1/cover.png"}


class FakeServer:
    def __init__(self, meta):
        self.metaWeblog = meta


def _client(meta=None):
    meta = meta or FakeMetaWeblog()
    return cnblogs.CnblogsClient(
        "https://rpc.cnblogs.com/metaweblog/badhope",
        "badhope",
        "secret-token",
        server_factory=lambda _endpoint: FakeServer(meta),
    ), meta


def test_new_post_sends_markdown_categories_and_publish_flag():
    client, meta = _client()
    post = cnblogs.build_post_struct({"title": "t", "content_md": "body", "tags": ["a"]})
    assert client.new_post(post, publish=False) == "123456"
    name, args = meta.calls[0]
    assert name == "newPost"
    assert args[:3] == ("", "badhope", "secret-token")
    assert args[3]["categories"] == ["[Markdown]", "a"]
    assert args[4] is False


def test_edit_post_and_media_upload_use_expected_rpc_shapes():
    client, meta = _client()
    post = cnblogs.build_post_struct({"title": "t", "content_md": "body"})
    assert client.edit_post("123456", post) is True
    assert meta.calls[0][1][0] == "123456"
    url = client.new_media_object("cover.png", "image/png", b"png-bytes")
    assert url == "https://img2024.cnblogs.com/blog/1/cover.png"
    payload = meta.calls[1][1][3]
    assert isinstance(payload["bits"], xmlrpc.client.Binary)
    assert payload["bits"].data == b"png-bytes"


def test_rpc_fault_is_actionable_and_never_echoes_token():
    meta = FakeMetaWeblog(fail=xmlrpc.client.Fault(1, "密码错误"))
    client, _ = _client(meta)
    with pytest.raises(cnblogs.CnblogsError) as exc:
        client.new_post({"title": "t", "description": "d"}, publish=True)
    assert "密码错误" in str(exc.value)
    assert "secret-token" not in str(exc.value)


def test_dry_run_does_not_require_credentials(tmp_path, capsys):
    article = tmp_path / "article.json"
    article.write_text(
        json.dumps({"title": "标题", "content_md": "正文", "tags": ["a"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert cnblogs.main(["publish", "--file", str(article), "--dry-run"], environ={}) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["post"]["categories"] == ["[Markdown]", "a"]


def test_check_command_uses_configured_client(tmp_path, monkeypatch, capsys):
    meta = FakeMetaWeblog()
    real_client = cnblogs.CnblogsClient

    def fake_client(endpoint, username, token, **kwargs):
        return real_client(
            endpoint,
            username,
            token,
            server_factory=lambda _endpoint: FakeServer(meta),
        )

    monkeypatch.setattr(cnblogs, "CnblogsClient", fake_client)
    env = {
        "CNBLOGS_BLOG_NAME": "badhope",
        "CNBLOGS_METAWEBLOG_USERNAME": "badhope",
        "CNBLOGS_METAWEBLOG_TOKEN": "real-token-value",
    }
    assert cnblogs.main(["check"], environ=env) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["recent_posts_returned"] == 1


def test_upload_image_rejects_non_image(tmp_path, capsys):
    target = tmp_path / "note.txt"
    target.write_text("hello", encoding="utf-8")
    assert cnblogs.main(["upload-image", "--file", str(target)], environ={}) == 1
    assert "不是图片文件" in capsys.readouterr().err
