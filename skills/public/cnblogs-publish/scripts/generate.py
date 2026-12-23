#!/usr/bin/env python3
"""Publish and maintain CNBlogs posts through the MetaWeblog XML-RPC API.

Uses only the Python standard library so it can run from a sandbox or a skill
without installing the Gateway's Python dependencies.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import xmlrpc.client
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_ENDPOINT_TEMPLATE = "https://rpc.cnblogs.com/metaweblog/{blog}"
MARKDOWN_CATEGORY = "[Markdown]"
TAG_SEPARATORS = (",", "，", ";", "；", "\n")


class CnblogsError(RuntimeError):
    """A user-actionable CNBlogs publishing error."""


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _looks_like_placeholder(value: str) -> bool:
    lowered = value.lower()
    markers = ("your-", "your_", "changeme", "placeholder", "<", ">", "访问令牌", "示例")
    return any(marker in lowered for marker in markers) or any("\u4e00" <= ch <= "\u9fff" for ch in value)


def load_config(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    env = os.environ if environ is None else environ
    blog = _clean(env.get("CNBLOGS_BLOG_NAME")).strip("/")
    endpoint = _clean(env.get("CNBLOGS_METAWEBLOG_ENDPOINT")).rstrip("/")
    if not endpoint and blog:
        endpoint = DEFAULT_ENDPOINT_TEMPLATE.format(blog=blog)
    username = _clean(env.get("CNBLOGS_METAWEBLOG_USERNAME") or env.get("CNBLOGS_USERNAME"))
    token = _clean(env.get("CNBLOGS_METAWEBLOG_TOKEN") or env.get("CNBLOGS_TOKEN"))

    missing = [
        name
        for name, value in (
            ("CNBLOGS_METAWEBLOG_ENDPOINT 或 CNBLOGS_BLOG_NAME", endpoint),
            ("CNBLOGS_METAWEBLOG_USERNAME", username),
            ("CNBLOGS_METAWEBLOG_TOKEN", token),
        )
        if not value
    ]
    if missing:
        raise CnblogsError("缺少博客园配置：" + "、".join(missing))

    for name, value in (("endpoint", endpoint), ("username", username), ("token", token)):
        if _looks_like_placeholder(value):
            raise CnblogsError(f"博客园配置 {name} 仍是占位符，请换成真实值")

    parsed = urlparse(endpoint)
    if parsed.scheme != "https" or not parsed.hostname:
        raise CnblogsError("博客园 MetaWeblog endpoint 必须是 https 地址")
    allow_custom = env.get("CNBLOGS_ALLOW_CUSTOM_ENDPOINT", "").strip() == "1"
    if parsed.hostname != "rpc.cnblogs.com" and not allow_custom:
        raise CnblogsError("博客园 MetaWeblog endpoint 主机应为 rpc.cnblogs.com；测试或代理场景才设置 CNBLOGS_ALLOW_CUSTOM_ENDPOINT=1")
    return {
        "endpoint": endpoint,
        "username": username,
        "token": token,
        "blog_name": blog,
    }


def normalize_tags(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [value]
        for sep in TAG_SEPARATORS:
            parts = [chunk for part in parts for chunk in part.split(sep)]
    elif isinstance(value, (list, tuple, set)):
        parts = [str(item) for item in value]
    else:
        raise ValueError("tags 必须是字符串或字符串数组")
    seen: list[str] = []
    for part in parts:
        tag = part.strip().lstrip("#").strip()
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def build_post_struct(article: Mapping[str, Any]) -> dict[str, Any]:
    title = _clean(article.get("title"))
    content = article.get("content_md")
    if content is None:
        content = article.get("content")
    if not title:
        raise ValueError("文章缺少 title")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("文章缺少 content_md 或 content")

    tags = normalize_tags(article.get("tags"))
    categories = normalize_tags(article.get("categories"))
    # CNBlogs uses [Markdown] to decide how the body is rendered. When the
    # caller only supplies tags, mirror the historical adapter and use them as
    # categories too so the post still has a destination category.
    category_source = categories or tags
    post_categories = [MARKDOWN_CATEGORY]
    for category in category_source:
        if category not in post_categories:
            post_categories.append(category)
    return {
        "title": title,
        "description": content,
        "categories": post_categories,
        "mt_keywords": ",".join(tags),
    }


def load_article(path: str | Path) -> dict[str, Any]:
    article_path = Path(path)
    try:
        data = json.loads(article_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"文章 JSON 解析失败：{exc.msg}（第 {exc.lineno} 行）") from exc
    if not isinstance(data, dict):
        raise ValueError("文章 JSON 顶层必须是对象")
    return data


class CnblogsClient:
    """Thin MetaWeblog wrapper that turns XML-RPC faults into clear errors."""

    def __init__(
        self,
        endpoint: str,
        username: str,
        token: str,
        *,
        server_factory: Any = None,
    ) -> None:
        self.endpoint = endpoint
        self.username = username
        self.token = token
        factory = server_factory or xmlrpc.client.ServerProxy
        self._server = factory(endpoint)

    def _call(self, method: str, *args: Any) -> Any:
        try:
            namespace, name = method.split(".", 1)
            target = getattr(self._server, namespace)
            return getattr(target, name)(*args)
        except xmlrpc.client.Fault as exc:
            message = (exc.faultString or "").strip() or f"XML-RPC fault {exc.faultCode}"
            raise CnblogsError(f"博客园 RPC 调用失败：{message}") from exc
        except xmlrpc.client.ProtocolError as exc:
            raise CnblogsError(f"博客园 MetaWeblog 协议错误：HTTP {exc.errcode} {exc.errmsg}") from exc
        except OSError as exc:
            raise CnblogsError(f"无法连接博客园 MetaWeblog：{exc}") from exc

    def new_post(self, post: Mapping[str, Any], publish: bool = True) -> str:
        post_id = self._call(
            "metaWeblog.newPost",
            "",
            self.username,
            self.token,
            dict(post),
            bool(publish),
        )
        if post_id is None or _clean(post_id) == "":
            raise CnblogsError("博客园 newPost 没有返回 post_id")
        return _clean(post_id)

    def edit_post(self, post_id: str, post: Mapping[str, Any]) -> bool:
        result = self._call(
            "metaWeblog.editPost",
            post_id,
            self.username,
            self.token,
            dict(post),
            True,
        )
        if result is False:
            raise CnblogsError(f"博客园 editPost 拒绝了更新：{post_id}")
        return True

    def get_post(self, post_id: str) -> dict[str, Any]:
        result = self._call("metaWeblog.getPost", post_id, self.username, self.token)
        return result if isinstance(result, dict) else {}

    def get_recent_posts(self, limit: int = 10) -> list[dict[str, Any]]:
        result = self._call("metaWeblog.getRecentPosts", "", self.username, self.token, int(limit))
        return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []

    def get_categories(self) -> list[dict[str, Any]]:
        result = self._call("metaWeblog.getCategories", "", self.username, self.token)
        return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []

    def new_media_object(self, name: str, mime_type: str, data: bytes) -> str:
        payload = {
            "name": name,
            "type": mime_type,
            "bits": xmlrpc.client.Binary(data),
        }
        result = self._call("metaWeblog.newMediaObject", "", self.username, self.token, payload)
        if not isinstance(result, dict) or not _clean(result.get("url")):
            raise CnblogsError("博客园 newMediaObject 没有返回图片 URL")
        return _clean(result.get("url"))


def _post_url(client: CnblogsClient, post_id: str, blog_name: str) -> str:
    try:
        post = client.get_post(post_id)
        url = _clean(post.get("link") or post.get("permaLink"))
        if url:
            return url
    except CnblogsError:
        pass
    if blog_name:
        return f"https://www.cnblogs.com/{blog_name}/p/{post_id}.html"
    return f"https://www.cnblogs.com/p/{post_id}.html"


def _emit(payload: Mapping[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _publish(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    article = load_article(args.file)
    post = build_post_struct(article)
    publish = not args.draft
    if args.dry_run:
        return {"dry_run": True, "publish": publish, "post": post}
    config = load_config(env)
    client = CnblogsClient(config["endpoint"], config["username"], config["token"])
    post_id = client.new_post(post, publish=publish)
    return {
        "ok": True,
        "post_id": post_id,
        "url": _post_url(client, post_id, config["blog_name"]),
        "edit_url": f"https://i.cnblogs.com/posts/edit;postId={post_id}",
        "draft": not publish,
    }


def _update(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    article = load_article(args.file)
    post = build_post_struct(article)
    if args.dry_run:
        return {"dry_run": True, "post_id": args.post_id, "post": post}
    config = load_config(env)
    client = CnblogsClient(config["endpoint"], config["username"], config["token"])
    client.edit_post(args.post_id, post)
    return {
        "ok": True,
        "post_id": args.post_id,
        "url": _post_url(client, args.post_id, config["blog_name"]),
        "edit_url": f"https://i.cnblogs.com/posts/edit;postId={args.post_id}",
    }


def _check(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    config = load_config(env)
    client = CnblogsClient(config["endpoint"], config["username"], config["token"])
    posts = client.get_recent_posts(1)
    return {
        "ok": True,
        "endpoint": config["endpoint"],
        "blog_name": config["blog_name"] or None,
        "recent_posts_returned": len(posts),
    }


def _list(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    config = load_config(env)
    client = CnblogsClient(config["endpoint"], config["username"], config["token"])
    posts = client.get_recent_posts(args.limit)
    return {
        "ok": True,
        "posts": [
            {
                "post_id": _clean(item.get("postid") or item.get("post_id")),
                "title": _clean(item.get("title")),
                "url": _clean(item.get("link") or item.get("permaLink")),
                "date_created": _clean(item.get("dateCreated")),
                "draft": bool(item.get("post_status") == "draft"),
            }
            for item in posts
        ],
    }


def _upload_image(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    image_path = Path(args.file)
    data = image_path.read_bytes()
    if not data:
        raise ValueError("图片文件为空")
    name = args.name or image_path.name
    mime_type = args.mime or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if not mime_type.startswith("image/"):
        raise ValueError(f"不是图片文件：{name} ({mime_type})")
    config = load_config(env)
    client = CnblogsClient(config["endpoint"], config["username"], config["token"])
    url = client.new_media_object(name, mime_type, data)
    return {"ok": True, "url": url, "name": name, "mime": mime_type, "bytes": len(data)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="通过博客园 MetaWeblog 接口发布、更新文章和上传图片")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="校验凭据与 MetaWeblog 连通性")
    p_check.set_defaults(handler=_check)

    p_publish = sub.add_parser("publish", help="发布新文章")
    p_publish.add_argument("--file", required=True, help="文章 JSON 文件路径")
    p_publish.add_argument("--draft", action="store_true", help="保存为草稿")
    p_publish.add_argument("--dry-run", action="store_true", help="只校验并打印文章结构，不发请求")
    p_publish.set_defaults(handler=_publish)

    p_update = sub.add_parser("update", help="更新已有文章")
    p_update.add_argument("--post-id", required=True)
    p_update.add_argument("--file", required=True, help="文章 JSON 文件路径")
    p_update.add_argument("--dry-run", action="store_true", help="只校验并打印文章结构，不发请求")
    p_update.set_defaults(handler=_update)

    p_list = sub.add_parser("list", help="列出最近文章")
    p_list.add_argument("--limit", type=int, default=10)
    p_list.set_defaults(handler=_list)

    p_upload = sub.add_parser("upload-image", help="上传图片到博客园图片库并返回 URL")
    p_upload.add_argument("--file", required=True, help="本地图片路径")
    p_upload.add_argument("--name", default=None, help="上传后的文件名")
    p_upload.add_argument("--mime", default=None, help="覆盖 MIME 类型")
    p_upload.set_defaults(handler=_upload_image)
    return parser


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        payload = args.handler(args, env)
        _emit(payload)
        return 0
    except (CnblogsError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
