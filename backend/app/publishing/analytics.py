"""Traffic collection and weekly optimisation feedback for publishing.

The collector reads the user's own article metrics from each platform using
the saved Harbor browser session, stores a private snapshot, computes a
data-driven weekly review and leaves a short guidance block that the daily
publishing prompt reads before choosing/angles next week's articles.
"""

from __future__ import annotations

import json
import logging
import statistics
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .adapters.browser_support import http_client, load_storage_state, safe_error
from .store import publishing_user_root

logger = logging.getLogger(__name__)

_CST = ZoneInfo("Asia/Shanghai")
_LOCK = threading.RLock()
_PLATFORMS = ("cnblogs", "csdn", "juejin")
_PLATFORM_LABELS = {"cnblogs": "博客园", "csdn": "CSDN", "juejin": "稀土掘金"}
_CONCEPT_KEYWORDS = [
    "MCP", "Agent", "SSE", "SQLite", "Ollama", "DeepSeek", "Qwen", "GLM",
    "Kimi", "RAG", "vLLM", "Token", "Skill", "OAuth", "Python",
    "GitHub Actions", "SSRF", "API", "显存", "上下文", "工具调用",
    "回读", "并发", "发布", "测试", "教程", "实测", "部署", "安全",
    "面试", "简历", "重构", "模型", "开源", "Workflow", "LangGraph",
]


def _now() -> datetime:
    return datetime.now(_CST)


def _today() -> str:
    return _now().strftime("%Y-%m-%d")


def _analytics_dir(user_id: str) -> Path:
    path = publishing_user_root(user_id) / "analytics"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _iso_from_dt(value: datetime) -> str:
    return value.isoformat()


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=_CST)
        except (OverflowError, OSError, ValueError):
            return None
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        if raw.replace(".", "", 1).isdigit():
            return datetime.fromtimestamp(float(raw), tz=_CST)
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_CST)
        return parsed.astimezone(_CST)
    except (ValueError, OSError, OverflowError):
        return None


def _fetch_cnblogs() -> list[dict[str, Any]]:
    articles: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = 0
    with http_client("cnblogs", referer="https://i.cnblogs.com/posts", timeout=30.0) as client:
        for page in range(1, 30):
            response = client.get(
                "https://i.cnblogs.com/api/posts/list",
                params={"p": page, "cid": "", "t": 1, "cfg": 0, "search": "", "orderBy": "", "s": "", "scid": ""},
            )
            if response.status_code != 200:
                raise RuntimeError(f"博客园文章列表 HTTP {response.status_code}")
            payload = response.json() or {}
            rows = payload.get("postList") or []
            total = _int(payload.get("postsCount")) or total
            if not rows:
                break
            for row in rows:
                pid = str(row.get("id") or "")
                if not pid or pid in seen:
                    continue
                seen.add(pid)
                articles.append(
                    {
                        "platform": "cnblogs",
                        "id": pid,
                        "title": str(row.get("title") or ""),
                        "url": str(row.get("url") or ""),
                        "published_at": _iso_from_dt(_parse_datetime(row.get("datePublished")) or _now()),
                        "views": _int(row.get("viewCount")),
                        "likes": _int(row.get("diggCount")),
                        "comments": _int(row.get("feedBackCount")),
                        "collects": 0,
                        "displays": None,
                        "published": bool(row.get("isPublished")),
                    }
                )
            if total and len(articles) >= total:
                break
    return articles


def _fetch_csdn() -> list[dict[str, Any]]:
    state = load_storage_state("csdn") or {}
    username = ""
    for cookie in state.get("cookies") or []:
        if cookie.get("name") == "UserName" and cookie.get("value"):
            username = str(cookie.get("value"))
            break
    username = username or "weixin_56622231"
    articles: list[dict[str, Any]] = []
    total = 0
    with http_client("csdn", referer=f"https://blog.csdn.net/{username}", timeout=30.0) as client:
        for page in range(1, 15):
            response = client.get(
                "https://blog.csdn.net/community/home-api/v1/get-business-list",
                params={"page": page, "size": 100, "businessType": "blog", "username": username, "noMore": "false"},
            )
            if response.status_code != 200:
                raise RuntimeError(f"CSDN 文章列表 HTTP {response.status_code}")
            payload = response.json() or {}
            data = payload.get("data") or {}
            rows = data.get("list") or []
            total = _int(data.get("total")) or total
            if not rows:
                break
            for row in rows:
                aid = str(row.get("articleId") or "")
                if not aid:
                    continue
                articles.append(
                    {
                        "platform": "csdn",
                        "id": aid,
                        "title": str(row.get("title") or ""),
                        "url": str(row.get("url") or f"https://blog.csdn.net/{username}/article/details/{aid}"),
                        "published_at": _iso_from_dt(_parse_datetime(row.get("postTime")) or _now()),
                        "views": _int(row.get("viewCount")),
                        "likes": _int(row.get("diggCount")),
                        "comments": _int(row.get("commentCount")),
                        "collects": _int(row.get("collectCount")),
                        "displays": None,
                        "published": True,
                    }
                )
            if total and len(articles) >= total:
                break
    return articles


def _fetch_juejin() -> list[dict[str, Any]]:
    articles: list[dict[str, Any]] = []
    with http_client("juejin", referer="https://juejin.cn/creator/home", timeout=30.0) as client:
        response = client.post(
            "https://api.juejin.cn/content_api/v1/article/list_by_user",
            params={"aid": "2608", "spider": "0"},
            json={"cursor": "0", "limit": 20},
        )
        if response.status_code != 200:
            raise RuntimeError(f"掘金文章列表 HTTP {response.status_code}")
        payload = response.json() or {}
        rows = payload.get("data") or []
        if not isinstance(rows, list):
            rows = []
        for row in rows:
            info = row.get("article_info") or row
            aid = str(info.get("article_id") or row.get("article_id") or "")
            if not aid:
                continue
            published = _parse_datetime(info.get("ctime")) or _now()
            tags = [str(tag.get("tag_name") or "") for tag in (row.get("tags") or []) if isinstance(tag, dict)]
            category = (row.get("category") or {}).get("category_name") or ""
            articles.append(
                {
                    "platform": "juejin",
                    "id": aid,
                    "title": str(info.get("title") or ""),
                    "url": f"https://juejin.cn/post/{aid}",
                    "published_at": _iso_from_dt(published),
                    "views": _int(info.get("view_count")),
                    "likes": _int(info.get("digg_count")),
                    "comments": _int(info.get("comment_count")),
                    "collects": _int(info.get("collect_count")),
                    "displays": _int(info.get("display_count")),
                    "published": True,
                    "category": str(category),
                    "tags": tags,
                }
            )
    return articles


_FETCHERS = {"cnblogs": _fetch_cnblogs, "csdn": _fetch_csdn, "juejin": _fetch_juejin}


def collect_traffic(user_id: str, platforms: list[str] | None = None, *, date: str | None = None) -> dict[str, Any]:
    """Collect article metrics for the selected platforms and persist a snapshot."""
    selected = [p for p in (platforms or list(_PLATFORMS)) if p in _FETCHERS]
    day = date or _today()
    snapshot: dict[str, Any] = {"date": day, "generated_at": _iso_from_dt(_now()), "platforms": {}}
    for platform in selected:
        try:
            articles = _FETCHERS[platform]()
            snapshot["platforms"][platform] = {"ok": True, "count": len(articles), "articles": articles, "error": None}
        except Exception as exc:  # noqa: BLE001
            message = safe_error(exc, f"{platform} 流量采集失败")
            logger.warning("Traffic collection failed for %s: %s", platform, message)
            snapshot["platforms"][platform] = {"ok": False, "count": 0, "articles": [], "error": message}
    path = _analytics_dir(user_id) / "snapshots" / f"{day}.json"
    _write_private(path, json.dumps(snapshot, ensure_ascii=False, indent=2))
    summary = {p: {"ok": v["ok"], "count": v["count"], "error": v["error"]} for p, v in snapshot["platforms"].items()}
    return {"date": day, "path": str(path), "summary": summary, "snapshot": snapshot}


def _article_dt(article: dict[str, Any]) -> datetime:
    return _parse_datetime(article.get("published_at")) or _now()


def _median(values: list[int]) -> float:
    return round(float(statistics.median(values)), 1) if values else 0.0


def _concept_stats(articles: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ranked: list[dict[str, Any]] = []
    for keyword in _CONCEPT_KEYWORDS:
        key = keyword.casefold()
        matched = [a for a in articles if key in str(a.get("title") or "").casefold()]
        if len(matched) < 2:
            continue
        ranked.append(
            {
                "keyword": keyword,
                "count": len(matched),
                "median_views": _median([_int(a.get("views")) for a in matched]),
                "sum_views": sum(_int(a.get("views")) for a in matched),
            }
        )
    ranked.sort(key=lambda item: (item["median_views"], item["count"]), reverse=True)
    return ranked[:8], list(reversed(ranked[-6:]))


def analyze_traffic(snapshot: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Turn a traffic snapshot into concrete per-platform weekly insights."""
    current = now or _now()
    platforms_out: dict[str, Any] = {}
    guidance_parts: list[str] = []
    for platform, entry in (snapshot.get("platforms") or {}).items():
        articles = entry.get("articles") or []
        normalised: list[dict[str, Any]] = []
        for raw in articles:
            dt = _article_dt(raw)
            age_hours = (current - dt).total_seconds() / 3600.0
            normalised.append({**raw, "_dt": dt, "_age_hours": age_hours, "views": _int(raw.get("views"))})
        mature = [a for a in normalised if a["_age_hours"] >= 48]
        last7 = [a for a in normalised if a["_age_hours"] <= 7 * 24]
        prev7 = [a for a in normalised if 7 * 24 < a["_age_hours"] <= 14 * 24]
        last30_mature = [a for a in mature if a["_age_hours"] <= 30 * 24]
        top30 = sorted(last30_mature, key=lambda a: a["views"], reverse=True)[:8]
        bottom30 = sorted(last30_mature, key=lambda a: a["views"])[:8]
        top_concepts, bottom_concepts = _concept_stats(last30_mature)
        recent_mature = [a for a in mature if a["_age_hours"] <= 7 * 24]
        recent_median = _median([a["views"] for a in recent_mature])
        baseline_median = _median([a["views"] for a in last30_mature])
        delta_pct = round((recent_median - baseline_median) / baseline_median * 100, 1) if baseline_median else 0.0
        recent_displays = [_int(a.get("displays")) for a in normalised[:2] if a.get("displays") is not None]
        suggested_daily = {"cnblogs": 2, "csdn": 3, "juejin": 2}.get(platform, 1)
        reason = ""
        if platform == "juejin" and len(recent_displays) >= 2 and statistics.median(recent_displays) < 100:
            suggested_daily = 1
            reason = f"最近 2 篇 48h 展现中位 {int(statistics.median(recent_displays))} < 100，按 playbook 降为每天 1 篇"
        def _out(a: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": a.get("id"),
                "title": a.get("title"),
                "url": a.get("url"),
                "published_at": _iso_from_dt(a["_dt"]),
                "views": a["views"],
                "likes": _int(a.get("likes")),
                "comments": _int(a.get("comments")),
                "collects": _int(a.get("collects")),
                "displays": a.get("displays"),
            }
        platforms_out[platform] = {
            "label": _PLATFORM_LABELS.get(platform, platform),
            "total_articles": len(normalised),
            "last_7d": {
                "count": len(last7),
                "views": sum(a["views"] for a in last7),
                "median_views": _median([a["views"] for a in last7]),
                "mature_median_views": recent_median,
            },
            "previous_7d": {
                "count": len(prev7),
                "views": sum(a["views"] for a in prev7),
                "median_views": _median([a["views"] for a in prev7]),
            },
            "last_30d_mature_median": baseline_median,
            "recent_vs_baseline_pct": delta_pct,
            "recent_48h_display_median": int(statistics.median(recent_displays)) if recent_displays else None,
            "suggested_daily": suggested_daily,
            "frequency_reason": reason,
            "top_concepts": top_concepts,
            "bottom_concepts": bottom_concepts,
            "top_30d": [_out(a) for a in top30],
            "bottom_30d": [_out(a) for a in bottom30],
            "latest": [_out(a) for a in normalised[:10]],
            "error": entry.get("error"),
        }
        if not entry.get("ok"):
            guidance_parts.append(f"{_PLATFORM_LABELS.get(platform, platform)} 采集失败：{entry.get('error')}")
            continue
        top_kw = "、".join(f"{c['keyword']}（中位 {int(c['median_views'])} 阅读/{c['count']} 篇）" for c in top_concepts[:5]) or "暂无足够样本"
        low_kw = "、".join(c["keyword"] for c in bottom_concepts[:4]) or "暂无"
        trend_text = "高于" if delta_pct >= 0 else "低于"
        guidance_parts.append(
            f"{_PLATFORM_LABELS.get(platform, platform)}：近 7 天成熟文中位 {int(recent_median)} 阅读，"
            f"{trend_text}近 30 天中位 {int(baseline_median)}（{delta_pct:+.1f}%）；高流量主题：{top_kw}；"
            f"低流量主题词：{low_kw}；每日篇数建议 {suggested_daily}{('（' + reason + '）') if reason else ''}。"
        )
    guidance = (
        "以最近三平台真实阅读/展现数据为准："
        + " ".join(guidance_parts)
        + " 写作规则：标题前 15 字必须出现读者会搜索的具体对象/工具/模型名或报错词，写清可验证结果；"
          "少写只讲 Harbor 内部改动的开发流水账（如“我补了 N 条测试/我写了 N 行/版本历史旧坑”），"
          "除非能落到读者可复用的通用教程、故障排查或可验证实测；优先 MCP、Agent 工具调用、DeepSeek/Ollama/vLLM 部署、RAG、SQLite/SSE 排障等已被数据验证的主题。"
    )
    return {
        "generated_at": _iso_from_dt(current),
        "date": snapshot.get("date") or current.strftime("%Y-%m-%d"),
        "platforms": platforms_out,
        "guidance": guidance,
    }


def build_report(insights: dict[str, Any]) -> str:
    """Render a compact Chinese weekly traffic review in Markdown."""
    lines = [f"# 三平台内容流量周报 · {insights.get('date')}", "", f"生成时间：{insights.get('generated_at')}", ""]
    lines.append("## 总览")
    lines.append("")
    lines.append("| 平台 | 7 天成熟文中位阅读 | 前 7 天中位 | 30 天中位 | 环比 | 48h 展现中位 | 建议日更 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for key, p in (insights.get("platforms") or {}).items():
        if p.get("error"):
            lines.append(f"| {p.get('label', key)} | 采集失败：{p['error']} | - | - | - | - | - |")
            continue
        l7 = p.get("last_7d") or {}
        p7 = p.get("previous_7d") or {}
        lines.append(
            f"| {p.get('label', key)} | {l7.get('mature_median_views', 0)} | {p7.get('median_views', 0)} | "
            f"{p.get('last_30d_mature_median', 0)} | {p.get('recent_vs_baseline_pct', 0):+.1f}% | "
            f"{p.get('recent_48h_display_median') if p.get('recent_48h_display_median') is not None else '-'} | {p.get('suggested_daily')} |"
        )
    lines.append("")
    for key, p in (insights.get("platforms") or {}).items():
        lines.append(f"## {p.get('label', key)}")
        lines.append("")
        if p.get("error"):
            lines.append(f"采集失败：{p['error']}")
            lines.append("")
            continue
        if p.get("frequency_reason"):
            lines.append(f"- 频控：{p['frequency_reason']}")
        top_kw = "；".join(f"**{c['keyword']}** {c['count']} 篇 / 中位 {int(c['median_views'])}" for c in (p.get("top_concepts") or [])[:6])
        low_kw = "；".join(f"{c['keyword']} {c['count']} 篇 / 中位 {int(c['median_views'])}" for c in (p.get("bottom_concepts") or [])[:5])
        lines.append(f"- 高流量主题词：{top_kw or '样本不足'}")
        lines.append(f"- 低流量主题词：{low_kw or '样本不足'}")
        lines.append("")
        lines.append("**近 30 天高阅读文章（成熟稿）**")
        lines.append("")
        for a in p.get("top_30d") or []:
            dt = str(a.get("published_at") or "")[:10]
            lines.append(f"- {dt} · {a['views']} 阅读 · [{a['title']}]({a.get('url') or ''})")
        lines.append("")
        lines.append("**近 30 天低阅读文章（成熟稿，优先复盘/改写）**")
        lines.append("")
        for a in p.get("bottom_30d") or []:
            dt = str(a.get("published_at") or "")[:10]
            lines.append(f"- {dt} · {a['views']} 阅读 · [{a['title']}]({a.get('url') or ''})")
        lines.append("")
    lines.append("## 下周写作策略（自动注入每日写作）")
    lines.append("")
    lines.append(str(insights.get("guidance") or ""))
    lines.append("")
    return "\n".join(lines)


def weekly_review(user_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    """Collect metrics, compute the weekly review, and persist report + guidance."""
    collected = collect_traffic(user_id)
    insights = analyze_traffic(collected["snapshot"])
    report_md = build_report(insights)
    analytics_dir = _analytics_dir(user_id)
    day = collected["date"]
    report_path = analytics_dir / "reports" / f"{day}.md"
    latest_path = analytics_dir / "latest.json"
    if not dry_run:
        _write_private(report_path, report_md)
        _write_private(latest_path, json.dumps({**insights, "report_path": str(report_path)}, ensure_ascii=False, indent=2))
    return {
        "ok": all(v.get("ok") for v in (collected["snapshot"].get("platforms") or {}).values()),
        "date": day,
        "dry_run": bool(dry_run),
        "collected": collected["summary"],
        "report_path": str(report_path) if not dry_run else None,
        "guidance": insights["guidance"],
        "platforms": {
            key: {
                "last_7d": p.get("last_7d"),
                "previous_7d": p.get("previous_7d"),
                "last_30d_mature_median": p.get("last_30d_mature_median"),
                "recent_vs_baseline_pct": p.get("recent_vs_baseline_pct"),
                "recent_48h_display_median": p.get("recent_48h_display_median"),
                "suggested_daily": p.get("suggested_daily"),
                "frequency_reason": p.get("frequency_reason"),
                "top_concepts": (p.get("top_concepts") or [])[:5],
                "bottom_concepts": (p.get("bottom_concepts") or [])[:5],
                "top_30d": (p.get("top_30d") or [])[:5],
                "bottom_30d": (p.get("bottom_30d") or [])[:5],
                "error": p.get("error"),
            }
            for key, p in insights["platforms"].items()
        },
        "report_md": report_md,
    }


def load_latest_insights(user_id: str) -> dict[str, Any] | None:
    path = _analytics_dir(user_id) / "latest.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def traffic_guidance(user_id: str) -> str:
    data = load_latest_insights(user_id)
    if not data:
        return ""
    return str(data.get("guidance") or "")


def should_skip_slot(user_id: str, platform: str, kind: str) -> str:
    data = load_latest_insights(user_id)
    if not data:
        return ""
    p = (data.get("platforms") or {}).get(platform) or {}
    suggested = p.get("suggested_daily")
    if platform == "juejin" and kind == "opinion" and suggested == 1:
        return str(p.get("frequency_reason") or "流量复盘建议本周降低掘金发布频率")
    return ""
