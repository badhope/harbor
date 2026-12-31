"""Curated topics, length rules and tag targets for daily publishing."""

from __future__ import annotations

from typing import Any

from .registry import PLATFORM_LABELS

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
