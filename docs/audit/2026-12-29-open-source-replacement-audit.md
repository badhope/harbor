# Harbor 全模块手写实现与开源生态替代审计（2026-12-29）

审计范围：`backend/app`（gateway、channels、publishing、scheduler、mcp_tasks、subagent_batches）、`backend/packages/harness/harbor`（agents、community、config、extensions、mcp、persistence、runtime、sandbox、skills、subagents、tools、uploads、utils 等）以及 `frontend/src/core`、`frontend/src/components/workspace`。按「是否重复造轮子 / 开源库能否等价替换 / 风险与收益」逐模块核对，不按行数为了换而换。

## 一、已经直接换成成熟生态的

| 位置 | 原手写逻辑 | 替换为 | 结果 |
| --- | --- | --- | --- |
| `packages/harness/harbor/utils/file_outline.py` | 自己扫描代码围栏、HTML 注释、ATX 标题、缩进代码块、物理行号（236 行） | `markdown-it-py`（harness 已有依赖）token 流 + `.map` 行号；保留 pymupdf 特化的粗体标题识别 | 192 行；`tests/test_file_outline.py` **177 passed**，BOM/围栏/注释/长标题边界全通过 |
| `app/publishing/assist.py` | `_extract_partial_json_string` / `_extract_json_string_array` / `_salvage_action_fields` 手写逐字符转义解析 | `langchain_core.utils.json.parse_partial_json`（LangChain 已有依赖） | 711→686 行；流式增量、未转义换行、截断 JSON 测试全通过 |

之前已经替换并保留的：`assist._parse_json_object` 用 `json.JSONDecoder.raw_decode`；发布媒体校验用 Pillow `Image.verify()`；Webhook 后台发送用 FastAPI `BackgroundTasks`；URL 外发安全校验收敛到 `net_guard.py`。

## 二、深入检查后明确「不直接替换」的模块

| 模块 | 候选开源库 | 结论与原因 |
| --- | --- | --- |
| `frontend/src/core/scheduled-tasks/cron.ts` 的时区换算 | `date-fns-tz` | **实测不兼容，已撤销安装**：服务端按 Python `ZoneInfo(fold=0)` 语义处理 DST；`date-fns-tz 3.2.0` 对 Santiago 2026-09-06、New York 2026-03-08 春跳、Berlin 3/29 与 10/25、Lord Howe 两次跳变、Apia 2011-12-30 全部与现有预期不一致（7 组边界全部偏差 1 小时或 1 天）。当前 8 组 DST 测试与后端对齐，保留零依赖实现更安全。 |
| `frontend/src/core/scheduled-tasks/cron.ts` 的预设/描述 | `cronstrue`、`cron-parser` | 该文件负责 5 个 UI 预设的往返、精确中英文文案和「非规范表达式回退 custom」；`cronstrue` 文案与现有 i18n 测试不一致，`cron-parser` 也不能替代预设分类。服务端调度已经用 `croniter`，无需在前端再引入第二套 cron 解析器。 |
| `frontend/src/core/scheduled-tasks/format.ts` | `date-fns`/`Intl` | 已使用标准 `Intl.DateTimeFormat` 处理 IANA 时区、相对日标签和跨时区展示，不是手写时区库；加 `date-fns-tz` 反而引入 DST 差异。 |
| `packages/harness/harbor/utils/file_lock.py` | `filelock` | 自定义实现带 `O_NOFOLLOW`、普通文件校验、Windows/POSIX 分支；`filelock` 不保证这些安全语义，替换收益小于安全回归风险。 |
| `packages/harness/harbor/uploads/manager.py`、`app/gateway/artifact_archive.py` | `pathvalidate`、`filelock`、zip 库 | 全是针对符号链接、硬链接、NTFS ADS、ZIP 逃逸、TOCTOU 的对抗性逻辑；标准库 `zipfile` 已用于打包，替换会丢失这些边界保护，保留。 |
| `packages/harness/harbor/skills/frontmatter.py` | `python-frontmatter`、`ruamel.yaml` | 当前 `_UniqueKeySafeLoader` 明确拒绝重复键并保留合并键语义，配合前端分隔符正则；`ruamel.yaml` 是 YAML 1.2 语义且会改变空值/布尔解析，属于需要逐测试迁移的方案，列 P2。 |
| `packages/harness/harbor/mcp/cache.py`、`session_pool.py` | `langchain-mcp-adapters`、`mcp` SDK | 已经使用 `MultiServerMCPClient`、`create_session`、`load_mcp_tools`；额外 2.5k 行是配置热更新、选择性会话淘汰和跨进程 reset marker，是产品需求不是重复 SDK。 |
| `packages/harness/harbor/sandbox/`、`community/` | 官方云沙箱 SDK | `e2b-code-interpreter`、`agent-sandbox`、`opensandbox`、`boxd`、`tenki`、Playwright、`readabilipy`、`markitdown` 已在用；其余是各家 HTTP-only API 的薄适配和策略层。 |
| `app/channels/` | 各家 SDK | 飞书 `lark-oapi`、钉钉 `dingtalk-stream`、企业微信 `wecom-aibot-python-sdk` 已接入；微信/QQ 部分是协议适配和 Harbor 消息总线 glue，没有等价官方库可替换全部。 |
| `packages/harness/harbor/agents/memory/backends/harbormem/` | 向量库/检索框架 | 已用 SQLite FTS5 + BM25 + jieba（可选）；自定义 relevance/eviction/scope 是产品语义，不是手写搜索算法。 |
| `app/scheduler/`、`packages/harness/harbor/scheduler/` | `APScheduler` | 调度触发计算已经用 `croniter`；自研部分是持久化任务状态、租约/去重和权限模型，APScheduler 不能直接替代数据库与 run 生命周期。 |
| `app/gateway/`、`persistence/` | FastAPI CRUD / SQLAlchemy ORM 生成器 | 路由与仓储围绕多租户、审批、运行租约、LangGraph checkpoint 定制；`SQLAlchemy` + `Alembic` 已在用，再上通用 CRUD 框架只会增加适配层。 |

## 三、值得后续单独做的 P2 替换（收益大，但需专门一轮回归）

1. **`skills/skillscan/orchestrator.py`（2238 行）**：Python AST/secret/shell 规则可拆给 `bandit`（Python 安全规则）与 `detect-secrets`（密钥），保留包路径、符号链接、ZIP 炸弹、策略分级外壳。预计可删 500–800 行，但安全扫描有大量对抗性测试，需要做规则映射和双跑对比。
2. **`app/gateway/auth/oidc.py`（488 行）**：发现、JWKS、token 交换与 ID Token 校验可用 `authlib`；当前自定义 async JWKS 缓存和错误分类有完整测试，迁移前要保留 `OIDCError`/`OIDCUserInfoMismatch` 契约与 `sso_failed` 行为。
3. **`subagents/acceptance_checks.py` 的 `_shell_parse*`**：可用 `bashlex` 解析 shell AST，保留 Harbor 自己的「可证明执行」证据规则；只替换词法/语法层，不动验收标准语言。
4. **社区搜索/抓取客户端的重试循环**：`serper`、`jina` 等可评估 `tenacity`，但当前循环带 Retry-After 下限、总时间预算和测试注入时钟，必须逐个复刻预算语义后再换。
5. **前端 `scheduled-tasks/cron.ts`**：若未来要支持任意自定义 cron 的前端校验，再引入 `cron-parser` 或统一走后端 `/preview-cron`；当前不引入第二套 cron 实现。

## 四、结论

- 真正属于「重复造轮子」且低风险的部分已经替换：**Markdown 大纲解析 → markdown-it-py**、**流式/截断 JSON 容错 → LangChain parse_partial_json**。
- 剩下的大量代码是 Harbor 产品语义、跨平台文件安全或已经通过官方 SDK/标准库完成适配，不应为了减少手写行数强行换成不匹配的库（`date-fns-tz` 的 DST 实测就是反例）。
- 建议下一步按 P2 顺序单独评估 `skillscan` 与 OIDC 两块；本轮不碰安全边界。
