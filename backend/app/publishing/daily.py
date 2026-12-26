"""Scheduled daily article generation and publishing for Harbor.

This module is the deterministic backend behind the Harbor daily publishing
scheduled tasks. It rotates curated, concrete AI/Agent topics, generates
articles through the writing assistant's model fallback chain, applies a
de-AI-tone quality gate, creates covers/diagrams locally, validates through
the platform adapter preflight, publishes once and records the result.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import assist, automation_images, automation_style
from . import profile as publishing_profile
from .adapters.base import PlatformError
from .registry import get_adapter
from .store import create_draft, create_publication, publishing_user_root

logger = logging.getLogger(__name__)

_CST = ZoneInfo("Asia/Shanghai")
_STATE_LOCK = threading.RLock()

PLATFORM_KINDS: dict[str, list[str]] = {
    "cnblogs": ["tutorial", "practice"],
    "csdn": ["tutorial", "practice", "story"],
    "juejin": ["tutorial", "opinion"],
}

PLATFORM_NAMES = {"cnblogs": "博客园", "csdn": "CSDN", "juejin": "稀土掘金"}
KIND_LABELS = {
    "tutorial": "实操教程 / 技术长文",
    "practice": "工程实践 / 实测复盘",
    "opinion": "观点评论 / 项目复盘",
    "story": "AI 场景技术故事",
}

# (hard minimum, draft prompt target minimum, target maximum) in visible chars.
_LENGTH_RULES: dict[tuple[str, str], tuple[int, int, int]] = {
    ("cnblogs", "tutorial"): (1400, 1800, 2600),
    ("cnblogs", "practice"): (1200, 1600, 2400),
    ("csdn", "tutorial"): (1700, 2100, 3000),
    ("csdn", "practice"): (1300, 1600, 2400),
    ("csdn", "story"): (750, 900, 1300),
    ("juejin", "tutorial"): (2500, 3000, 4200),
    ("juejin", "opinion"): (1800, 2100, 3000),
}

_TOPICS: dict[str, list[dict[str, Any]]] = {
    "tutorial": [
        {
            "id": "streaming-ndjson",
            "title_hint": "把 AI 写稿做成流式输出：NDJSON 增量解析的 4 个坑",
            "keywords": ["流式输出", "NDJSON", "AI 写作"],
            "brief": (
                "真实项目记录（Harbor v0.2.0）：后端用 FastAPI StreamingResponse 输出 NDJSON，事件为 attempt/delta/done/error；"
                "初稿是 JSON，需要从流式内容中实时解出 content_md，必须处理转义引号、换行、\\uXXXX 以及分块把转义序列截断；"
                "润色动作直接流式返回 Markdown；前端用 Fetch Reader 解析 NDJSON，并用 AbortController 做「停止生成」；"
                "线上实测 106 个事件、104 个增量片段拼成 462 字正文，记录 1304 tokens；中止的生成不记入写作用量账本。"
            ),
        },
        {
            "id": "model-fallback-chain",
            "title_hint": "免费模型返回 503 时：给写作工作台接一条三级降级链",
            "keywords": ["模型降级", "免费模型", "AI 写作"],
            "brief": (
                "真实项目记录（Harbor v0.1.0）：主链路 OrcaRouter 免费 DeepSeek，备用 Z.ai 免费 GLM 4.5 Flash 和 Astra 免费池；"
                "单次模型尝试总超时 75 秒，遇到异常、空输出或 JSON 格式错误就切换下一个候选；全部失败才向调用方返回错误；"
                "一次生成跨模型回退时累计实际 token 消耗；配置通过 config.yaml 的 fallbacks 声明，密钥只放在 .env；"
                "测试覆盖回退、格式错误、全部失败与用量记录，共 31 个相关测试通过。"
            ),
        },
        {
            "id": "batch-drafting-queue",
            "title_hint": "批量写稿队列：4 个选题串行生成，服务重启也不留假运行状态",
            "keywords": ["批量任务", "任务队列", "AI 写作"],
            "brief": (
                "真实项目记录（Harbor v0.3.0）：AI 写作弹窗支持最多 4 个选题，一行一个并自动去重；"
                "每个任务持久化到 assist_batches/{id}.json，串行调用模型回退链并逐项更新 pending/running/completed/failed；"
                "成功结果自动保存为正式稿件并生成首版版本快照；单个选题失败不阻塞后续；"
                "进程重启后，不在当前进程活动集合中的 running 任务会在下次读取时标记为失败并写明中断原因；"
                "线上实测 2 个选题约 11.4 秒完成，保存 2 篇稿件，记录 2408 tokens。"
            ),
        },
        {
            "id": "mcp-python-tool",
            "title_hint": "MCP 工具开发上手：用 Python 写一个带错误处理的工具服务",
            "keywords": ["MCP", "Python", "AI Agent"],
            "brief": (
                "写一篇偏实操的 MCP 工具开发教程：从工具描述、JSON Schema 参数校验、错误返回、超时与重试边界讲起，"
                "给出一个可复制的最小 Python 示例（例如查询本地 SQLite 或执行只读文本统计的工具），说明如何用 stdio 或 HTTP 接入支持工具调用的客户端。"
                "不要编造具体版本号、性能数字或某家公司新闻；明确提醒读者按自己使用的 SDK 版本核对接口。"
            ),
        },
        {
            "id": "usage-ledger",
            "title_hint": "AI 写作用量账本：别只记次数，把 token 和失败回退也记下来",
            "keywords": ["Token 用量", "写作助手", "用量统计"],
            "brief": (
                "真实项目记录（Harbor v0.1.0）：按用户保存 assist_usage.json，包含终身累计（请求/成功/失败/输入 token/输出 token/total tokens）、"
                "最近 30 天日序列、按模型统计和最近 20 条生成记录；模型响应通过 LangChain usage_metadata 读取 token，缺失时回退 response_metadata.token_usage；"
                "模型返回格式错误或中途失败也会把失败模型与消耗的 token 记入；不保存提示词与正文；文件权限 600；"
                "前端弹窗显示今日次数/约 tokens/累计次数，概览页用 7 天柱状图和模型分布展示。"
            ),
        },
    ],
    "practice": [
        {
            "id": "preflight-blog-fields",
            "title_hint": "博客园投稿候选区与封面：发布前检查绕不开的 5 个字段",
            "keywords": ["博客园", "发布前检查", "封面"],
            "brief": (
                "真实项目记录（Harbor 发布工作台）：博客园严格预检要求摘要、slug、6–10 个标签、合集、题图、is_aigc=true、允许评论、RSS、主页显示，"
                "并且正文至少 2 张图片；投稿到首页候选区要求 post_type=1（随笔形态）且同时开启 display_on_home；"
                "网站分类有 3 小时同分类限 1 篇的限制，两篇同日活动不能投同一网站分类；题图与正文图片要落到博客园图床，正文首行不能重复标题；"
                "slug 只允许字母数字下划线连字符，最长 150。"
            ),
        },
        {
            "id": "csdn-modal-fields",
            "title_hint": "CSDN 发布弹窗字段实测：标签、专栏、定时发布分别卡在哪",
            "keywords": ["CSDN", "定时发布", "发布弹窗"],
            "brief": (
                "真实项目记录（Harbor 发布工作台）：CSDN 发布弹窗有 29 个可选专栏；标签输入需要先清空自动恢复的预选标签再逐个添加；"
                "定时发布弹窗以 15 分钟为步长，只支持当前时间 4 小时后到 7 天内；发布设置要关闭 GitCode 备份、选择创作声明与模板；"
                "正文图片必须走 CSDN 图床，封面 3:2 上传；严格预检要求摘要 10–256 字、标签 6–8 个、至少一个专栏和封面；"
                "发布后要打开公开页回读标题、正文片段、标签与公开状态，不能只看提交成功。"
            ),
        },
        {
            "id": "juejin-cover-tags",
            "title_hint": "掘金冷启动配置复盘：1200×675 封面、标签回读与摘要长度",
            "keywords": ["掘金", "封面", "标签"],
            "brief": (
                "真实项目记录（Harbor 发布工作台）：掘金严格预检要求摘要、至少 2 个标签（最多 5 个）、分类、封面，摘要超过 100 字会失败；"
                "封面必须通过发布面板上传到掘金自带图床，推荐 1200×675；分类来自实时接口，账号专栏通过 column/self_center_list 拉取；"
                "发布流程是草稿 API 创建后补填发布面板（分类、嵌套标签结构、封面、摘要），捕获 article/publish 响应的 article_id，"
                "再带 CDN 索引重试回读文章页，核对标签与公开链接。"
            ),
        },
        {
            "id": "ndjson-cancel-review",
            "title_hint": "一次流式写作的中断复盘：停止生成后，哪些状态该被清掉",
            "keywords": ["流式输出", "取消请求", "前端状态"],
            "brief": (
                "真实项目记录（Harbor）：点击「停止生成」时前端 AbortController 中止 fetch，requestId 递增让旧回调失效，"
                "恢复表单并清空流式预览；后端生成器收到 CancelledError 后直接向上抛出，不写 usage 记录；"
                "结果是停止生成不增加今日次数；而模型返回内容格式不合法或全部失败会写失败记录与失败模型列表，方便排查。"
            ),
        },
        {
            "id": "token-ledger-review",
            "title_hint": "一次 Code Review：用量账本为什么按用户落盘而不是塞进数据库迁移",
            "keywords": ["用量账本", "存储设计", "Code Review"],
            "brief": (
                "真实项目记录（Harbor）：发布域数据按用户目录存 JSON，assist_usage.json 使用线程锁与临时文件原子替换写入并设 600 权限；"
                "日序列只保留最近 30 天、最近记录保留 20 条，但终身累计不改；损坏 JSON 时回退为空账本而不让写作功能崩溃；"
                "好处是零数据库迁移、和发布草稿同域；代价是单进程写锁，适合自托管单实例。"
            ),
        },
    ],
    "opinion": [
        {
            "id": "selfhost-publishing",
            "title_hint": "自托管 AI 写作工作台：把发布从浏览器脚本搬进服务端之后",
            "keywords": ["自托管", "内容发布", "AI 工作台"],
            "brief": (
                "真实项目记录（Harbor）：从旧版浏览器脚本迁移到服务端发布工作台，拆成平台适配器、严格预检、发布、回读复检四层；"
                "四个平台（博客园、CSDN、掘金、MetaWeblog）接同一套草稿/版本/媒体库/发布记录；"
                "服务端用 systemd 管理，香港反代做 TLS 终结，上海源站保留 X-Forwarded-Proto；开放注册已关闭。"
                "观点：自动化发布真正难的不是写稿，而是让每次发布可回读、可追踪、失败不重复发。"
            ),
        },
        {
            "id": "why-ai-articles-look-fake",
            "title_hint": "为什么 AI 技术文章一眼假：缺的不是提示词，是具体现场和验证",
            "keywords": ["AI 写作", "内容质量", "技术写作"],
            "brief": (
                "观点：AI 腔通常来自三件事——开头宏大、段落长度整齐、只有结论没有过程。"
                "可用的改法是强制写清一次真实问题、输入与输出、失败/限制以及如何验证；不要编造公司新闻和精确数据；"
                "结合 Harbor 把系统提示改为避免机械「首先/其次/最后」「不是…而是…」、用具体事实和步骤展开、并加一道去 AI 腔润色门。"
                "不要写成空泛宣言，要给出读者今天能照着改稿的具体检查项。"
            ),
        },
        {
            "id": "fallback-not-just-keys",
            "title_hint": "多模型降级不是多配几把 Key：超时、格式错误和用量才是坑",
            "keywords": ["模型降级", "工程实践", "AI 应用"],
            "brief": (
                "观点：免费模型池看起来只要加备用 key，真实跑起来要处理 503/429、单次超时、流式中断、返回空 content、JSON 解析失败、"
                "回退时累计 token、以及全部失败后的明确错误；Harbor 把每次尝试限制 75 秒并按 fallbacks 顺序切换，"
                "返回格式不合格算失败并尝试下一个模型；用量记录同时记失败模型，方便判断是额度还是格式问题。"
            ),
        },
        {
            "id": "automation-boundaries",
            "title_hint": "内容发布自动化别急着全自动：我在 Harbor 里拆了四层边界",
            "keywords": ["内容自动化", "发布系统", "AI 工作流"],
            "brief": (
                "观点：把写稿、预检、发布、回读拆开；AI 写作只填编辑器，不自动发布；发布前必须过平台适配器的严格预检与内容画像禁区；"
                "发布记录保存返回字段与复检结果，失败不自动重试以免重复发文；批量任务自动保存草稿但人仍然可以打开逐篇校对。"
                "讨论哪些环节可以无人值守、哪些必须保留人工闸门。"
            ),
        },
    ],
    "story": [
        {
            "id": "story-503-night",
            "title_hint": "凌晨排查模型 503：一次写作任务失败留下的三条记录",
            "keywords": ["模型 503", "故障排查", "AI 写作"],
            "brief": (
                "以 Harbor 项目真实故障为背景的第一人称技术故事：所有备用模型名过期，Astra 免费池又返回 503；"
                "先看到 404 model_not_found，换模型后遇到 503；随后在本地实测备用网关，把 OrcaRouter、Z.ai、Astra 排成三级降级链；"
                "顺带补上用量账本，让成功、失败、失败模型列表和 token 都能追溯。写清时间线、命令输出和最终 766 tokens 的验证结果，不编造人物与对话。"
            ),
        },
        {
            "id": "story-csdn-modal",
            "title_hint": "CSDN 定时发布少选了一个专栏：我从弹窗 DOM 里找回流程",
            "keywords": ["CSDN", "定时发布", "调试"],
            "brief": (
                "以 Harbor 适配器真实调试为背景：CSDN 发布弹窗里预选标签会被编辑器自动恢复，专栏多选会反选，定时发布弹窗按 15 分钟步长；"
                "写清如何观察 DOM 状态、先清空预选标签再逐个添加、先取消其他专栏再点目标专栏、最后回读弹窗与文章页确认。"
                "第一人称、具体动作和日志，不编造真实用户或公司，不升华鸡汤。"
            ),
        },
        {
            "id": "story-stream-stop",
            "title_hint": "一条 NDJSON 流卡住之后：我为什么给写稿加了停止按钮",
            "keywords": ["流式输出", "停止生成", "前端"],
            "brief": (
                "以 Harbor 流式写作验收为背景：模型先长时间没有 content 增量，首次 delta 在约 5.4 秒才到，随后 0.6 秒内推完 104 个增量；"
                "用户等待时需要一个明确的「停止生成」；实现上用 AbortController + requestId 防旧回调，取消不记 usage，错误才记失败；"
                "写清界面状态和测试方式，不编造对话。"
            ),
        },
        {
            "id": "story-batch-restart",
            "title_hint": "服务重启后批量写稿卡在 running：一条状态机的补丁",
            "keywords": ["批量任务", "服务重启", "状态机"],
            "brief": (
                "以 Harbor v0.3.0 批量子系统为背景：任务持久化 JSON，进程内活动集合跟踪真正运行的批次；"
                "服务重启后残留 running 状态，在下次读取时检测到不在活动集合就标记 failed 并给每项写中断原因；"
                "同时测试部分失败不阻塞、成功稿件保留、全部失败汇总错误。第一人称工程复盘，不编造人物。"
            ),
        },
    ],
}

_PLATFORM_TAGS: dict[str, list[str]] = {
    "cnblogs": ["AI Agent", "大模型", "AI 编程", "Python", "工程实践", "Harbor", "发布工作台", "自动化"],
    "csdn": ["AI Agent", "大模型", "人工智能", "AI 编程", "Python", "Harbor", "自动化"],
    "juejin": ["人工智能", "AI 编程", "Agent", "后端", "大模型"],
}
_TAG_TARGETS = {"cnblogs": 8, "csdn": 7, "juejin": 4}


class DailyPublishError(RuntimeError):
    """Raised when a daily slot cannot produce or publish a qualifying article."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _local_date(date: str | None = None) -> str:
    if date:
        return date
    return datetime.now(_CST).strftime("%Y-%m-%d")


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass


def _state_path(user_id: str, date: str, platform: str, kind: str) -> Path:
    return publishing_user_root(user_id) / "automation" / "runs" / date / f"{platform}-{kind}.json"


def _state_read(user_id: str, date: str, platform: str, kind: str) -> dict[str, Any] | None:
    with _STATE_LOCK:
        return _read_json(_state_path(user_id, date, platform, kind))


def _state_write(user_id: str, date: str, platform: str, kind: str, state: dict[str, Any]) -> None:
    with _STATE_LOCK:
        _write_json(_state_path(user_id, date, platform, kind), state)


def _asset_dir(user_id: str, date: str) -> Path:
    return publishing_user_root(user_id) / "automation" / "assets" / date


def select_topic(platform: str, kind: str, date: str | None = None) -> dict[str, Any]:
    entries = _TOPICS.get(kind) or _TOPICS["tutorial"]
    day = datetime.strptime(_local_date(date), "%Y-%m-%d").toordinal()
    offset = {"cnblogs": 0, "csdn": 2, "juejin": 1}.get(platform, 0)
    kind_offset = {"tutorial": 0, "practice": 2, "opinion": 1, "story": 3}.get(kind, 0)
    index = (day + offset + kind_offset) % len(entries)
    if platform == "csdn" and kind == "practice":
        index = (index + 1) % len(entries)
    return dict(entries[index])


def _visible_chars(content: str) -> int:
    without_images = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", content)
    without_html = re.sub(r"<img\b[^>]*>", "", without_images, flags=re.IGNORECASE)
    return len(re.sub(r"\s+", "", without_html))


def _strip_leading_h1(content: str, title: str) -> str:
    lines = content.strip().splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.match(r"^#\s+", lines[0]):
        first = re.sub(r"^#\s+", "", lines[0]).strip()
        if not title or first.casefold() == title.strip().casefold() or len(first) > 2:
            lines = lines[1:]
            while lines and not lines[0].strip():
                lines.pop(0)
    return "\n".join(lines).strip()


def _clean_content(content: str, title: str) -> str:
    cleaned = content.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
    return _strip_leading_h1(cleaned, title)


def _truncate_text(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split()).strip()
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit - 1]
    for separator in ("。", "；", "，", " "):
        index = cut.rfind(separator)
        if index >= limit // 2:
            cut = cut[:index]
            break
    return cut.rstrip("，,；;、 ") + "…"


def _normalize_title(title: str, platform: str, topic: dict[str, Any]) -> str:
    cleaned = " ".join(str(title or "").split()).strip().strip("#").strip('"“”「」')
    keyword = str((topic.get("keywords") or [""])[0] or "").strip()
    if not cleaned:
        cleaned = str(topic.get("title_hint") or "AI 工程实践")
    if keyword and keyword.casefold() not in cleaned.casefold() and len(cleaned) <= 70:
        cleaned = f"{keyword}｜{cleaned}"
    limits = {"cnblogs": 80, "csdn": 90, "juejin": 38}
    return _truncate_text(cleaned, limits.get(platform, 80))


def _normalize_summary(summary: str, platform: str, topic: dict[str, Any], title: str) -> str:
    limits = {"cnblogs": 160, "csdn": 220, "juejin": 96}
    cleaned = " ".join(str(summary or "").split()).strip()
    cleaned = re.sub(
        r"^(?:本文|这篇文章)(?:主要)?(?:将)?(?:介绍|分享|聚焦|围绕|梳理)?[：:，,、\s]*",
        "",
        cleaned,
    ).strip()
    cleaned = re.sub(r"^(?:带领|帮助|引导)读者|^带你", "", cleaned).strip()
    if len(cleaned) < 20:
        cleaned = f"围绕「{title}」整理可复现的步骤、坑点与验证方式，内容来自真实工程实践。"
    cleaned = _truncate_text(cleaned, limits.get(platform, 160))
    if platform == "juejin" and len(cleaned) < 50:
        tail = "文中给出具体操作与验证步骤，并说明适用边界。"
        cleaned = _truncate_text(f"{cleaned}{tail}", 96)
    return cleaned


def _normalize_tags(raw_tags: Any, platform: str, topic: dict[str, Any]) -> list[str]:
    target = _TAG_TARGETS.get(platform, 6)
    candidates: list[str] = []
    if isinstance(raw_tags, list):
        candidates.extend(str(item).strip().lstrip("#") for item in raw_tags if str(item).strip())
    elif isinstance(raw_tags, str):
        candidates.extend(item.strip().lstrip("#") for item in re.split(r"[,，\n]", raw_tags) if item.strip())
    candidates.extend(str(item).strip() for item in (topic.get("keywords") or []) if str(item).strip())
    candidates.extend(_PLATFORM_TAGS.get(platform, []))
    tags: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        cleaned = item[:40]
        key = re.sub(r"\s+", "", cleaned).casefold()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        tags.append(cleaned)
        if len(tags) >= target:
            break
    return tags


def _build_instructions(platform: str, kind: str, topic: dict[str, Any], date: str) -> str:
    hard_min, target_min, target_max = _LENGTH_RULES[(platform, kind)]
    platform_name = PLATFORM_NAMES[platform]
    kind_label = KIND_LABELS[kind]
    structures = {
        "tutorial": "先给结论和适用场景 → 环境/依赖 → 分步实现（至少 1 段可复制代码或命令）→ 实测/验证结果 → 踩坑 3–5 条 → FAQ 3 条",
        "practice": "一个具体问题或实测目标 → 复现步骤/关键代码 → 失败点与修复 → 验证结果 → 可复用的检查项",
        "opinion": "明确判断 → 真实项目背景或反例 → 原因拆解 → 可执行建议与边界 → 留一个具体未解决问题",
        "story": "第一人称技术现场 → 时间线与动作 → 关键日志/diff/代码片段 → 结果与代价 → 3 条可复用检查项；不要鸡汤和强行升华",
    }
    if platform == "cnblogs":
        platform_rules = (
            "博客园：标题具体、窄，不做夸张标题党；正文首行不要重复标题；正文至少 2 个二级标题层级丰富，写足够的细节而不是提纲；"
            "摘要 60–120 字，直接写清场景、做法与限制，不要用「本文介绍/本文分享/本文将/带领读者/帮助读者」开头；给出 7 个左右标签建议。"
        )
    elif platform == "csdn":
        platform_rules = (
            "CSDN：标题不超过 60 字，前 15 字尽量出现核心关键词；文章按教程/拆解写，至少 1 段可复制代码、1 组验证信息、3 个 FAQ；"
            "摘要 80–160 字，直接写清场景、做法与限制，不要用「本文介绍/本文分享/本文将/带领读者/帮助读者」开头；给出 6–8 个技术标签。"
        )
    else:
        platform_rules = (
            "掘金：标题 20–32 字，用「具体对象 + 冲突/结果」写法；开头 3 行内给结果或可拿走的东西；"
            "摘要 50–80 字，写清读者能拿到什么，不要用「本文介绍/本文分享/本文将/带领读者/帮助读者」开头；给 2–5 个标签（一个宽标签 + 一个精准标签）。"
        )
    return f"""写作任务：为{platform_name}写一篇{kind_label}，主题方向：{topic['title_hint']}。
核心关键词：{', '.join(topic.get('keywords') or [])}。

真实素材与边界（必须以此为基础；只能引用素材里出现的具体数字/测试数/耗时/tokens，禁止编造素材之外的具体数量、公司、人物、薪资、面试或未给出的运行环境；不写无法核实的当日热点新闻；代码示例要贴近素材真实字段，不编造不存在的配置结构）：
{topic.get('brief') or ''}

篇幅：正文 {target_min}–{target_max} 个中文字符（不能少于 {hard_min} 字，也不要只写提纲）。
建议结构：{structures.get(kind, structures['tutorial'])}。
{platform_rules}

去 AI 腔硬要求：
1. 开头 100 字内出现具体场景、故障、动作或结果，不要用「在当今」「随着……的发展」「本文将」「看完这篇」开头。
2. 禁止机械使用「首先/其次/最后」「其一/其二」「综上所述/总而言之/由此可见/值得注意的是」，禁止连续使用「不是……而是……」句式。
3. 段落长短交错，每段尽量不超过 4 行；不要每段都用「观点 + 三个并列要点 + 总结」；少用加粗和口号。
4. 不要编造亲测经历；没有实测的地方要写明「示例/按环境核对」，但要把已知的真实工程细节写具体：输入、动作、输出、失败信息、限制和验证方法。
5. 结尾留一个具体的选择或未解决问题，不要问「你怎么看」，不要写「希望对你有帮助」。
6. 正文不要以一级标题开头；代码块要完整可复制，不把伪代码冒充真实运行结果。
日期参考：{date}。只写这一篇，不要输出解释或写作计划。"""


def _pick_platform_meta(platform: str, kind: str, topic: dict[str, Any], date: str) -> dict[str, Any]:
    if platform == "cnblogs":
        return {
            "collection": "Agent 上线实战" if kind == "tutorial" else "AI行业观察",
            "post_category": "AI Agent" if kind == "tutorial" else "AI行业观察",
            "site_category": "AI综合" if kind == "tutorial" else "Agentic",
            "slug": re.sub(r"[^a-z0-9-]", "-", f"harbor-{topic['id']}-{date}")[:150],
        }
    if platform == "csdn":
        column = {
            "tutorial": "AI Agent 工程化",
            "practice": "AI行业观察",
            "story": "牛马程序员小故事",
        }[kind]
        return {"categories": [column], "collections": []}
    # juejin
    return {
        "categories": ["AI 编程" if kind == "tutorial" else "人工智能"],
        "collections": ["Agent 落地实录"],
    }


def _insert_cnblogs_images(
    content: str,
    title: str,
    date: str,
    user_id: str,
    platform: str,
    kind: str,
) -> tuple[str, list[Path]]:
    headings = [re.sub(r"^##\s+", "", line).strip() for line in content.splitlines() if line.startswith("## ")]
    headings = [re.sub(r"[`*_#]", "", item).strip() for item in headings if item.strip()]
    first_items = (headings[:3] + ["复现问题", "验证边界", "记录限制"])[:3]
    second_items = (headings[2:5] + ["最小可复现步骤", "失败时的降级路径", "回读确认结果"])[:3]
    asset_dir = _asset_dir(user_id, date)
    image_one = asset_dir / f"{platform}-{kind}-steps.png"
    image_two = asset_dir / f"{platform}-{kind}-checklist.png"
    automation_images.generate_explainer_image(
        "文章路线 / 关键步骤", first_items, image_one, theme="cnblogs", footer=f"badhope · {_truncate_text(title, 26)}"
    )
    automation_images.generate_explainer_image(
        "实践检查项", second_items, image_two, theme="cnblogs", footer="badhope · Harbor 发布工作台"
    )
    lines = content.splitlines()
    h2_indices = [index for index, line in enumerate(lines) if line.startswith("## ")]
    if len(h2_indices) >= 2:
        positions = [h2_indices[1], h2_indices[2] if len(h2_indices) >= 3 else len(lines)]
    elif len(h2_indices) == 1:
        positions = [h2_indices[0] + 1, len(lines)]
    else:
        positions = [max(1, len(lines) // 2), len(lines)]
    inserts = [
        (f"![{title} 核心步骤图]({image_one})", positions[0]),
        (f"![{title} 实践检查项]({image_two})", positions[1]),
    ]
    for markdown, position in sorted(inserts, key=lambda item: item[1], reverse=True):
        lines.insert(min(position, len(lines)), "")
        lines.insert(min(position + 1, len(lines)), markdown)
        lines.insert(min(position + 2, len(lines)), "")
    return "\n".join(lines), [image_one, image_two]


def _generate_cover(
    title: str,
    summary: str,
    user_id: str,
    date: str,
    platform: str,
    kind: str,
) -> Path:
    asset_dir = _asset_dir(user_id, date)
    out = asset_dir / f"{platform}-{kind}-cover.png"
    theme = {"cnblogs": "cnblogs", "csdn": "csdn", "juejin": "juejin"}.get(platform, "cnblogs")
    width, height = (1200, 800) if platform == "csdn" else (1200, 675)
    badge = {
        "cnblogs": "Agent 上线实战",
        "csdn": "AI Agent 工程化" if kind == "tutorial" else "AI 技术实战",
        "juejin": "AGENT 落地实录",
    }[platform]
    automation_images.generate_cover(
        title,
        _truncate_text(summary, 54),
        out,
        width=width,
        height=height,
        theme=theme,
        badge=badge,
        brand={
            "cnblogs": "badhope · 博客园",
            "csdn": "badhope · CSDN",
            "juejin": "badhope · 掘金技术社区",
        }[platform],
    )
    return out


async def _polish_once(
    user_id: str,
    platform: str,
    title: str,
    summary: str,
    content: str,
    tags: list[str],
    brief: str = "",
) -> tuple[str, list[str]]:
    hits = automation_style.find_ai_style_hits(content)
    numeric_claims = automation_style.unsupported_numeric_claims(content, brief)
    if not hits and not numeric_claims:
        return content, []
    reasons: list[str] = []
    if hits:
        reasons.append("模板化表达：" + "、".join(hits[:6]))
    if numeric_claims:
        reasons.append("素材未支持的具体数量：" + "、".join(numeric_claims[:6]))
    instructions = (
        "这篇技术文章草稿需要一次事实与去 AI 腔修订，原因："
        + "；".join(reasons)
        + "。只返回完整 Markdown 正文：保留所有代码块、链接、标题层级、图片语法和整体结构；"
        "把素材未支持的具体数量改成定性描述或素材中真实数字，禁止引入新数字；删除套话和机械分点，"
        "开头改成具体场景或故障，段落长短交错，句子直接一些；字数与原文接近。"
    )
    try:
        polished_result = await assist.generate_assist(
            user_id,
            {
                "action": "polish",
                "platform": platform,
                "instructions": instructions,
                "title": title,
                "summary": summary,
                "content_md": content,
                "tags": tags,
            },
        )
    except Exception as exc:  # noqa: BLE001 - keep the draft if polish fails
        logger.warning("Daily polishing pass failed for %s: %s", platform, str(exc)[:160])
        return content, [f"去 AI 腔润色失败，保留初稿：{str(exc)[:80]}"]
    candidate = _clean_content(str(polished_result.get("content_md") or ""), title)
    if not candidate:
        return content, ["去 AI 腔润色返回空正文，保留初稿"]
    if len(candidate) < int(len(content) * 0.6):
        return content, ["去 AI 腔润色后篇幅明显变短，保留初稿"]
    if content.count("```") > 0 and candidate.count("```") == 0:
        return content, ["去 AI 腔润色丢掉了代码块，保留初稿"]
    warnings = [f"已进行事实/去 AI 腔润色：{'；'.join(reasons)[:160]}"]
    return candidate, warnings


async def _generate_article(
    user_id: str,
    platform: str,
    kind: str,
    topic: dict[str, Any],
    date: str,
) -> tuple[dict[str, Any], list[str]]:
    hard_min, _target_min, _target_max = _LENGTH_RULES[(platform, kind)]
    base_instructions = _build_instructions(platform, kind, topic, date)
    warnings: list[str] = []
    draft_result: dict[str, Any] | None = None
    content = ""
    for attempt in range(2):
        instructions = base_instructions
        if attempt == 1:
            instructions += (
                f"\n注意：上一次输出正文只有约 {_visible_chars(content)} 字，未达到最低篇幅要求。"
                "请从头重写完整文章，逐节展开细节、代码和验证步骤，不要只写大纲或摘要。"
            )
        draft_result = await assist.generate_assist(
            user_id,
            {
                "action": "draft",
                "platform": platform,
                "instructions": instructions,
                "title": "",
                "summary": "",
                "content_md": "",
                "tags": [],
            },
        )
        title = _normalize_title(str(draft_result.get("title") or ""), platform, topic)
        content = _clean_content(str(draft_result.get("content_md") or ""), title)
        visible = _visible_chars(content)
        if visible >= hard_min:
            break
        if attempt == 0:
            warnings.append(f"初稿篇幅不足（{visible} 字），已自动重试一次")
    assert draft_result is not None
    title = _normalize_title(str(draft_result.get("title") or ""), platform, topic)
    content = _clean_content(str(draft_result.get("content_md") or ""), title)
    visible = _visible_chars(content)
    if visible < int(hard_min * 0.8):
        raise DailyPublishError(f"生成正文篇幅不足（{visible} 字，要求至少 {hard_min} 字），未发布")
    if visible < hard_min:
        warnings.append(f"正文略短（{visible} 字），已保留并记录")

    summary = _normalize_summary(str(draft_result.get("summary") or ""), platform, topic, title)
    tags = _normalize_tags(draft_result.get("tags"), platform, topic)
    content, polish_warnings = await _polish_once(
        user_id, platform, title, summary, content, tags, str(topic.get("brief") or "")
    )
    warnings.extend(polish_warnings)
    content = _clean_content(content, title)
    # Final safety check after polish.
    profile = await asyncio.to_thread(publishing_profile.get_profile, user_id)
    profile_errors, profile_warnings = publishing_profile.check_content_against_profile(
        {"title": title, "summary": summary, "content_md": content, "tags": tags}, profile
    )
    warnings.extend(profile_errors)
    warnings.extend(profile_warnings)
    if profile_errors:
        raise DailyPublishError("内容画像检查未通过：" + "；".join(profile_errors))
    return {
        "title": title,
        "summary": summary,
        "content_md": content,
        "tags": tags,
        "warnings": list(dict.fromkeys(warnings)),
    }, warnings


def _build_draft_fields(
    user_id: str,
    platform: str,
    kind: str,
    topic: dict[str, Any],
    date: str,
    article: dict[str, Any],
) -> dict[str, Any]:
    title = article["title"]
    summary = article["summary"]
    content = article["content_md"]
    tags = article["tags"]
    cover = _generate_cover(title, summary, user_id, date, platform, kind)
    meta = _pick_platform_meta(platform, kind, topic, date)
    fields: dict[str, Any] = {
        "platform": platform,
        "title": title,
        "content_md": content,
        "summary": summary,
        "slug": meta.get("slug", ""),
        "tags": tags,
        "collections": meta.get("collections", []),
        "categories": meta.get("categories", []),
        "site_category": meta.get("site_category", ""),
        "featured_image": str(cover),
        "type": "post" if platform == "cnblogs" else "article",
        "article_type": "original",
        "source_url": "",
        "password": "",
        "is_aigc": True,
        "access": "public",
        "display_on_home": True,
        "allow_comments": True,
        "rss": True,
        "pinned": False,
        "in_site_candidate": platform == "cnblogs",
        "in_site_home": False,
        "publish_at": None,
        "platform_settings": {},
    }
    if platform == "cnblogs":
        fields["collections"] = [meta["collection"]]
        fields["categories"] = [meta["post_category"]]
        content_with_images, _ = _insert_cnblogs_images(
            content, title, date, user_id, platform, kind
        )
        fields["content_md"] = content_with_images
    elif platform == "csdn":
        fields["platform_settings"] = {
            "csdn_publish_mode": "publish",
            "csdn_declaration": "ai_assisted",
            "csdn_template": "simple",
            "csdn_source_authorized": False,
            "csdn_multi_platform": False,
            "csdn_gitcode_backup": False,
            "csdn_activity": "",
            "csdn_topic": "",
        }
    elif platform == "juejin":
        fields["platform_settings"] = {"juejin_topic": ""}
    return fields


def _publication_record(adapter: Any, draft: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    now = _now()
    return {
        "draft_id": draft["id"],
        "draft_title": str(draft.get("title") or ""),
        "platform": adapter.id,
        "platform_name": adapter.name,
        "title": str(draft.get("title") or ""),
        "post_id": result.get("post_id"),
        "post_type": result.get("post_type") or draft.get("type") or "article",
        "url": result.get("url") or "",
        "edit_url": result.get("edit_url") or "",
        "status": result.get("status") or "failed",
        "draft": bool(result.get("draft", False)),
        "published": bool(result.get("published", False)),
        "fields": result.get("fields") or {},
        "uploaded_images": result.get("uploaded_images") or [],
        "warnings": result.get("warnings") or [],
        "verification": result.get("verification"),
        "error": result.get("error"),
        "strict": True,
        "draft_revision": int(draft.get("revision") or 1),
        "published_at": now if result.get("post_id") else None,
        "verified_at": now if result.get("status") == "verified" else None,
    }


async def _run_slot(
    user_id: str,
    platform: str,
    kind: str,
    *,
    date: str,
    dry_run: bool,
    force: bool,
) -> dict[str, Any]:
    existing = _state_read(user_id, date, platform, kind)
    if not dry_run and not force and existing and existing.get("status") in {"verified", "published", "published_unverified"}:
        return {
            "platform": platform,
            "kind": kind,
            "status": "skipped",
            "reason": "今日该时段已完成",
            "title": existing.get("title", ""),
            "url": existing.get("url", ""),
            "draft_id": existing.get("draft_id"),
            "publication_id": existing.get("publication_id"),
        }
    topic = select_topic(platform, kind, date)
    topic_id = str(topic["id"])
    state: dict[str, Any] = {
        "date": date,
        "platform": platform,
        "kind": kind,
        "topic_id": topic_id,
        "status": "running",
        "draft_id": None,
        "publication_id": None,
        "title": "",
        "url": "",
        "warnings": [],
        "error": "",
        "updated_at": _now(),
    }
    if not dry_run:
        _state_write(user_id, date, platform, kind, state)
    try:
        article, warnings = await _generate_article(user_id, platform, kind, topic, date)
    except Exception as exc:  # noqa: BLE001
        message = str(exc)[:240] or "文章生成失败"
        if not dry_run:
            state.update({"status": "failed", "error": message, "updated_at": _now()})
            _state_write(user_id, date, platform, kind, state)
        logger.warning("Daily article generation failed for %s/%s: %s", platform, kind, message)
        return {"platform": platform, "kind": kind, "status": "failed", "error": message, "topic_id": topic_id}

    fields = await asyncio.to_thread(_build_draft_fields, user_id, platform, kind, topic, date, article)
    draft = await asyncio.to_thread(create_draft, user_id, fields)
    state.update({"status": "draft_ready", "draft_id": draft["id"], "title": fields["title"], "warnings": warnings})
    adapter = get_adapter(platform)
    preflight: dict[str, Any] = {"ok": False, "errors": [], "warnings": []}
    try:
        raw_preflight = await asyncio.to_thread(adapter.preflight, draft, user_id, strict=True)
        preflight = {
            "ok": bool(raw_preflight.get("ok")),
            "errors": [str(item) for item in (raw_preflight.get("errors") or [])],
            "warnings": [str(item) for item in (raw_preflight.get("warnings") or [])],
            "error": raw_preflight.get("error"),
        }
        profile = await asyncio.to_thread(publishing_profile.get_profile, user_id)
        profile_errors, profile_warnings = publishing_profile.check_content_against_profile(draft, profile)
        for item in profile_errors:
            if item not in preflight["errors"]:
                preflight["errors"].append(item)
        for item in profile_warnings:
            if item not in preflight["warnings"]:
                preflight["warnings"].append(item)
        preflight["ok"] = bool(preflight["ok"]) and not preflight["errors"]
    except Exception as exc:  # noqa: BLE001
        preflight = {"ok": False, "errors": [str(exc)[:240]], "warnings": [], "error": str(exc)[:240]}

    warnings.extend(preflight.get("warnings") or [])
    state["warnings"] = list(dict.fromkeys(warnings))
    if not preflight["ok"]:
        message = "；".join(preflight["errors"]) or "发布前检查未通过"
        if not dry_run:
            state.update({"status": "failed", "error": message, "preflight": preflight, "updated_at": _now()})
            _state_write(user_id, date, platform, kind, state)
        return {
            "platform": platform,
            "kind": kind,
            "status": "failed",
            "stage": "preflight",
            "draft_id": draft["id"],
            "title": fields["title"],
            "error": message,
            "preflight": preflight,
            "warnings": state["warnings"],
        }
    if dry_run:
        return {
            "platform": platform,
            "kind": kind,
            "status": "draft_ready",
            "dry_run": True,
            "draft_id": draft["id"],
            "title": fields["title"],
            "summary": fields["summary"],
            "tags": fields["tags"],
            "collection": fields.get("collections"),
            "category": fields.get("categories"),
            "site_category": fields.get("site_category"),
            "content_chars": _visible_chars(fields["content_md"]),
            "cover": fields["featured_image"],
            "preflight": preflight,
            "warnings": state["warnings"],
        }

    try:
        result = await asyncio.to_thread(adapter.publish, draft, user_id, strict=True)
    except PlatformError as exc:
        result = {
            "ok": False,
            "status": "failed",
            "post_id": None,
            "post_type": draft.get("type") or "article",
            "url": "",
            "edit_url": "",
            "draft": False,
            "published": False,
            "fields": {},
            "uploaded_images": [],
            "warnings": [],
            "verification": None,
            "error": str(exc),
        }
    except Exception as exc:  # noqa: BLE001
        result = {
            "ok": False,
            "status": "failed",
            "post_id": None,
            "post_type": draft.get("type") or "article",
            "url": "",
            "edit_url": "",
            "draft": False,
            "published": False,
            "fields": {},
            "uploaded_images": [],
            "warnings": [],
            "verification": None,
            "error": f"发布异常：{str(exc)[:200]}",
        }
    record = _publication_record(adapter, draft, result)
    saved = await asyncio.to_thread(create_publication, user_id, record)
    status = str(result.get("status") or "failed")
    success = status in {"verified", "published"} or bool(result.get("post_id") and status == "verification_failed")
    if status == "verified":
        state_status = "verified"
    elif status == "published":
        state_status = "published"
    elif result.get("post_id"):
        state_status = "published_unverified"
    else:
        state_status = "failed"
    state.update(
        {
            "status": state_status,
            "publication_id": saved["id"],
            "url": record["url"],
            "post_id": record["post_id"],
            "preflight": preflight,
            "error": "" if success else str(result.get("error") or "发布失败")[:240],
            "updated_at": _now(),
        }
    )
    _state_write(user_id, date, platform, kind, state)
    return {
        "platform": platform,
        "kind": kind,
        "status": state_status,
        "draft_id": draft["id"],
        "publication_id": saved["id"],
        "title": fields["title"],
        "url": record["url"],
        "post_id": record["post_id"],
        "error": state["error"],
        "warnings": state["warnings"],
    }


async def run_daily_publishing(
    user_id: str,
    platform: str,
    *,
    kind: str | None = None,
    date: str | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Run one or all scheduled article slots for a platform and date."""
    platform = (platform or "").strip().lower()
    if platform not in PLATFORM_KINDS:
        raise ValueError(f"不支持的平台：{platform}")
    kinds = [kind] if kind else list(PLATFORM_KINDS[platform])
    for item in kinds:
        if item not in PLATFORM_KINDS[platform]:
            raise ValueError(f"{platform} 不支持写作类型：{item}")
    day = _local_date(date)
    results = []
    for item in kinds:
        try:
            results.append(
                await _run_slot(user_id, platform, item, date=day, dry_run=dry_run, force=force)
            )
        except Exception as exc:  # noqa: BLE001 - keep later slots running
            logger.exception("Daily publishing slot crashed for %s/%s", platform, item)
            results.append(
                {
                    "platform": platform,
                    "kind": item,
                    "status": "failed",
                    "error": str(exc)[:240] or "未知错误",
                }
            )
    success_statuses = {"verified", "published", "published_unverified", "skipped", "draft_ready"}
    return {
        "ok": all(item.get("status") in success_statuses for item in results),
        "platform": platform,
        "date": day,
        "dry_run": bool(dry_run),
        "results": results,
    }
