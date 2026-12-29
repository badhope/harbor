# Harbor 全模块手写实现与开源生态替代审计（2026-12-29）

审计范围：`backend/app`（gateway、channels、publishing、scheduler、mcp_tasks、subagent_batches）、`backend/packages/harness/harbor`（agents、community、config、extensions、mcp、persistence、runtime、sandbox、skills、subagents、tools、uploads、utils 等）以及 `frontend/src/core`、`frontend/src/components/workspace`。按「是否重复造轮子 / 开源库能否等价替换 / 风险与收益」逐模块核对，不按行数为了换而换。

## 一、已经直接换成成熟生态的

| 位置 | 原手写逻辑 | 替换为 | 结果 |
| --- | --- | --- | --- |
| `packages/harness/harbor/utils/file_outline.py` | 自己扫描代码围栏、HTML 注释、ATX 标题、缩进代码块、物理行号（236 行） | `markdown-it-py`（harness 已有依赖）token 流 + `.map` 行号；保留 pymupdf 特化的粗体标题识别 | 192 行；`tests/test_file_outline.py` **177 passed**，BOM/围栏/注释/长标题边界全通过 |
| `app/publishing/assist.py` | `_extract_partial_json_string` / `_extract_json_string_array` / `_salvage_action_fields` 手写逐字符转义解析 | `langchain_core.utils.json.parse_partial_json`（LangChain 已有依赖） | 711→686 行；流式增量、未转义换行、截断 JSON 测试全通过 |
| `packages/harness/harbor/skills/frontmatter.py` | 自己写 PyYAML SafeLoader 子类、重复键校验、merge key 递归检查（193 行） | `ruamel.yaml` safe loader（内置 `allow_duplicate_keys=False`、merge key 语义），仅保留循环 alias 预检与重复键文案归一 | 193→126 行；`test_skills_parser.py` / `test_skills_validation.py` / `test_skill_frontmatter_boundaries.py` / `test_skill_request_scoped_secrets.py` **241 passed**；BOM、重复顶层/嵌套键、双 `<<`、递归 merge、非字符串键、引号提示全通过 |
| `community/serper/tools.py`、`community/jina_ai/jina_client.py` | 两边逐字复制一份约 45 行 HTTP-date/秒数 Retry-After 解析（含 RFC 850 年份窗口与 infinity floor） | 合并到 `community/retry_after.py` 的 `retry_after_floor_seconds`，两处只保留薄包装并把调用方时钟显式传入 | 删除约 84 行重复实现；`test_serper_retries.py` + `test_jina_retry_after.py` **300 passed**（测试 monkeypatch 的时钟语义保持） |
| `app/publishing/adapters/metaweblog.py` | 标准库 XML-RPC `ExpatParser` 解析自建博客远程响应，没有拒绝实体/外部实体 | 引入 `defusedxml` 的 `DefusedExpatParser`，仅替换 MetaWeblog 传输层的 parser（不全局 monkey-patch） | 新增实体扩展防护测试；`test_publishing_platforms.py` **13 passed**；MetaWeblog 账号检查/发布/回读/路由全部通过 |
| `app/publishing/adapters/browser_support.py` | 发布域 `http_client` 无重试，平台 429/5xx/连接抖动直接失败 | `httpx-retries`：仅 GET/HEAD 重试 2 次，覆盖 429/502/503/504，尊重 Retry-After 并封顶 2s；POST 发布写操作不重试 | 新增 GET 重试 / POST 不重试测试；`test_publishing_platforms.py` **13 passed** |
| `packages/harness/harbor/tools/builtins/tool_search.py`、`skills/catalog.py` | 工具/技能关键词无精确命中时直接返回空，模型拼写偏差会找不到工具 | `rapidfuzz`：仅在精确/意图匹配全空时做有界模糊回退（阈值 70、最多 5 条、仍受原查询长度上限约束），不改变已有精确/正则排序 | 现有 102 项搜索测试通过，新增拼写容错/无关查询不误召回测试；目标测试合计 **227 passed** |
| `packages/harness/harbor/utils/readability.py` | Readability.js/readabilipy 抽取为空时直接返回“No content could be extracted”占位文案 | `trafilatura`：仅在前两者抽取为空时做第三层 fallback，保留链接/图片/表格并补标题元数据；返回的 `<body>` 片段解包后再进入现有 Markdown 转换 | 新增空内容 fallback 与无结果占位测试；`test_readability.py` **10 passed**；默认路径不变 |
| `frontend/src/core/messages/human-input.ts` | 手写多层 `if`/Set 校验 HITL 审批、human input request/response、options、fields 结构与重复键 | 已有依赖 `zod`：拆成 `humanInputOption/Field/Request/Response` 与 `hitlApprovalRequest` schema，用 `superRefine` 表达唯一性、form/version 绑定、v2 args/args_schema 约束，再用 `safeParse` 保持原有“非法即 null/省略可选字段”语义 | `tsc --noEmit`、ESLint 通过；human-input / HITL / messages 相关 **261 passed** |
| `app/gateway/app.py` | Gateway 没有标准 HTTP 指标，无法监控请求量/延迟/错误率 | `prometheus-fastapi-instrumentator` + `prometheus-client`：采集 Gateway HTTP 指标，新增受保护的 `/metrics`（仅内网 Gateway 监听端口；支持 `HARBOR_METRICS_TOKEN` Bearer，本机 loopback 默认可用） | 新增 `/metrics` 文本输出与 Bearer 门禁测试 **2 passed**；Nginx 不代理 `/metrics` |

之前已经替换并保留的：`assist._parse_json_object` 用 `json.JSONDecoder.raw_decode`；发布媒体校验用 Pillow `Image.verify()`；Webhook 后台发送用 FastAPI `BackgroundTasks`；URL 外发安全校验收敛到 `net_guard.py`。

## 二、深入检查后明确「不直接替换」的模块

| 模块 | 候选开源库 | 结论与原因 |
| --- | --- | --- |
| `frontend/src/core/scheduled-tasks/cron.ts` 的时区换算 | `date-fns-tz` | **实测不兼容，已撤销安装**：服务端按 Python `ZoneInfo(fold=0)` 语义处理 DST；`date-fns-tz 3.2.0` 对 Santiago 2026-09-06、New York 2026-03-08 春跳、Berlin 3/29 与 10/25、Lord Howe 两次跳变、Apia 2011-12-30 全部与现有预期不一致（7 组边界全部偏差 1 小时或 1 天）。当前 8 组 DST 测试与后端对齐，保留零依赖实现更安全。 |
| `frontend/src/core/scheduled-tasks/cron.ts` 的预设/描述 | `cronstrue`、`cron-parser` | 该文件负责 5 个 UI 预设的往返、精确中英文文案和「非规范表达式回退 custom」；`cronstrue` 文案与现有 i18n 测试不一致，`cron-parser` 也不能替代预设分类。服务端调度已经用 `croniter`，无需在前端再引入第二套 cron 解析器。 |
| `frontend/src/core/scheduled-tasks/format.ts` | `date-fns`/`Intl` | 已使用标准 `Intl.DateTimeFormat` 处理 IANA 时区、相对日标签和跨时区展示，不是手写时区库；加 `date-fns-tz` 反而引入 DST 差异。 |
| `packages/harness/harbor/utils/file_lock.py` | `filelock` | 自定义实现带 `O_NOFOLLOW`、普通文件校验、Windows/POSIX 分支；`filelock` 不保证这些安全语义，替换收益小于安全回归风险。 |
| `packages/harness/harbor/uploads/manager.py`、`app/gateway/artifact_archive.py` | `pathvalidate`、`filelock`、zip 库 | 全是针对符号链接、硬链接、NTFS ADS、ZIP 逃逸、TOCTOU 的对抗性逻辑；标准库 `zipfile` 已用于打包，替换会丢失这些边界保护，保留。 |
| `packages/harness/harbor/skills/frontmatter.py` | `python-frontmatter`、`ruamel.yaml` | **已迁移到 `ruamel.yaml`**（见上表）；`ruamel.yaml` 的 `allow_duplicate_keys=False` 直接覆盖重复键，保留 `<<` merge 语义；Harbor 只补了循环 alias 预检与非严格文案归一，相关 241 个测试通过。 |
| `packages/harness/harbor/mcp/cache.py`、`session_pool.py` | `langchain-mcp-adapters`、`mcp` SDK | 已经使用 `MultiServerMCPClient`、`create_session`、`load_mcp_tools`；额外 2.5k 行是配置热更新、选择性会话淘汰和跨进程 reset marker，是产品需求不是重复 SDK。 |
| `packages/harness/harbor/sandbox/`、`community/` | 官方云沙箱 SDK | `e2b-code-interpreter`、`agent-sandbox`、`opensandbox`、`boxd`、`tenki`、Playwright、`readabilipy`、`markitdown` 已在用；其余是各家 HTTP-only API 的薄适配和策略层。 |
| `app/channels/` | 各家 SDK | 飞书 `lark-oapi`、钉钉 `dingtalk-stream`、企业微信 `wecom-aibot-python-sdk` 已接入；微信/QQ 部分是协议适配和 Harbor 消息总线 glue，没有等价官方库可替换全部。 |
| `packages/harness/harbor/agents/memory/backends/harbormem/` | 向量库/检索框架 | 已用 SQLite FTS5 + BM25 + jieba（可选）；自定义 relevance/eviction/scope 是产品语义，不是手写搜索算法。 |
| `app/scheduler/`、`packages/harness/harbor/scheduler/` | `APScheduler` | 调度触发计算已经用 `croniter`；自研部分是持久化任务状态、租约/去重和权限模型，APScheduler 不能直接替代数据库与 run 生命周期。 |
| `app/gateway/`、`persistence/` | FastAPI CRUD / SQLAlchemy ORM 生成器 | 路由与仓储围绕多租户、审批、运行租约、LangGraph checkpoint 定制；`SQLAlchemy` + `Alembic` 已在用，再上通用 CRUD 框架只会增加适配层。 |

## 三、P2 候选的进一步核对结果（2026-12-29 追加）

| 候选 | 进一步核对结论 | 本轮处理 |
| --- | --- | --- |
| `skills/skillscan/orchestrator.py` + `bandit` / `detect-secrets` | `bandit` 只能覆盖通用 Python 规则，无法等价替换 Harbor 的别名解析、环境变量实参推导、`shell=True`（含 `**kwargs`）、客户端句柄污点分析、curl pipe shell、env dump exfil；`detect-secrets` 也不能覆盖现有占位符与 token 计数策略。强行替换会丢失大量精确规则 ID/证据/对抗性边界，测试基线 3402 行。 | 不替换，保留现有安全分析器。 |
| `app/gateway/auth/oidc.py` + `authlib` | 已试验 `authlib 1.10.0`：`authlib.jose` 已标记弃用并建议迁移 `joserfc`；其 httpx 集成在 1.10 也处于 `httpx`→`httpx2` 的弃用迁移期。当前 OIDC 已用 `PyJWT` 做签名/声明校验，自研部分是 async JWKS 缓存、kid miss 刷新一次、错误分类、UserInfo `sub` 绑定等 Harbor 契约（1001 行测试）。整体换 Authlib 会引入弃用依赖并重写路由/错误契约，收益小于回归风险。 | 不替换，保留 PyJWT + 现有契约；后续等 Authlib/httpx2 稳定后再评估。 |
| `subagents/acceptance_checks.py` 的 `_shell_parse*` + `bashlex` | 现有实现基于标准库 `shlex`，同时支持 POSIX 与 `posix=False` 的 Windows/cmd 原始 token 证明；`bashlex` 只有 POSIX 语法，无法给出 Windows 路径/`%VAR%`/PowerShell 保守 token。替换会改变「可证明执行」的 fail-closed 语义。 | 不替换，保留现有词法层。 |
| `community/serper`、`community/jina_ai` 重试循环 + `tenacity` | 循环里的 Retry-After 无界下限（含 infinity）、共享 retry deadline、admission lease、取消传播和清理顺序不是 tenacity 默认语义；`serper` 与 `jina` 的 Retry-After 解析已合并到共享模块。 | 只合并重复解析；重试循环保留。 |
| 前端 `scheduled-tasks/cron.ts` | 之前已实测 `date-fns-tz` 7 组 DST 边界与后端 Python `ZoneInfo(fold=0)` 不一致；`cronstrue`/`cron-parser` 文案与预设分类也与 i18n 精确测试不一致。 | 保留零依赖实现，不再引入第二套 cron。 |

## 四、结论

- 真正属于「重复造轮子」且已验证可替换的部分已经落地：**Markdown 大纲解析 → markdown-it-py**、**流式/截断 JSON 容错 → LangChain parse_partial_json**、**SKILL.md frontmatter 安全 loader → ruamel.yaml**、**搜索/抓取客户端重复 Retry-After 解析 → 共享 `community/retry_after.py`**。
- 剩下的大量代码是 Harbor 产品语义、跨平台文件安全或已经通过官方 SDK/标准库完成适配，不应为了减少手写行数强行换成不匹配的库（`date-fns-tz` 的 DST 实测就是反例）。
- P2 残余候选（skillscan/OIDC/bashlex/tenacity/前端 cron）已逐项核对，当前替换均无法达到等价安全或行为契约，不为了减少行数硬换；等上游库稳定或产品允许改变契约时再单独评估。

## 五、下一批可积极引进的开源能力（按推荐顺序）

| 方向 | 候选库/能力 | 具体落点与收益 | 建议 |
| --- | --- | --- | --- |
| 认证增强 | `pyotp` | 若后续给管理员/发布工作台增加 TOTP 两步验证，可直接复用标准 TOTP 实现，不手写 HMAC/时间窗口 | 有 2FA 需求时引入 |
| 安全扫描（仅 CI） | `bandit` / `detect-secrets` | 作为本地/CI 补充扫描，与 Harbor 运行时 `skillscan` 并行，不替换现有安全证明与规则 ID | 不要放进运行时依赖 |

暂不推荐在本项目直接替换的仍是 `skillscan`（自定义对抗规则/污点分析）、`OIDC`（Authlib 1.10 弃用迁移期，现有 PyJWT 契约完整）、`acceptance_checks` shell 词法（Windows/PowerShell 边界）和前端 cron（DST 语义已实测不兼容）。


## 六、第八轮：认证增强（TOTP 两步验证）已落地

| 位置 | 手写/缺口 | 引入生态 | 结果 |
| --- | --- | --- | --- |
| `app/gateway/auth/totp.py`、`routers/auth.py`、`local_provider.py`、`repositories/sqlite.py`、`persistence/user/model.py`、迁移 `0069_user_totp.py`、登录页、账号设置页 | 原本只有密码和 OIDC，没有 2FA；TOTP 的 HMAC-SHA1/时间窗口/otpauth URI 若手写容易出错 | `pyotp 2.12.5`：负责 TOTP 生成、校验（±1 窗口）与 otpauth 配置 URI；Harbor 只补齐加密存储、登录 challenge、管理 API 与前端流程 | 新增加密 `totp_secret`/`totp_enabled` 字段（迁移 `0069_user_totp`），支持设置二维码、确认开启、密码验证关闭、登录时返回 `totp_required`/`invalid_totp` 错误码；secret 不回显、不落明文，沿用 `credentials_key` Fernet 加密 |

验证：`tests/test_totp_2fa.py` **3 passed**（加密往返、登录三态、设置/开启/关闭接口），`tests/test_auth.py` **122 passed**，迁移链/仓储测试 **57 passed**，`tsc --noEmit`、ESLint 与登录页单测 **21 passed**。剩余候选 `bandit`/`detect-secrets` 仅作为 CI 补充扫描，不进入运行时依赖。
