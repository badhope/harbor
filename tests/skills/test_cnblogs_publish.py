"""Tests for the CNBlogs admin-API publishing skill script."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_loader import load  # noqa: E402

cnblogs = load("cnblogs-publish")

COVER = "https://img2024.cnblogs.com/blog/3237984/202612/cover.png"
IMG1 = "https://img2024.cnblogs.com/blog/3237984/202612/one.png"
IMG2 = "https://img2024.cnblogs.com/blog/3237984/202612/two.png"


def _article(**overrides):
    data = {
        "title": "把发布流程收回自己手里",
        "content_md": "正文第一段，没有重复标题。\n\n![图1](" + IMG1 + ")\n\n第二段。\n\n![图2](" + IMG2 + ")",
        "summary": "一篇关于博客园发布自动化的实践记录。",
        "slug": "cnblogs-publish-api",
        "tags": ["博客园", "Python", "自动化", "Agent", "内容运营", "Harbor", "API", "工作流"],
        "collections": [45581],
        "featured_image": COVER,
        "is_aigc": True,
    }
    data.update(overrides)
    return data


def _fake_verify_context(monkeypatch):
    html = (
        '<meta property="og:image" content="' + COVER + '">'
        "<h1>把发布流程收回自己手里</h1>"
        f'<div id="cnblogs_post_body"><img src="{IMG1}"><img src="{IMG2}"></div>'
    )
    monkeypatch.setattr(cnblogs, "_public_get", lambda url: (200, html, url))
    monkeypatch.setattr(cnblogs, "_image_http_ok", lambda url: (True, ""))


class FakeSession:
    def __init__(self, post=None):
        self.post = post or {
            "id": 9001,
            "postType": 2,
            "isPublished": True,
            "isDraft": False,
            "accessPermission": 0,
            "title": "旧标题",
            "postBody": "旧正文",
            "description": "旧摘要",
            "entryName": "old-slug",
            "tags": ["a", "b"],
            "collectionIds": [45581],
            "categoryIds": [],
            "featuredImage": COVER,
            "isAigc": True,
            "displayOnHomePage": True,
            "isAllowComments": True,
            "includeInMainSyndication": True,
            "inSiteCandidate": False,
            "inSiteHome": False,
            "url": "https://www.cnblogs.com/badhope/articles/9001/old-slug",
        }
        self.saved: list[dict] = []
        self.calls: list[str] = []

    def get_template(self, post_type):
        return cnblogs._new_template_for(post_type)

    def get_collections(self):
        return [{"id": 45581, "title": "开源实战"}]

    def get_site_categories(self):
        return [{"id": 108781, "title": "Agentic", "path": "人工智能/Agentic"}]

    def get_personal_categories(self, post_type):
        if post_type == 1:
            return [{"id": 2526151, "title": "AI Agent", "path": "AI Agent"}]
        return []

    def resolve_collections(self, values):
        for value in values:
            if value not in (45581, "开源实战"):
                raise cnblogs.CnblogsError(f"找不到合集：{value}")
        return [45581]

    def resolve_categories(self, post_type, values):
        return [int(v) for v in values]

    def resolve_site_category(self, value):
        return 108781 if value in (108781, "Agentic", "人工智能/Agentic") else None

    def fetch_post(self, post_id, post_type=None):
        return {"blogPost": dict(self.post)}

    def save_post(self, payload):
        self.calls.append("save_post")
        self.saved.append(dict(payload))
        result = {"id": post_id_for(payload)}
        self.post.update(payload)
        self.post["id"] = result["id"]
        self.post["url"] = self.post.get("url") or f"https://www.cnblogs.com/badhope/articles/{result['id']}/test"
        return result

    def delete_post(self, post_id):
        self.calls.append("delete_post")

    def list_posts(self, post_type=2, *, page=1, limit=20):
        return [
            {
                "id": 9001,
                "title": "旧标题",
                "url": self.post["url"],
                "isPublished": True,
                "isDraft": False,
                "isInSiteCandidate": False,
                "isAigc": True,
                "entryName": "old-slug",
            }
        ]


def post_id_for(payload):
    return payload.get("id") or 9002


def _write_article(tmp_path: Path, **overrides) -> Path:
    path = tmp_path / "article.json"
    path.write_text(json.dumps(_article(**overrides), ensure_ascii=False), encoding="utf-8")
    return path


def test_cookie_header_matches_domain_and_uses_in_host_xsrf():
    cookies = [
        {"name": "XSRF-TOKEN", "value": "account-token", "domain": "account.cnblogs.com", "path": "/"},
        {"name": "XSRF-TOKEN", "value": "i-token", "domain": "i.cnblogs.com", "path": "/"},
        {"name": ".CNBlogsCookie", "value": "blog-cookie", "domain": ".cnblogs.com", "path": "/"},
        {"name": "other", "value": "no", "domain": "example.com", "path": "/"},
    ]
    header = cnblogs.cookie_header(cookies, "i.cnblogs.com", "/api/user")
    assert "XSRF-TOKEN=i-token" in header
    assert "account-token" not in header
    assert ".CNBlogsCookie=blog-cookie" in header
    assert "other=" not in header
    assert cnblogs.xsrf_token(cookies, "i.cnblogs.com") == "i-token"


def test_parse_types_tags_and_repo_image_detection():
    assert cnblogs.parse_post_type("文章") == 2
    assert cnblogs.parse_post_type("post") == 1
    assert cnblogs.parse_post_type(None) == 2
    assert cnblogs.normalize_tags("Python，自动化; Python\n#Harbor") == ["Python", "自动化", "Harbor"]
    assert cnblogs._forbidden_image_source("https://raw.githubusercontent.com/u/r/main/1.png")
    assert cnblogs._forbidden_image_source("https://gitee.com/badhope/assets/raw/master/cover.png")
    assert not cnblogs._forbidden_image_source("https://img2024.cnblogs.com/blog/1/a.png")


def test_build_payload_defaults_to_article_and_puts_all_fields_in_one_call():
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article(categories=[2526151]))
    payload = cnblogs.build_post_payload(
        cnblogs._new_template_for(2),
        spec,
        draft=False,
        resolved={"collection_ids": [45581], "category_ids": [], "site_category_id": None},
        warnings=[],
    )
    assert payload["postType"] == 2
    assert payload["isPublished"] is True
    assert payload["isDraft"] is False
    assert payload["isMarkdown"] is True
    assert payload["isAigc"] is True
    assert payload["isAllowComments"] is True
    assert payload["includeInMainSyndication"] is True
    assert payload["displayOnHomePage"] is True
    assert payload["description"] == "一篇关于博客园发布自动化的实践记录。"
    assert payload["entryName"] == "cnblogs-publish-api"
    assert payload["featuredImage"] == COVER
    assert payload["collectionIds"] == [45581]
    assert payload["inSiteCandidate"] is False
    assert payload["siteCategoryId"] is None


def test_post_type_supports_site_candidate_but_draft_clears_it():
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article(featured_image=COVER))
    spec["post_type"] = 1
    spec["in_site_candidate"] = True
    spec["site_category"] = 108781
    payload = cnblogs.build_post_payload(
        cnblogs._new_template_for(1),
        spec,
        draft=False,
        resolved={"collection_ids": [45581], "category_ids": [2526151], "site_category_id": 108781},
        warnings=[],
    )
    assert payload["postType"] == 1
    assert payload["inSiteCandidate"] is True
    assert payload["siteCategoryId"] == 108781
    warnings = []
    draft_payload = cnblogs.build_post_payload(
        cnblogs._new_template_for(1),
        spec,
        draft=True,
        resolved={"collection_ids": [45581], "category_ids": [2526151], "site_category_id": 108781},
        warnings=warnings,
    )
    assert draft_payload["inSiteCandidate"] is False
    assert draft_payload["siteCategoryId"] is None
    assert any("草稿不会保存" in warning for warning in warnings)


def test_article_cannot_request_home_candidate_or_site_category():
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article(in_site_candidate=True))
    with pytest.raises(cnblogs.CnblogsError, match="文章（postType=2）不能投稿"):
        cnblogs._validate_spec(spec, strict=True)


def test_validation_rejects_repo_image_links_and_duplicate_title():
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article(featured_image="https://raw.githubusercontent.com/u/r/main/cover.png"))
    with pytest.raises(cnblogs.CnblogsError, match="禁止使用代码仓库作为图床"):
        cnblogs._validate_spec(spec, strict=False)
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article(content_md="# 把发布流程收回自己手里\n\n正文"))
    with pytest.raises(cnblogs.CnblogsError, match="重复了标题"):
        cnblogs._validate_spec(spec, strict=False)


def test_strict_validation_reports_all_missing_sop_fields():
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, {"title": "只有标题和正文", "content_md": "正文"})
    with pytest.raises(cnblogs.CnblogsError) as exc:
        cnblogs._validate_spec(spec, strict=True)
    message = str(exc.value)
    for label in ("摘要", "slug", "标签", "合集", "题图", "正文至少 2 张图片"):
        assert label in message


def test_verify_post_checks_public_page_og_image_and_body_images(monkeypatch):
    _fake_verify_context(monkeypatch)
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article())
    post = cnblogs.build_post_payload(
        cnblogs._new_template_for(2),
        spec,
        draft=False,
        resolved={"collection_ids": [45581], "category_ids": [], "site_category_id": None},
        warnings=[],
    )
    post["id"] = 9001
    post["url"] = "https://www.cnblogs.com/badhope/articles/9001/cnblogs-publish-api"
    session = FakeSession(post={**post, "isPublished": True})
    result = cnblogs.verify_post(session, 9001, post_type=2, strict=True)
    assert result["ok"] is True
    assert result["checks"]["og_image"]["ok"] is True
    assert result["checks"]["public_url"]["ok"] is True
    assert result["checks"]["images_http"]["ok"] is True


def test_verify_post_fails_when_cover_mismatch_or_repo_link(monkeypatch):
    monkeypatch.setattr(
        cnblogs,
        "_public_get",
        lambda url: (200, '<meta property="og:image" content="https://img2024.cnblogs.com/blog/1/wrong.png">', url),
    )
    monkeypatch.setattr(cnblogs, "_image_http_ok", lambda url: (True, ""))
    post = _article()
    post.update({"id": 1, "postType": 2, "isPublished": True, "isDraft": False, "accessPermission": 0, "url": "https://www.cnblogs.com/badhope/articles/1/x", "collectionIds": [45581]})
    post["postBody"] = post["content_md"] + "\n![bad](https://raw.githubusercontent.com/u/r/main/a.png)"
    post["featuredImage"] = post["featured_image"]
    session = FakeSession(post=post)
    result = cnblogs.verify_post(session, 1, post_type=2, strict=True)
    assert result["ok"] is False
    assert result["checks"]["no_repo_image_links"]["ok"] is False
    assert result["checks"]["og_image"]["ok"] is False


def test_dry_run_defaults_to_article_without_credentials(tmp_path, capsys):
    article = _write_article(tmp_path)
    assert cnblogs.main(["publish", "--file", str(article), "--strict", "--dry-run"], environ={}) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["post_type"] == "article"
    assert out["post"]["postType"] == 2
    assert out["post"]["description"] == "一篇关于博客园发布自动化的实践记录。"


def test_publish_via_fake_session_uses_single_admin_api_call(tmp_path, monkeypatch, capsys):
    article = _write_article(tmp_path, categories=[])
    session = FakeSession(post={"id": 9002, "postType": 2})
    _fake_verify_context(monkeypatch)
    monkeypatch.setattr(cnblogs.CnblogsSession, "from_file", classmethod(lambda cls, path, **kw: session))
    env = {"CNBLOGS_SESSION_FILE": str(tmp_path / "session.json")}
    assert cnblogs.main(["publish", "--file", str(article), "--strict"], environ=env) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["post_type"] == "article"
    assert out["published"] is True
    assert len(session.saved) == 1
    payload = session.saved[0]
    assert payload["id"] is None
    assert payload["collectionIds"] == [45581]
    assert payload["description"] == "一篇关于博客园发布自动化的实践记录。"


def test_update_preserves_unspecified_fields(tmp_path, monkeypatch, capsys):
    session = FakeSession()
    monkeypatch.setattr(cnblogs.CnblogsSession, "from_file", classmethod(lambda cls, path, **kw: session))
    path = tmp_path / "patch.json"
    path.write_text(json.dumps({"summary": "只改摘要"}, ensure_ascii=False), encoding="utf-8")
    env = {"CNBLOGS_SESSION_FILE": str(tmp_path / "session.json")}
    assert cnblogs.main(["update", "--post-id", "9001", "--file", str(path), "--no-verify"], environ=env) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    payload = session.saved[0]
    assert payload["id"] == 9001
    assert payload["description"] == "只改摘要"
    assert payload["entryName"] == "old-slug"
    assert payload["postBody"] == "旧正文"


def test_publish_falls_back_when_candidate_is_rejected(tmp_path, monkeypatch, capsys):
    class FallbackSession(FakeSession):
        def __init__(self):
            super().__init__(post={"id": 9003, "postType": 1, "url": "", "isPublished": True, "isDraft": False})
            self.attempts = 0

        def save_post(self, payload):
            self.attempts += 1
            self.saved.append(dict(payload))
            if payload.get("inSiteCandidate"):
                raise cnblogs.CnblogsApiError(400, "博客园 API 拒绝请求（HTTP 400）：文字少的博文不允许投稿到首页候选区")
            self.post.update(payload)
            self.post["id"] = 9003
            self.post["isPublished"] = True
            self.post["isDraft"] = False
            return {"id": 9003}

    session = FallbackSession()
    monkeypatch.setattr(cnblogs.CnblogsSession, "from_file", classmethod(lambda cls, path, **kw: session))
    article = _write_article(
        tmp_path,
        type="post",
        site_category=108781,
        in_site_candidate=True,
        content_md="正文" * 200 + f"\n\n![a]({IMG1})\n\n![b]({IMG2})",
    )
    env = {"CNBLOGS_SESSION_FILE": str(tmp_path / "session.json")}
    assert cnblogs.main(["publish", "--file", str(article), "--no-verify"], environ=env) == 0
    out = json.loads(capsys.readouterr().out)
    assert session.attempts == 2
    assert session.saved[0]["inSiteCandidate"] is True
    assert session.saved[1]["inSiteCandidate"] is False
    assert any("已回退" in warning for warning in out["warnings"])


def test_upload_image_multipart_and_headers(monkeypatch, tmp_path):
    image = tmp_path / "cover.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    captured = {}

    class FakeResponse:
        headers = {"Content-Type": "application/json"}

        def read(self):
            return json.dumps({"imageUrl": COVER, "id": 1, "width": 10, "height": 10}).encode()

        def geturl(self):
            return "https://upload.cnblogs.com/v2/images/cors-upload"

    def fake_urlopen(req, timeout=30.0):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = req.data
        return FakeResponse()

    monkeypatch.setattr(cnblogs, "_urlopen", fake_urlopen)
    session = cnblogs.CnblogsSession(
        [
            {"name": "XSRF-TOKEN", "value": "i-token", "domain": "i.cnblogs.com", "path": "/"},
            {"name": ".CNBlogsCookie", "value": "c", "domain": ".cnblogs.com", "path": "/"},
        ]
    )
    result = session.upload_image(image)
    assert result["url"] == COVER
    headers = {k.lower(): v for k, v in captured["headers"].items()}
    assert headers["x-xsrf-token"] == "i-token"
    assert "multipart/form-data" in headers["content-type"]
    assert b'name="app"' in captured["body"] and b"blog" in captured["body"]
    assert b'name="uploadType"' in captured["body"] and b"2" in captured["body"]
    assert b'name="image"' in captured["body"] and image.name.encode() in captured["body"]


def test_list_posts_reads_candidate_flag_from_either_key(tmp_path, monkeypatch, capsys):
    session = FakeSession()
    session.list_posts = lambda post_type=2, page=1, limit=10: [
        {"id": 1, "title": "t", "isPublished": True, "isInSiteCandidate": False, "isAigc": True},
        {"id": 2, "title": "t2", "isPublished": True, "inSiteCandidate": True, "isAigc": True},
    ]
    monkeypatch.setattr(cnblogs.CnblogsSession, "from_file", classmethod(lambda cls, path, **kw: session))
    assert cnblogs.main(["list", "--type", "post"], environ={"CNBLOGS_SESSION_FILE": str(tmp_path / "s.json")}) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["posts"][0]["in_site_candidate"] is False
    assert out["posts"][1]["in_site_candidate"] is True


def test_upload_image_rejects_non_image(tmp_path, capsys):
    target = tmp_path / "note.txt"
    target.write_text("hello", encoding="utf-8")
    session_path = tmp_path / "session.json"
    cnblogs.save_session(session_path, [{"name": "x", "value": "y", "domain": ".cnblogs.com", "path": "/"}])
    assert cnblogs.main(["upload-image", "--file", str(target), "--session-file", str(session_path)], environ={}) == 1
    assert "不是图片文件" in capsys.readouterr().err

def test_audit_reports_issues_and_fix_updates_safe_fields(monkeypatch):
    session = FakeSession()
    session.post.update(
        {
            "title": "文章标题",
            "postBody": f"正文\n\n![a]({IMG1})\n\n![b]({IMG2})",
            "description": "摘要",
            "entryName": "valid-slug",
            "tags": ["a", "b", "c", "d", "e", "f", "g", "h"],
            "collectionIds": [45581],
            "featuredImage": COVER,
            "isAigc": True,
            "displayOnHomePage": False,
            "isAllowComments": False,
            "includeInMainSyndication": False,
        }
    )
    before = cnblogs.audit_posts(session, 2, limit=1, fix=False)
    assert before["posts"][0]["issues"] == ["未开启博客主页显示", "未开启评论", "未开启 RSS 聚合"]
    after = cnblogs.audit_posts(session, 2, limit=1, fix=True)
    assert after["fixed_count"] == 1
    assert "已开启 RSS" in after["posts"][0]["fixed_fields"]
    assert session.saved[-1]["includeInMainSyndication"] is True
    assert session.saved[-1]["displayOnHomePage"] is True
    assert session.saved[-1]["isAllowComments"] is True


def test_verify_strict_fails_when_a_body_image_is_missing_on_public_page(monkeypatch):
    html = (
        f'<meta property="og:image" content="{COVER}">'
        f'<div id="cnblogs_post_body"><img src="{IMG1}"></div>'
    )
    monkeypatch.setattr(cnblogs, "_public_get", lambda url: (200, html, url))
    monkeypatch.setattr(cnblogs, "_image_http_ok", lambda url: (True, ""))
    spec = cnblogs._new_spec()
    cnblogs.apply_article_overrides(spec, _article())
    post = cnblogs.build_post_payload(
        cnblogs._new_template_for(2),
        spec,
        draft=False,
        resolved={"collection_ids": [45581], "category_ids": [], "site_category_id": None},
        warnings=[],
    )
    post.update(
        {
            "id": 10,
            "isPublished": True,
            "isDraft": False,
            "url": "https://www.cnblogs.com/badhope/articles/10/cnblogs-publish-api",
        }
    )
    session = FakeSession(post=post)
    result = cnblogs.verify_post(session, 10, post_type=2, strict=True)
    assert result["ok"] is False
    assert result["checks"]["content_images_on_page"]["ok"] is False
    assert IMG2 in result["checks"]["content_images_on_page"]["detail"]
