"""Scheduled daily article generation and publishing for Harbor.

This module is the deterministic backend behind the Harbor daily publishing
scheduled tasks. It rotates curated, concrete AI/Agent topics, generates
articles through the writing assistant's model fallback chain, applies a
de-AI-tone quality gate, creates covers/diagrams locally, validates through
the platform adapter preflight, publishes once and records the result.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import analytics, assist, automation_images, automation_style, collab, identity, revisit
from . import profile as publishing_profile
from . import results as publish_results
from .adapters.base import PlatformError
from .error_kinds import classify_publish_error
from .jsonio import now_iso, read_json, write_json
from .registry import PLATFORM_LABELS, get_adapter
from .status_machine import append_error_history
from .store import create_draft, create_publication, list_publications, publishing_user_root, update_publication

logger = logging.getLogger(__name__)

_CST = ZoneInfo("Asia/Shanghai")
_STATE_LOCK = threading.RLock()

PLATFORM_KINDS: dict[str, list[str]] = {
    "cnblogs": ["tutorial", "practice"],
    "csdn": ["tutorial", "practice", "story"],
    "juejin": ["tutorial", "opinion"],
}

PLATFORM_NAMES = PLATFORM_LABELS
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
            "id": "mcp-python-tool",
            "title_hint": "MCP 教程：用 Python 写一个带错误处理的 MCP Server",
            "keywords": ["MCP", "Python", "AI Agent"],
            "brief": (
                "写一篇可复现的 MCP 工具开发教程：从工具描述、参数校验（JSON Schema/类型注解）、错误返回结构、超时与重试边界讲起，"
                "给出一个可复制的最小 Python 示例（只读 SQLite 查询或文本统计），展示如何把工具暴露给支持 MCP/工具调用的客户端。"
                "真实 SDK 参考（截至 2026-12，以官方 README 为准）：本文只使用官方 Python SDK，PyPI 包名是 mcp，当前 2.4.x，要求 Python 3.11+，安装命令是 pip install \"mcp[cli]\"；"
                "2.x 最小服务端写法：from mcp.server import MCPServer; mcp = MCPServer(\"Demo\"); @mcp.tool(); def add(a: int, b: int) -> int: return a + b；"
                "用 uv run mcp dev server.py 或 mcp run server.py 启动/调试。旧版 1.x 才使用 from mcp.server.fastmcp import FastMCP，本文统一使用 2.x 的 MCPServer 写法，不混用旧版 API。"
                "全文只依赖官方 mcp 包，代码里的每个 import 都从官方 SDK 的 mcp、mcp.server 或标准库来，示例围绕 query_db 只读 SQLite 工具展开。"
                "代码示例必须给出完整可复制的依赖、import、服务端代码和至少一个调用/验证命令；不编造版本号、性能数字、包名或公司新闻，提醒读者按自己使用的 SDK 版本核对接口名和传输方式（stdio/HTTP）。"
            ),
            "forbidden_patterns": [
                "from mcp_server import",
                "@tool(name=",
                "register_tool",
                "mcp-sqlite",
                "mcp-stdio",
                "from mcp_sqlite",
                "from mcp_stdio",
            ],
        },
        {
            "id": "ollama-local-qwen",
            "title_hint": "Ollama 本地部署 Qwen 教程：显存、量化与吞吐怎么测",
            "keywords": ["Ollama", "Qwen", "本地部署"],
            "brief": (
                "写一篇本地部署 Qwen 系列模型的 Ollama 实操教程：安装、拉取模型、用 API/命令行调用、查看模型量化标签；"
                "重点讲清如何实测显存与吞吐：观察 ollama ps 的常驻内存、用 /api/generate 记录首字延迟与 tokens/s、对比不同量化版本的差异。"
                "不要编造固定跑分或显存数字，用“示例输出/按你的机器实测”标注占位结果，并把测量命令和记录方法写完整。"
            ),
        },
        {
            "id": "deepseek-stream-tools",
            "title_hint": "DeepSeek API 接入教程：流式输出与 Function Calling",
            "keywords": ["DeepSeek API", "流式输出", "Function Calling"],
            "brief": (
                "写一篇 OpenAI 兼容接口的 DeepSeek API 接入教程：用环境变量保存密钥、请求 chat/completions、解析 SSE 的 data: 行与 [DONE]、"
                "处理流式 tool_calls 按 index 拼接参数；再给一个真实的工具调用例子（如查天气/查 SQLite）和常见错误排查（401、429、超时、空 delta）。"
                "不要编造价格或具体基准数字；提醒以 DeepSeek 官方文档当前模型名为准。"
            ),
        },
        {
            "id": "dify-rag-tutorial",
            "title_hint": "Dify 搭建 RAG 知识库教程：切分、召回与 Top-k 怎么调",
            "keywords": ["Dify", "RAG", "知识库"],
            "brief": (
                "写一篇用 Dify 搭 RAG 知识库的实操教程：准备文档、选择分段方式与 chunk 大小、配置检索（向量/全文/混合）与 Top-k、"
                "在测试问题里观察召回片段并迭代；给出 5 条构建评测问题集与记录命中率的方法，说明什么时候该改切分、什么时候该改提示词。"
                "不要编造产品界面路径或效果数字；涉及菜单名称时提示以当前版本为准，重点给出可复现步骤和排障判断。"
            ),
        },
        {
            "id": "sse-reconnect-ring",
            "title_hint": "SSE 断线重连丢事件：Python 256 条环形缓冲实现",
            "keywords": ["SSE", "断线重连", "Python"],
            "brief": (
                "真实项目记录（Harbor）：流式任务用 SSE 推送事件，断线重连后用 Last-Event-ID 续传；"
                "服务端保留每个任务最近 256 条事件的有界环形缓冲，重连时先补发缺失事件再继续推实时流；"
                "要点：事件 id 单调递增、超界明确告知客户端重新拉全量、连接断开后及时释放生成器、用 256 条缓冲回放验证补齐逻辑；"
                "给出 Python 标准库/异步框架可复制的环形缓冲与重连处理示例。"
            ),
        },
        {
            "id": "vllm-glm-deploy",
            "title_hint": "vLLM 部署 GLM-5.3 教程：显存估算与并发压测",
            "keywords": ["vLLM", "GLM", "显存"],
            "brief": (
                "写一篇用 vLLM 部署 GLM 系列模型的教程：环境准备、vllm serve 关键参数（max-model-len、tensor-parallel-size、gpu-memory-utilization）、"
                "并发请求下如何看日志和监控，并用 vllm bench serve 或压测脚本记录吞吐/延迟。"
                "不要编造模型权重大小或固定吞吐；给出显存估算公式和需要按实际模型/精度/上下文核对的占位表，写清 OOM 时的排查顺序。"
            ),
        },
    ],
    "practice": [
        {
            "id": "sqlite-wal-busy",
            "title_hint": "SQLite WAL 下 busy_timeout 失效：一次写锁排查",
            "keywords": ["SQLite", "WAL", "busy_timeout"],
            "brief": (
                "真实项目排查记录（Harbor）：SQLite 开启 WAL 且 busy_timeout=5000ms 后，某个写事务仍然 0 毫秒失败并报 SQLITE_BUSY。"
                "原因是读事务开始后尝试升级为写事务（DEFERRED 事务升级）遇到另一写者，SQLite 不等 busy_timeout；"
                "用两个连接/两个进程复现，改成 BEGIN IMMEDIATE 提前拿写锁、控制事务范围、捕获 SQLITE_BUSY 做有限重试；"
                "给出 Python sqlite3 可复现代码和验证步骤，不编造测试数量。"
            ),
        },
        {
            "id": "agent-publish-404",
            "title_hint": "Agent 说发布成功文章却 404：回读四态与对账",
            "keywords": ["Agent", "发布系统", "回读校验"],
            "brief": (
                "真实项目记录（Harbor）：Agent 调用发布工具返回成功，但文章公开页可能因 CDN/平台审核短暂 404；"
                "把发布结果拆成 verified / published / published_unverified / verification_failed 四态，保存 post_id、url、回读时间与失败原因；"
                "发布动作只提交一次，失败或待审核不回滚重试，由对账任务重新打开公开页核对标题、正文片段、状态与标签；"
                "给出一个简化的状态机和 Python 对账实现，说明为什么要区分“提交成功”和“公开可读”。"
            ),
        },
        {
            "id": "ssrf-image-proxy",
            "title_hint": "外链图片搬回自家服务器：SSRF 防护、IP 钉扎与总截止时间",
            "keywords": ["SSRF", "图片代理", "Python"],
            "brief": (
                "真实项目记录（Harbor）：把文章里的外链图片下载到自家服务器前，逐跳校验 URL（仅 http/https、限制端口）、"
                "DNS 解析后拒绝私网/回环/链路本地/保留地址，连接时钉扎已解析 IP 并保留 Host 头，跳转每跳重新校验；"
                "限制图片大小 10MB、总超时、禁止 file/data 协议；写清如何用测试覆盖重定向到 127.0.0.1、IPv6 私网和超限响应。"
            ),
        },
        {
            "id": "tool-guard-python",
            "title_hint": "Agent 工具调用拦截：Python 标准库写 10 条执行前规则",
            "keywords": ["Agent", "工具调用", "Python"],
            "brief": (
                "真实项目记录（Harbor）：给 Agent 工具调用加执行前拦截，用 Python 标准库写规则：危险命令（rm -rf、curl | bash）、"
                "路径穿越、命令分隔符、参数类型/长度、白名单工具与只读约束、超时和审批要求；"
                "每条规则先匹配再记录命中原因，拒绝时返回明确结构化错误而不是静默失败；用正反例测试确认合法命令不误伤。"
                "数字按实际规则数量写（10 条规则），不要编造大量样本统计。"
            ),
        },
        {
            "id": "ollama-permission-modes",
            "title_hint": "Ollama 权限模式实测：Ask、Auto、Full 三档怎么选",
            "keywords": ["Ollama", "权限", "Agent"],
            "brief": (
                "真实项目记录（Harbor）：测试本地 Agent 工具执行权限的三档模式（Ask 每次询问、Auto 按规则放行、Full 全部放行），"
                "用一组代表性命令（读文件、改文件、安装依赖、删除目录、网络请求）做模拟并记录每档会拦截哪些动作；"
                "结论落在默认选哪档、哪些命令必须人确认、如何把审批结果记日志；不要编造具体版本功能号或固定通过率，按实际安装版本核对。"
            ),
        },
        {
            "id": "mcp-oauth-pkce",
            "title_hint": "MCP OAuth 实测：PKCE、audience 与 15 个攻击用例",
            "keywords": ["MCP OAuth", "PKCE", "安全"],
            "brief": (
                "真实项目记录（Harbor）：用 Python 标准库实现 MCP OAuth 2.1 客户端关键校验：CIMD 注册、PKCE、state 一次性校验与 audience 绑定；"
                "构造 15 个攻击用例（错误 audience、缺 PKCE、重放 code、篡改 state、开放重定向等），记录“只验签漏放 9 个、完整校验漏放 0 个”的验证结果；"
                "写清实现要点、攻击用例表和如何复测，不编造额外数据。"
            ),
        },
    ],
    "opinion": [
        {
            "id": "agent-verification",
            "title_hint": "发布成功不等于完成：Agent 为什么必须回读验收",
            "keywords": ["Agent", "回读验收", "自动化发布"],
            "brief": (
                "观点+真实项目：内容自动化最危险的错误不是报错，而是接口返回 200 但平台文章 404/审核中/标签没挂上。"
                "结合 Harbor 把结果拆成 verified/published/published_unverified/verification_failed 四态、记录 post_id 与 url、"
                "失败不自动重试以免重复发文、由对账任务重新回读公开页。给出读者能照搬的验收清单；不写成空泛宣言，不编造统计。"
            ),
        },
        {
            "id": "free-model-routing",
            "title_hint": "免费模型池不是多配 Key：超时、格式错误和用量才是坑",
            "keywords": ["免费模型", "模型降级", "AI 应用"],
            "brief": (
                "观点+项目记录：免费模型池看起来只要加备用 key，真实跑起来要处理 503/429、单次超时、流式中断、空 content、JSON 解析失败、"
                "回退时累计 token 以及全部失败后的明确错误；Harbor 给每次尝试设超时并按 fallbacks 切换，格式不合格算失败并尝试下一个模型，"
                "用量记录同时保存失败模型。重点给读者可复用的模型候选排序与健康检查思路。"
            ),
        },
        {
            "id": "ai-writing-tone",
            "title_hint": "AI 技术文章一眼假：缺的不是提示词，是现场与验证",
            "keywords": ["AI 写作", "内容质量", "技术写作"],
            "brief": (
                "观点：AI 腔通常来自开头宏大、段落长度整齐、只有结论没有过程。"
                "给出可以直接照做的改稿清单：先写清一次真实问题、输入与输出、失败/限制与验证方式；"
                "禁用“首先/其次/最后”“综上所述”“不是…而是…”等模板句；不编造公司新闻和精确数据；"
                "结合 Harbor 的一道去 AI 腔润色门与粉丝画像检查说明为什么规则要落在流程里。"
            ),
        },
        {
            "id": "token-cost-ledger",
            "title_hint": "Agent 成本账：一次任务到底烧了多少 Token 和时间",
            "keywords": ["Token 成本", "Agent", "用量统计"],
            "brief": (
                "观点+项目记录：只记调用次数看不出成本，按用户记录输入/输出/total tokens、成功失败、模型来源、回退次数与耗时，"
                "模型响应通过 LangChain usage_metadata 读取 token，缺失时回退 token_usage；失败调用也把失败模型与消耗记下；"
                "日序列保留 30 天、最近记录 20 条、不存提示词和正文。讨论小团队如何用最小账本判断该优先换模型还是改提示词。"
            ),
        },
        {
            "id": "mcp-tool-design",
            "title_hint": "MCP 工具设计：别把 REST 接口原样塞给模型",
            "keywords": ["MCP", "工具设计", "AI Agent"],
            "brief": (
                "观点：把后端接口原样包成 MCP 工具通常会让模型选错参数或一次做太多。"
                "给出设计原则：一个工具只做一件事、参数少且命名明确、错误返回带 code 和可操作信息、读操作与写操作分开、危险动作要确认、列表要分页与限流；"
                "用 Python 工具示例对比“原样包接口”和“任务级工具”的差异；不编造平台数据。"
            ),
        },
    ],
    "story": [
        {
            "id": "story-agent-404",
            "title_hint": "Agent 说文章发了，公开页却 404：一次回读验收事故",
            "keywords": ["Agent", "发布事故", "回读验收"],
            "brief": (
                "以 Harbor 真实发布事故为背景的第一人称技术故事：Agent 调发布工具返回成功，但打开公开链接是 404/审核中；"
                "排查发现平台回写有延迟，旧逻辑只看提交结果。于是补了四态回读、post_id 对账、失败不重试和公开页核对；"
                "写清时间线、日志与修复后的验证（HTTP 200），不编造人物和对话，不写鸡汤升华。"
            ),
        },
        {
            "id": "story-approval-4s",
            "title_hint": "一条 curl | bash 被拦在真正执行前：Agent 审批弹窗那 4 秒",
            "keywords": ["Agent", "审批弹窗", "安全"],
            "brief": (
                "以 Harbor 工具审批为背景的第一人称故事：一条 curl | bash 触发执行前审批，弹窗停留 4 秒，用户拒绝后命令没有执行；"
                "写清规则如何匹配管道与下载执行、审批记录保存什么、为什么默认要人确认；最后落到 3 条可复用检查项。"
                "第一人称、具体动作与日志，不编造真实用户或公司。"
            ),
        },
        {
            "id": "story-503-night",
            "title_hint": "凌晨排查模型 503：一次写作任务留下的三条记录",
            "keywords": ["模型 503", "故障排查", "AI 写作"],
            "brief": (
                "以 Harbor 项目真实故障为背景的第一人称技术故事：备用模型名过期返回 404 model_not_found，换模型后遇到 503；"
                "随后本地实测备用网关，把 OrcaRouter、Z.ai、Astra 排成降级链，并补上用量账本，记录成功、失败、失败模型列表和 token。"
                "写清时间线、命令输出和 766 tokens 的验证结果，不编造人物与对话。"
            ),
        },
        {
            "id": "story-skill-browser-quit",
            "title_hint": "凌晨 3:10，一个高赞 Skill 让浏览器全退出",
            "keywords": ["Skill", "安全", "事故复盘"],
            "brief": (
                "以 Harbor 安全复盘为背景的第一人称技术故事：从一篇“高赞”Skill 的安装说明复现权限问题，浏览器进程被异常关闭；"
                "排查 Skill 的脚本入口、浏览器权限与后台进程，补上安装前静态扫描与人工确认；写清时间线、日志和 3 条检查项。"
                "不编造具体平台处罚或人物，不写夸张惊悚句。"
            ),
        },
    ],
}

_PLATFORM_TAGS: dict[str, list[str]] = {
    "cnblogs": ["AI Agent", "大模型", "AI 编程", "Python", "工程实践", "Harbor", "发布工作台", "自动化"],
    "csdn": ["AI Agent", "大模型", "人工智能", "AI 编程", "Python", "Harbor", "自动化"],
    "juejin": ["人工智能", "AI编程", "Agent", "后端", "MCP", "LLM", "Python", "AIGC"],
}
_TAG_TARGETS = {"cnblogs": 8, "csdn": 7, "juejin": 3}


class DailyPublishError(RuntimeError):
    """Raised when a daily slot cannot produce or publish a qualifying article."""


def _now() -> str:
    return now_iso()


def _local_date(date: str | None = None) -> str:
    if date:
        return date
    return datetime.now(_CST).strftime("%Y-%m-%d")


def _read_json(path: Path) -> dict[str, Any] | None:
    data = read_json(path)
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    write_json(path, data)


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


def list_topics() -> dict[str, Any]:
    """Return the curated daily publishing topic library for the workbench."""
    kinds: dict[str, list[dict[str, Any]]] = {}
    for kind, items in _TOPICS.items():
        kinds[kind] = [
            {
                "id": str(item.get("id") or ""),
                "title_hint": str(item.get("title_hint") or item.get("title") or ""),
                "keywords": [str(keyword) for keyword in (item.get("keywords") or [])],
                "brief": str(item.get("brief") or ""),
            }
            for item in items
            if isinstance(item, dict)
        ]
    return {"kinds": kinds, "kind_labels": {kind: KIND_LABELS.get(kind, kind) for kind in _TOPICS}, "platform_kinds": PLATFORM_KINDS}


def select_topic(
    platform: str,
    kind: str,
    date: str | None = None,
    recent_topic_ids: set[str] | None = None,
) -> dict[str, Any]:
    entries = _TOPICS.get(kind) or _TOPICS["tutorial"]
    day = datetime.strptime(_local_date(date), "%Y-%m-%d").toordinal()
    offset = {"cnblogs": 0, "csdn": 2, "juejin": 1}.get(platform, 0)
    kind_offset = {"tutorial": 0, "practice": 2, "opinion": 1, "story": 3}.get(kind, 0)
    index = (day + offset + kind_offset) % len(entries)
    if platform == "csdn" and kind == "practice":
        index = (index + 1) % len(entries)
    if recent_topic_ids:
        for step in range(len(entries)):
            candidate = entries[(index + step) % len(entries)]
            if str(candidate.get("id") or "") not in recent_topic_ids:
                return dict(candidate)
    return dict(entries[index])


def _recent_topic_ids(
    user_id: str, platform: str, kind: str, date: str, *, days: int = 14
) -> set[str]:
    """Collect topic ids already used by this platform/kind recently.

    Keeps the rotation from repeating MCP-style topics on consecutive runs
    when another unused topic exists in the same category.
    """
    try:
        current = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        return set()
    runs_dir = publishing_user_root(user_id) / "automation" / "runs"
    used: set[str] = set()
    if not runs_dir.is_dir():
        return used
    for day_dir in runs_dir.iterdir():
        if not day_dir.is_dir():
            continue
        try:
            run_day = datetime.strptime(day_dir.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        age = (current - run_day).days
        if age <= 0 or age > days:
            continue
        data = _read_json(day_dir / f"{platform}-{kind}.json")
        if data and data.get("topic_id"):
            used.add(str(data["topic_id"]))
    return used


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
    cleaned = " ".join(str(title or "").split()).strip().strip("#*").strip('"“”「」')
    cleaned = re.sub(r"^(?:System\s*\d+|Harbor\s*内容工作室|内容工作室|Harbor)\s*[:：]\s*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^(?:标题|Title)\s*[:：]\s*", "", cleaned, flags=re.IGNORECASE).strip()
    keyword = str((topic.get("keywords") or [""])[0] or "").strip()
    if not cleaned:
        cleaned = str(topic.get("title_hint") or "AI 工程实践")
    if keyword and keyword.casefold() not in cleaned.casefold() and len(cleaned) <= 26:
        cleaned = f"{keyword}｜{cleaned}"
    limits = {"cnblogs": 80, "csdn": 90, "juejin": 38}
    limit = limits.get(platform, 80)
    if len(cleaned) > limit:
        cut = cleaned[:limit]
        index = max(cut.rfind(sep) for sep in ("，", ",", "；", ";", "。", "！", "？", " ", "：", ":"))
        if index >= limit // 2:
            cut = cut[:index]
        cleaned = cut.rstrip("，,；;、：:+-—|｜ ")
    return cleaned


def _normalize_summary(summary: str, platform: str, topic: dict[str, Any], title: str) -> str:
    limits = {"cnblogs": 160, "csdn": 220, "juejin": 96}
    cleaned = " ".join(str(summary or "").split()).strip()
    cleaned = re.sub(
        r"^(?:本文|这篇文章)(?:主要)?(?:将)?(?:介绍|分享|聚焦|围绕|梳理)?[：:，,、\s]*",
        "",
        cleaned,
    ).strip()
    cleaned = re.sub(r"^(?:带领|帮助|引导)读者|^带你", "", cleaned).strip()
    cleaned = re.sub(r"^以.{1,28}为例[，,、\s]*(?:介绍|讲解|分享|展示|说明)?(?:如何|怎么)?[：:，,、\s]*", "", cleaned).strip()
    cleaned = re.sub(r"^(?:介绍|讲解|分享|展示|说明)?(?:如何|怎么)[：:，,、\s]*", "", cleaned).strip()
    cleaned = re.sub(r"^(?:功能|内容)[：:，,、\s]*", "", cleaned).strip()
    if len(cleaned) < 20:
        cleaned = title
    cleaned = _truncate_text(cleaned, limits.get(platform, 160))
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
    allowed_juejin = {re.sub(r"\s+", "", item).casefold() for item in _PLATFORM_TAGS["juejin"]}
    for item in candidates:
        cleaned = item[:40]
        key = re.sub(r"\s+", "", cleaned).casefold()
        if not cleaned or key in seen:
            continue
        if platform == "juejin" and key not in allowed_juejin:
            continue
        seen.add(key)
        tags.append(cleaned)
        if len(tags) >= target:
            break
    return tags


def _topic_quality_issues(content: str, topic: dict[str, Any]) -> list[str]:
    """Reject known API/package mistakes that topic briefs explicitly warn about."""
    lowered = str(content or "").lower()
    hits = [str(pattern) for pattern in topic.get("forbidden_patterns") or [] if str(pattern) and str(pattern).lower() in lowered]
    if hits:
        return ["命中该选题禁用写法：" + "、".join(hits[:4])]
    return []


def _build_instructions(platform: str, kind: str, topic: dict[str, Any], date: str, guidance: str = "") -> str:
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
            "博客园：标题 18–32 字，前 15 字包含具体模型/工具/搜索词，给出对象+结果或数字，不做夸张标题党；不要写成 Harbor 内部开发日志；正文首行不要重复标题；正文至少 2 个二级标题层级丰富，写足够的细节而不是提纲；"
            "摘要 60–120 字，直接写清场景、做法与限制，不要用「本文介绍/本文分享/本文将/带领读者/帮助读者」开头；给出 7 个左右标签建议。"
        )
    elif platform == "csdn":
        platform_rules = (
            "CSDN：标题 20–36 字，前 15 字必须出现读者会搜索的核心对象/工具/报错词（如 MCP、Ollama、RAG、SQLite、DeepSeek API），不要只写自指式开发日志；文章按教程/拆解写，至少 1 段可复制代码、1 组验证信息、3 个 FAQ；"
            "摘要 80–160 字，直接写清场景、做法与限制，不要用「本文介绍/本文分享/本文将/带领读者/帮助读者」开头；给出 6–8 个技术标签。"
        )
    else:
        platform_rules = (
            "掘金：标题 20–32 字，用「具体对象/工具/模型名 + 冲突或可验证结果」写法，前 15 字不要铺背景；不要写“我补了 N 条测试/我写了 N 行”内部流水账；开头 3 行内给结果或可拿走的东西；"
            "摘要 50–80 字，写清读者能拿到什么，不要用「本文介绍/本文分享/本文将/带领读者/帮助读者」开头；给 2–3 个标签（一个宽标签 + 一个精准标签）。"
        )
    return f"""写作任务：为{platform_name}写一篇{kind_label}，主题方向：{topic['title_hint']}。
核心关键词：{', '.join(topic.get('keywords') or [])}。

真实素材与边界（必须以此为基础；只能引用素材里出现的具体数字/测试数/耗时/tokens，禁止编造素材之外的具体数量、公司、人物、薪资、面试或未给出的运行环境；不写无法核实的当日热点新闻；代码示例要贴近素材真实字段，不编造不存在的配置结构）：
{topic.get('brief') or ''}

篇幅：正文 {target_min}–{target_max} 个中文字符（不能少于 {hard_min} 字，也不要只写提纲）。
建议结构：{structures.get(kind, structures['tutorial'])}。
{platform_rules}

去 AI 腔与人味硬要求：
1. 开头 100 字内出现具体场景、故障、动作或结果，不要用「在当今」「随着……的发展」「本文将」「看完这篇」开头。
2. 禁止机械使用「首先/其次/最后」「其一/其二」「一方面/另一方面」「综上所述/总而言之/由此可见/值得注意的是/不难发现」，禁止连续使用「不是……而是……」「不仅……而且……」「既……又……」句式。
3. 段落像真人：每段 1–3 句，平均句长 20 字左右；长段和单句成段交错，不要每段都三句、连续三段等长；**哪有人说话一段一大段？禁止五句以上的大段和连续 bullet 清单**，一段只推进一个点。
4. 禁止空泛词：赋能、抓手、闭环、护城河、极大提升、显著优化、未来可期、一文讲透、深度解析、多维度、全方位；少用加粗、排比、对偶和感叹号。
5. 不要编造亲测经历；没有实测的地方写明「示例/按环境核对」，但把已知的真实工程细节写具体：输入、动作、输出、失败信息、限制和验证方法。
6. 结尾留一个具体的选择或未解决问题，不要问「你怎么看」，不要写「希望对你有帮助」或强行升华。
7. 正文不要以一级标题开头；代码块要完整可复制，不把伪代码冒充真实运行结果；标题只写一个窄题，不要带「System 404」「Harbor 内容工作室」之类前缀。禁止在正文插入任何外链图片、截图 URL 或伪造的配图，配图由发布流程统一生成。
7.1 第三方库只允许使用上面“真实素材与边界”明确给出的包名、import 路径和 API；不确定的接口直接引用素材里的写法并注明按官方文档核对，不自行发明模块名、装饰器或参数。
8. 摘要两句话以内，只陈述素材确认过的事实，不要把推测写成已证实结论；不要用「本文介绍/本文分享/本文将」。
9. 必须写完整结尾：每个代码块用 ``` 闭合，最后一段落到具体限制或下一步，不能在中途停笔；不要编造素材没有提到的界面、按钮、账号密码或审批流程。
{f"流量复盘约束（来自最近三平台真实数据，只用于决定选题角度和标题，不要照抄进正文）：{guidance}" if guidance else ""}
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
        "文章路线 / 关键步骤", first_items, image_one, theme="cnblogs", footer=f"{identity.author()} · {_truncate_text(title, 26)}"
    )
    automation_images.generate_explainer_image(
        "实践检查项", second_items, image_two, theme="cnblogs", footer=f"{identity.author()} · Harbor 发布工作台"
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
            "cnblogs": f"{identity.author()} · 博客园",
            "csdn": f"{identity.author()} · CSDN",
            "juejin": f"{identity.author()} · 掘金技术社区",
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
        "开头改成具体场景或故障，段落长短交错，句子直接一些；保持代码块闭合和结尾完整，字数与原文接近。"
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
    candidate_issues = automation_style.content_completeness_issues(candidate)
    if candidate_issues:
        return content, [f"去 AI 腔润色后正文不完整（{'；'.join(candidate_issues)}），保留初稿"]
    warnings = [f"已进行事实/去 AI 腔润色：{'；'.join(reasons)[:160]}"]
    return candidate, warnings


async def _revise_numeric_claims(
    user_id: str,
    platform: str,
    title: str,
    summary: str,
    content: str,
    tags: list[str],
    claims: list[str],
    brief: str,
) -> tuple[str, list[str]]:
    """One targeted polish pass to replace unsupported numeric claims."""
    instructions = (
        "这篇技术文章草稿里有素材未支持的具体数量："
        + "、".join(claims[:10])
        + "。只做数字清理：把这些数字删掉、改成定性描述，或写明『按实际配置/示例占位』；"
        "不要改动代码块、链接、标题和整体结构，不要新增数字，保持段落自然、代码块闭合和结尾完整，字数与原文接近。"
    )
    try:
        revised = await assist.generate_assist(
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
    except Exception as exc:  # noqa: BLE001 - keep the polished draft when this pass fails
        return content, [f"数字清理润色失败：{str(exc)[:80]}"]
    candidate = _clean_content(str(revised.get("content_md") or ""), title)
    if not candidate or len(candidate) < int(len(content) * 0.65):
        return content, ["数字清理后篇幅明显变短，保留原稿"]
    if content.count("```") > 0 and candidate.count("```") == 0:
        return content, ["数字清理丢掉了代码块，保留原稿"]
    issues = automation_style.content_completeness_issues(candidate)
    if issues:
        return content, [f"数字清理后正文不完整（{'；'.join(issues)}），保留原稿"]
    before = len(automation_style.unsupported_numeric_claims(content, brief))
    after = automation_style.unsupported_numeric_claims(candidate, brief)
    if len(after) >= before:
        return content, ["数字清理未减少未支持数字，保留原稿"]
    return candidate, [f"已把素材未支持的数字改为定性描述/占位：{'、'.join(claims[:6])}"]


def _is_capacity_claim(claim: str) -> bool:
    """Capacity/model-size examples are non-blocking when the prompt marks them as examples."""
    return bool(re.search(r"\d+(?:\.\d+)?\s*(?:GB|GiB|MB|B)$", claim.strip()))


async def _generate_article(
    user_id: str,
    platform: str,
    kind: str,
    topic: dict[str, Any],
    date: str,
) -> tuple[dict[str, Any], list[str]]:
    hard_min, _target_min, _target_max = _LENGTH_RULES[(platform, kind)]
    guidance = await asyncio.to_thread(analytics.traffic_guidance, user_id)
    base_instructions = _build_instructions(platform, kind, topic, date, guidance)
    brief = str(topic.get("brief") or "")
    warnings: list[str] = []
    draft_result: dict[str, Any] | None = None
    content = ""
    for attempt in range(2):
        instructions = base_instructions
        if attempt == 1:
            prior_visible = _visible_chars(content)
            prior_issues = automation_style.content_completeness_issues(content) + _topic_quality_issues(content, topic)
            prior_problems: list[str] = []
            if prior_visible < hard_min:
                prior_problems.append(f"只有约 {prior_visible} 字，未达到最低篇幅要求")
            if prior_issues:
                prior_problems.append("不符合要求（" + "；".join(prior_issues) + "）")
            instructions += (
                "\n注意：上一次输出" + "，且".join(prior_problems or ["不符合发布要求"]) + "。"
                "请从头重写完整文章，逐节展开细节、代码和验证步骤，闭合所有代码块并写出完整结尾，不要只写大纲或中途停笔。"
            )
        try:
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
        except Exception as exc:  # noqa: BLE001 - retry once when every free model is busy
            if attempt == 0:
                warnings.append(f"初稿生成模型暂时不可用（{str(exc)[:80]}），已重试一次")
                await asyncio.sleep(3)
                continue
            raise
        title = _normalize_title(str(draft_result.get("title") or ""), platform, topic)
        content = _clean_content(str(draft_result.get("content_md") or ""), title)
        visible = _visible_chars(content)
        issues = automation_style.content_completeness_issues(content) + _topic_quality_issues(content, topic)
        if visible >= hard_min and not issues:
            break
        if attempt == 0:
            if visible < hard_min:
                warnings.append(f"初稿篇幅不足（{visible} 字），已自动重试一次")
            if issues:
                warnings.append(f"初稿不符合要求（{'；'.join(issues)}），已自动重试一次")
    assert draft_result is not None
    title = _normalize_title(str(draft_result.get("title") or ""), platform, topic)
    content = _clean_content(str(draft_result.get("content_md") or ""), title)
    visible = _visible_chars(content)
    issues = automation_style.content_completeness_issues(content)
    if issues:
        raise DailyPublishError("生成正文不完整（" + "；".join(issues) + "），未发布")
    topic_issues = _topic_quality_issues(content, topic)
    if topic_issues:
        raise DailyPublishError("生成正文不符合选题要求（" + "；".join(topic_issues) + "），未发布")
    if visible < int(hard_min * 0.8):
        raise DailyPublishError(f"生成正文篇幅不足（{visible} 字，要求至少 {hard_min} 字），未发布")
    if visible < hard_min:
        warnings.append(f"正文略短（{visible} 字），已保留并记录")

    summary = _normalize_summary(str(draft_result.get("summary") or ""), platform, topic, title)
    tags = _normalize_tags(draft_result.get("tags"), platform, topic)
    content, polish_warnings = await _polish_once(
        user_id, platform, title, summary, content, tags, brief
    )
    warnings.extend(polish_warnings)
    content = _clean_content(content, title)
    final_issues = automation_style.content_completeness_issues(content)
    if final_issues:
        raise DailyPublishError("润色后正文不完整（" + "；".join(final_issues) + "），未发布")
    topic_issues = _topic_quality_issues(content, topic)
    if topic_issues:
        raise DailyPublishError("润色后正文不符合选题要求（" + "；".join(topic_issues) + "），未发布")
    remaining_claims = automation_style.unsupported_numeric_claims(content, brief)
    if remaining_claims:
        content, numeric_warnings = await _revise_numeric_claims(
            user_id, platform, title, summary, content, tags, remaining_claims, brief
        )
        warnings.extend(numeric_warnings)
        remaining_claims = automation_style.unsupported_numeric_claims(content, brief)
    hard_claims = [claim for claim in remaining_claims if not _is_capacity_claim(claim)]
    if hard_claims:
        raise DailyPublishError(
            "正文仍包含素材未支持的具体数量：" + "、".join(hard_claims[:6]) + "，未发布"
        )
    if remaining_claims:
        warnings.append("保留容量/模型规格示例数字（未在素材中给出，发布前请按实际环境核对）：" + "、".join(remaining_claims[:6]))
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
    from .adapters.content_policy import preprocess_markdown

    content = preprocess_markdown(platform, article["content_md"])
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
        "error_kind": (classify_publish_error(result.get("error"), status=result.get("status")) or {}).get("code"),
        "error_history": append_error_history(
            [], error=result.get("error"), status=str(result.get("status") or "failed"), at=now
        ),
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
    if not dry_run and not force:
        recent_publications = await asyncio.to_thread(list_publications, user_id, limit=40)
        uncertain = next(
            (
                item
                for item in recent_publications
                if item.get("platform") == platform
                and (
                    item.get("status") == "verification_failed"
                    or (item.get("status") == "failed" and item.get("post_id"))
                )
                and str(item.get("created_at") or item.get("published_at") or "")[:10] == date
            ),
            None,
        )
        if uncertain is not None:
            return {
                "platform": platform,
                "kind": kind,
                "status": "skipped",
                "reason": "今日存在待复检的发布结果，已跳过自动重发，请先复检",
                "title": str(uncertain.get("title") or ""),
                "url": str(uncertain.get("url") or ""),
                "draft_id": uncertain.get("draft_id"),
                "publication_id": uncertain.get("id"),
            }
        skip_reason = await asyncio.to_thread(analytics.should_skip_slot, user_id, platform, kind)
        if skip_reason:
            return {
                "platform": platform,
                "kind": kind,
                "status": "skipped",
                "reason": skip_reason,
                "title": "",
                "url": "",
                "draft_id": None,
                "publication_id": None,
            }
    recent_topics = await asyncio.to_thread(_recent_topic_ids, user_id, platform, kind, date)
    topic = select_topic(platform, kind, date, recent_topic_ids=recent_topics)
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
        review_status = str((await asyncio.to_thread(collab.get_review, user_id, draft["id"])).get("status") or "none")
    except Exception:  # noqa: BLE001
        review_status = "none"
    if review_status in {"submitted", "changes_requested"}:
        message = "审核中，待通过后再发布" if review_status == "submitted" else "审核要求修改，未发布"
        state.update({"status": "blocked", "review_status": review_status, "error": message, "updated_at": _now()})
        _state_write(user_id, date, platform, kind, state)
        return {
            "platform": platform,
            "kind": kind,
            "status": "blocked",
            "stage": "review",
            "draft_id": draft["id"],
            "title": fields["title"],
            "review_status": review_status,
            "error": message,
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
    try:
        await asyncio.to_thread(publish_results.write_result_snapshot, user_id, saved)
    except Exception:  # noqa: BLE001 - snapshot is an auxiliary audit artifact
        logger.warning("Could not write daily publication result snapshot", exc_info=True)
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




async def recheck_recent_publications(
    user_id: str, platform: str, *, days: int = 14, limit: int = 5
) -> list[dict[str, Any]]:
    """Re-read recent unverified publications and promote them once public.

    Platform review/CDN propagation can lag behind a successful publish call.
    Runs at most once per platform per day, before the daily slots, so stale
    ``verification_failed`` records do not pile up for days.
    """
    today = _local_date()
    stamp = publishing_user_root(user_id) / "automation" / "recheck" / f"{today}-{platform}.json"
    if stamp.exists():
        return []
    candidates: list[dict[str, Any]] = []
    now = datetime.now(_CST)
    for item in list_publications(user_id, limit=80):
        if item.get("platform") != platform or item.get("status") not in {"verification_failed", "published_unverified"}:
            continue
        if not item.get("post_id"):
            continue
        raw_date = str(item.get("created_at") or item.get("published_at") or "")
        try:
            created = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        except ValueError:
            continue
        if (now - created).days <= days:
            candidates.append(item)
        if len(candidates) >= limit:
            break
    if not candidates:
        return []
    adapter = get_adapter(platform)
    updated: list[dict[str, Any]] = []
    for item in candidates:
        try:
            result = await asyncio.to_thread(adapter.verify, item, user_id)
        except Exception as exc:  # noqa: BLE001 - recheck must not block publishing
            logger.warning("Publication recheck failed for %s: %s", item.get("id"), str(exc)[:160])
            continue
        if not isinstance(result, dict):
            continue
        changes: dict[str, Any] = {"verification": result.get("verification")}
        if result.get("ok"):
            changes.update(
                {
                    "status": "verified",
                    "error": None,
                    "verified_at": result.get("verified_at") or _now(),
                }
            )
        else:
            changes["error"] = result.get("error") or item.get("error") or "回读校验未通过"
        saved = await asyncio.to_thread(update_publication, user_id, str(item["id"]), changes)
        if saved:
            updated.append({"id": item["id"], "status": saved.get("status"), "ok": bool(result.get("ok"))})
    await asyncio.to_thread(write_json, stamp, {"date": today, "platform": platform, "checked": updated, "updated_at": _now()})
    return updated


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
    if not dry_run and day == _local_date():
        try:
            await asyncio.to_thread(revisit.run_due_revisits, user_id, platform=platform)
        except Exception:  # noqa: BLE001 - revisit is best-effort
            logger.exception("Publication revisit crashed for %s", platform)
        try:
            await recheck_recent_publications(user_id, platform)
        except Exception:  # noqa: BLE001 - recheck is best-effort
            logger.exception("Publication recheck crashed for %s", platform)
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
