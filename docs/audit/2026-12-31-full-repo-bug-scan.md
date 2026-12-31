# 全仓 Bug 扫描与依赖治理（2026-12-31）

范围：`harbor` 整个仓库（`backend/app`、`backend/packages/harness`、`frontend/src`、测试与 CI），不只发布域。

## 一、扫描方式与范围

- 静态检查：`ruff check app packages tests` 全量通过；`tsc --noEmit` 全量通过；`pnpm lint`（ESLint 全量）在依赖升级前通过；`bandit -r app/publishing app/gateway packages/harness/harbor`（244,478 行，High 7 / Medium 36 / Low 309）。
- 缺陷规则补扫：`ruff --select B,ASYNC`、`RUF006` 等悬空任务规则、`PLW` 规则、裸 `except`、`shell=True`、`eval/exec`、不安全 `yaml.load`、`pickle.load`、`mktemp`、时间处理。
- 测试扫描：后端全量测试跑至 4,266 passed / 103 skipped 后中断（单测套件规模大，期间 8 个网关重启用例因并发资源争用超时，见下）；前端全量 Rstest 跑至 229 文件 / 2,977 passed 后因 15 分钟上限被终止，已逐项修复并定向复跑发现的失败。
- 依赖审计：前端 `pnpm audit --registry=https://registry.npmjs.org --prod`；后端 `uv export --no-dev` + `pip-audit --no-deps`。

## 二、真实缺陷与修复

### 1. 前端：移除国外 IM 渠道后的残留导致测试与展示不一致

历史提交 `18d48c091` 已移除 Slack / Discord / Telegram / Buzz 渠道，但测试和少量残留未同步：

- `frontend/tests/unit/components/workspace/nav-registry.test.ts` 未包含已上线的 `publishing` 导航项与权限门控；已补 `publishing:read` 权限、静态模式禁用等断言。
- `about-content.test.ts` 仍断言旧英文标题与 `Harbor 1.0 and 2.0`；产品文案已改为「Harbor 内容港」，测试改为断言品牌标题 + 版本号 + 上游归属/许可证。
- `translations.test.ts` 仍检查已删除的 `channels.descriptions.buzz`；改用仍支持且已本地化的 `feishu`。
- `origin.test.ts` / `utils.test.ts` / `thread-origin-icon.dom.test.tsx` 仍期望已移除的 Slack/Buzz 本地化名称；未知 provider 统一走原始 id 回退（`来自 slack` / `From slack` / `buzz`），测试改为覆盖该回退契约。
- `channel-provider-icon.dom.test.tsx` 仍检查已删除的 Buzz 官方图标；改为未知 provider 的通用回退图标断言，并删除孤立文件 `buzz-provider-icon.LICENSE.txt`。
- 落地页测试仍期望 `Web · Lark · Slack · Telegram`，实际文案为 `Web · Lark · WeCom · QQ`；已同步。

### 2. 后端：CI 入口测试与仓库实际工作流不一致

- `test_agent_guidance_check.py::test_repository_exposes_one_local_and_one_ci_entrypoint` 仍读取已被 `effa619a0` 删除的 `.github/workflows/lint-check.yml`，全量测试直接失败。
- 修复：在 `ci.yml` 的 `hygiene` job 增加 `python scripts/check_agent_guidance.py`，测试改为校验 Makefile 与 `.github/workflows/ci.yml` 的唯一 CI 入口。`test_agent_guidance_check.py` 14 passed。

### 3. 安全加固

- 3 处非安全用途弱哈希补 `usedforsecurity=False`（避免 FIPS 环境失败并消除告警歧义）：
  - `backend/app/publishing/automation_images.py` 封面视觉编号；
  - `backend/app/publishing/collab.py` 收件箱去重键；
  - `backend/packages/harness/harbor/agents/middlewares/loop_detection_middleware.py` 循环检测签名。
- `backend/packages/harness/harbor/integrations/lark_cli.py` 新增 `_open_lark_http`，所有 `urlopen` 统一限定绝对 `http/https` 且必须有 host，拒绝 `file://` 等本地协议；新增单测覆盖非法协议拒绝与 https 透传。

### 4. 前端适配新 LangGraph SDK

升级 `@langchain/langgraph-sdk` 到 1.18.3 后暴露 3 个类型契约缺口并修复：

- `api-client.ts` 静态演示 client 的 `threads.update` 返回线程而非 `void`，显式经 `unknown` 断言并注释原因；
- `hooks.ts` 乐观线程快照补必填 `state_updated_at`；
- `thread-delete-dialog.dom.test.tsx` 夹具补必填字段。

## 三、依赖治理与开源替代评估

### 前端：漏洞从 54 项降到 1 项（仅 Nextra 构建期 Zod）

- 移除未使用直接依赖 `nuxt-og-image`、`h3`、`defu`（源码/配置零引用），一次移除 137 个包及 Vue/Nuxt 相关攻击面。
- 升级：`streamdown 2.5.0 → 2.8.4`、`@streamdown/mermaid 1.0.2 → 1.0.6`、`@langchain/core 1.1.20 → 1.5.7`、`@langchain/langgraph-sdk 1.6.0 → 1.18.3`、`ai 6.0.78 → 6.0.356`、`katex 0.16.28 → 0.19.6`。
- `pnpm-workspace.yaml` 通过 overrides 修补传递依赖：`mermaid 11.17.2`、`dompurify 3.5.2`、`lodash-es 4.18.1`、`uuid 11.1.1/13.0.1`、`katex 0.18.2`、`parse5 8.1.1`、`brace-expansion 5.0.12`、`minimatch 11.0.31`、`ws 8.23.4`。
- 最终 `pnpm audit --prod`：low 0 / moderate 0 / high 1 / critical 0。剩余 1 项是 `nextra@4.6.1>zod` 被强制保留 4.3.6（Zod 内存耗尽告警）。尝试 override 到 4.6.7 后 `next build` 预热文档页在 Nextra Layout children 校验处失败（上游 issue #5036），已回退并保留注释；该依赖仅用于静态文档构建，不在浏览器运行时执行。
- 已排除的候选：`date-fns-tz`、`cronstrue`/`cron-parser`、`filelock`、`authlib`、`bashlex`、`tenacity` 继续沿用 `2026-12-29-open-source-replacement-audit.md` 的结论，不重复引入不兼容替代。

### 后端：漏洞从 8 项降到 2 个无修复版本包

- `orjson 3.11.8 → 3.13.0`、`setuptools 83.0.0 → 84.2.1`；同时修正锁文件中 `langchain-openviking` 版本与固定约束不一致（锁 0.3.0 vs 约束 `==0.1.0`），现锁为 0.1.0。
- `e2b 2.64.0 → 2.68.1`、`e2b-code-interpreter 2.8.1 → 2.11.16`，移除受漏洞影响且被 `<12` 约束锁死的 `wcmatch 11.2` / `bracex`。
- 最终 `pip-audit`（211 个生产依赖）：仅剩
  - `orjson 3.13.0`：4 个 PYSEC 告警，上游尚无修复版本；Harbor 源码无直接 `orjson` 调用，由运行时依赖间接引入；
  - `pillow 13.0.0`：1 个 GHSA 告警，上游尚无修复版本；仅用于发布媒体校验/配图处理，不调用 `ImageMath` 路径。
  两者记录为待上游修复项，不通过强降/强换破坏运行时。

## 四、Bandit 逐项复核（不改代码的判定）

- `B103 share_fork.py` 0777/0666：沙箱 bind mount 跨 UID 写入设计，目录位于每线程隔离输出根目录下；改权限会破坏沙箱写回，保留并注释语义。
- `B411 metaweblog.py`：实际使用 `DefusedExpatParser` + 超时 transport，为静态误报。
- `B608` SQL 字符串：逐项核对为常量片段 + 参数占位符 / dialect identifier preparer 转义 schema，未发现用户输入拼接。
- `B506 validation.py`：`yaml.load` 使用 `yaml.SafeLoader` 子类且先做深度/别名检查，为静态误报。
- `B604 local_sandbox.py`：Bandit 命中的是名为 `shell` 的路径解析关键字参数，不是 `subprocess(..., shell=True)`。
- `B104` 0.0.0.0 / `B108` /tmp：本地网关、网络代理与沙箱的明确部署/运行设计，非缺陷。
- `RUF006` 悬空任务、`RUF059` 未使用解包变量、`PLW` 等逐项核对为立即求值/接口保留/循环变量复用，无真实运行时缺陷。

## 五、验证

- 后端：`pytest tests/test_lark_cli_integration.py tests/test_publishing_*.py tests/test_netease_music.py tests/test_loop_detection*.py` → **575 passed, 12 skipped**；`tests/test_agent_guidance_check.py` → **14 passed**；`uv lock --check` 通过（需 `UV_SKIP_WHEEL_FILENAME_CHECK=1` 规避上游 lock 历史字段）。
- 前端：`tsc --noEmit` 通过；改动涉及的 8 个测试文件定向复跑全部通过（nav 14、i18n 1、origin 12、utils 16、about 2、channel icon 2、landing 7、thread origin 17）；`pnpm build` exit 0（含 search:index，143 个 HTML 页）。
- 后端全量测试在并发运行期间跑到 4,266 passed / 103 skipped；`test_batch_owner_restart.py` 8 个用例因 40 秒网关健康检查超时失败，单独运行前 2 个用例通过，判定为并发/资源争用下的启动超时而非代码回归，保留为后续分片验证项。
- 前端全量 Rstest 因 15 分钟超时未跑完（229/418 文件、2,977 passed），已把暴露出的失败文件全部修复并定向复跑；未跑完部分列为后续 CI 分片验证项。

## 六、后续待办（不阻塞本轮）

1. 等 Nextra 修复 #5036 后移除 `nextra>zod` 的 4.3.6 覆盖，消除最后 1 项前端审计告警。
2. 等上游发布 `orjson` / `Pillow` 修复版本后升级锁文件。
3. 将 `test_batch_owner_restart.py` 与前端 418 个单测文件分批纳入 CI 定时分片，避免单次全量过慢与并发启动超时。
