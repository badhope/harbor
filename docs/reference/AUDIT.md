# Harbor 开源对标审计记录（2026-12-30）

结论：此前的“全部完成”标记过于乐观。逐项对照参考实现与真实代码后，确认多项是**基础版/接口版**，不是完整对标。以下按严重程度记录问题与处理。

## 已修复的实质错误

1. **Article 映射误判**：`article_mapping` 之前把 `source_draft_id` 纳入比较，导致分发子稿即使内容完全相同也被标为 `differs_from_article=true`。已改为只比较内容字段并补测试。
2. **分发批量发布漏审核根稿**：之前只检查子稿 `review_status`，根稿处于 `submitted/changes_requested` 时子稿仍可能发布。已加入根稿审核阻断。
3. **跨平台草稿批量发布漏审核与 Webhook**：之前批量发布不检查稿件审核状态，且 `background_tasks=None` 导致不触发 Webhook。已补审核阻断并传入 BackgroundTasks。

## 仍不完整/未达标项（计划已改回 `[~]`）

| 编号 | 参考项目 | 问题 | 证据/现状 | 影响 |
| --- | --- | --- | --- | --- |
| A1 | social-auto-upload | 大适配器未按职责拆分 | `csdn.py` 约 1648 行、`juejin.py` 约 1065 行；只拆出 `csdn_api.py`/`juejin_api.py` 签名上传纯函数 | 维护成本高，不是参考项目的 session/options/content_editor/publish/verify 结构 |
| A2 | Wechatsync | 正文图片只上传本地图片 | 发布流程 `uploader` 对 `http(s)` 返回原链接，不下载转存；CSDN/掘金上传仅 Mock 单测，未真实平台验证 | 远程图片不会进平台图床 |
| A3 | Wechatsync | CSDN 快速草稿未小样本实测 | `saveArticle` 签名请求仅 Mock 测试，payload 字段（tags/categories 等）可能与真实接口有差异；默认关闭 | 不能宣称真实可用 |
| A4 | Postiz | 并发队列/失败退避名不副实 | `publish_queue.py` 只有进程内 asyncio 信号量；失败退避只通过限流暂停 30 分钟，不是通用退避 | 多 worker/多实例不共享，瞬时失败没有统一退避策略 |
| A5 | Postiz | 24h/72h 回访不完整 | 只有按需 GET 接口，没有定时触发任务与发布后 24/72 小时快照；流量只匹配最新 insights 的 top/low 文章，标题评分是关键词启发式 | 不是自动回访闭环 |
| A6 | Mixpost | 批次取消只有文件标记 | 同步循环在每项前检查 `.cancel` 文件，无批次作业表/状态/取消结果持久化；跨进程不可靠 | 只适合单进程轻量使用 |
| A7 | Mixpost | 媒体文件夹/收藏无 UI | 只有 `PATCH /media/{id}` 与列表筛选参数，媒体库弹窗未接入 | 用户无法从页面使用 |
| A8 | Wechatsync | 跨平台草稿批量操作无前端入口 | 只有 `POST /drafts/batch` API；预检未合并内容画像检查 | 能力只在 API 层 |
| A9 | social-auto-upload | 工具分组只是元数据 | `registry.tool_groups()` 生成字符串列表，没有按平台注册实际工具/CLI 命令组 | 不是真正的工具注册体系 |
| A10 | social-auto-upload | 账号健康巡检不完整 | `GET /accounts/health` 只分类登录态/配置/身份/限流；没有页面结构变化检测 | 覆盖不足 |
| A11 | Wechatsync | 远端草稿能力只有契约 | `get_drafts/update_post/delete_post` 默认抛 `PlatformError`，四个适配器均未实现 | 不能真正管理远端草稿 |
| A12 | Wechatsync | 表格转文本策略没有平台启用 | `convert_tables_to_text` 字段与测试存在，但所有平台 policy 都是 False，实际发布不会触发 | 只是可用开关，不是已覆盖差异 |

## 已真实验证的部分

- 发布域单元/路由测试 119+ passed、线上健康检查 200、平台目录 `capability_map`/`tool_groups`、运营 `error_stats`/`system_status`、月历事件、Article 投影、分发对比、回访接口、账号健康接口均有实际响应或浏览器截图验证。
- 真实发布相关能力（CSDN/掘金图片上传、CSDN 快速草稿）尚未在生产发布流程中真实使用，必须做小样本实测后才能勾回 `[x]`。


## 继续修复（2026-12-30 晚第二波）

### 已关闭

- **A2 正文远程图片转存**：CSDN/掘金正文图片支持下载远程图片并上传，带 SSRF 校验；2026-12-30 用线上真实会话对 CSDN、掘金分别验证了本地 PNG 上传和远程 `https://httpbin.org/image/png` 转存，均成功返回平台图片 URL。真实测试还发现并修复了两个 Mock 测不出来的 bug：
  - CSDN 签名请求必须传 `imageTemplate="standard"`，且 OBS 表单要带签名返回的全部 `customParam`（含 `x:watermark` / `x:templateName`），否则 OBS 返回空响应无法解析。
  - 掘金 TOS 的 `Content-CRC32` 必须是 8 位十六进制字符串，原来传十进制导致 `4007 mismatch checksum`。
- **A4 失败退避**：`publish_queue` 增加按平台指数退避（30s 起、封顶 30 分钟），单稿与两种批量发布都接入 429/跳过；成功发布清零，失败类型为限流/瞬时错误时记录。仍是进程内状态，无跨进程队列。
- **A5 24h/72h 回访**：每日发布任务前会自动运行 `run_due_revisits`，按发布龄写入 24h/72h 去重回访快照，并保留历史 `revisits/<publication>.json`；标题评分仍是关键词启发式。
- **A6 批次运行状态**：新增 `.run.json` 运行记录（run_id、状态、计数、取消标记、起止时间）和 `GET /drafts/{id}/distribution/run`；取消同步更新运行记录。仍是同步执行。
- **A7 媒体库 UI**：媒体弹窗接入只看收藏、按文件夹筛选、单图文件夹编辑与收藏切换。
- **A11 部分**：MetaWeblog 适配器实现 `get_drafts / update_post / delete_post` 真实 XML-RPC 调用并补单测；CSDN/掘金/博客园的远端草稿方法仍只有契约。

### 仍未关闭

- **A1 适配器包级拆分**：`csdn.py`/`juejin.py` 主体仍是大类，只拆了签名上传纯函数；未完成 session/options/content_editor/publish/verify 拆包。
- **A3 CSDN 快速草稿真实接口**：仍只有 Mock 测试，未用真实 CSDN 账号创建草稿验证（默认关闭，失败回退编辑器）。
- **A8 跨平台草稿批量前端 UI**：仍只有后端 `POST /drafts/batch`，没有多选操作入口；预检未合并内容画像。
- **A9 工具分组实际注册**：`tool_groups` 仍是目录元数据，不是实际工具/命令注册。
- **A10 账号健康页面结构告警**：仍无页面结构变化检测。
- **A11 其他平台**：CSDN/掘金/博客园未实现远端草稿列表/更新/删除。
- **A12 表格转文本默认策略**：平台 policy 仍未启用 `convert_tables_to_text`。


## 第三波真实收口（2026-12-31）

前两波登记为「仍未关闭」的项已全部落地，提交 `c2a3c6d5c`（含后续 UI 修复 `de6ba19f2`、`731e61f6d`、`368ffb3f7`），已推送 GitHub / Gitee / GitCode 并部署线上。

| 编号 | 状态 | 落地与验证证据 |
| --- | --- | --- |
| A1 | 已关闭 | `adapters/csdn.py` / `juejin.py` 替换为 `csdn/`、`juejin/` 包，按 `session/options/content_editor/publish/verify/remote` 拆分；Mixin 统一命名为 `SessionMixin` 等；只跑发布域测试 `133 passed`，线上真实接口复验通过。 |
| A2 | 已关闭 | 见第二波；本轮线上复验 CSDN/掘金远端草稿时继续使用同一签名上传/客户端实现，未回归。 |
| A3 | 已关闭 | 线上真实 CSDN 会话运行 `CSDNAdapter._publish_fast_draft` 成功创建临时草稿（`draft=True, published=False, warnings=[]`），经 `get_drafts` 查得并回读标题，再经新 `remote.delete_post` 删除并确认列表消失；临时草稿已清理。 |
| A4 | 已关闭 | `publish_queue.py` 并发槽和失败退避改为共享状态文件 + `fcntl.flock`，槽位记录 pid/时间并清理死进程/超时槽；子进程测试验证父进程占用时子进程阻塞、释放后可获得槽位，退避跨进程持久化。 |
| A5 | 已关闭 | `revisit.py` 流量匹配覆盖 `top_articles/low_articles/top_30d/bottom_30d/latest/articles` 全部桶；标题评分改为流量词 + 历史相似文章（字符 bigram Jaccard + 英文技术词重叠）+ 结构分并返回解释；`daily.py` 发布前读取审核状态，`submitted/changes_requested` 时阻断并记录 `stage=review`，不调用发布。 |
| A6 | 已关闭 | 见第二波批次 `.run.json` 状态/取消记录；本轮无回归。 |
| A7 | 已关闭 | 见第二波媒体库文件夹/收藏 UI；本轮无回归。 |
| A8 | 已关闭 | 后端 `POST /drafts/batch` 预检合并内容画像 errors/warnings，发布前置阻断画像错误；前端新增「批量操作」弹窗支持勾选多稿、预检/发布/删除、严格检查、确认与逐条结果，线上真实浏览器验证通过并修复了弹窗横向溢出（`de6ba19f2`）。 |
| A9 | 已关闭 | 新增 `app.publishing.cli`（`python -m app.publishing.cli platforms / platform <id> account|options|preflight|publish|verify|remote-list|remote-update|remote-delete`），变更操作要求 `--confirm`；`registry.tool_groups()` 返回实际命令；注册 `publishing_platform` 智能体工具（线上 `config.yaml` 已补注册，线上 CLI `platforms` 与 `platform csdn account` 实跑成功）。 |
| A10 | 已关闭 | 新增 `structure_health.py`：从四个适配器 `check_account` 提取响应字段签名，首次健康写入 `publishing/structure_baselines/<platform>.json`，后续变化返回 `structure_changed/structure_warning/...`；新增人工确认接口 `POST /accounts/{platform}/structure/confirm` 与账号卡按钮。线上三平台自动建立基线为 `stable`；受控制造博客园基线缺少字段后，账号页真实显示「页面结构变化」告警与新增字段说明，点击「已人工确认，更新基线」后提示成功、告警消失、基线恢复为真实字段集。 |
| A11 | 已关闭 | `CNBlogsAdapter`、`MetaWeblogAdapter`、`CSDNAdapter`、`JuejinAdapter` 均实现 `get_drafts/update_post/delete_post`；新增远端草稿 HTTP 路由与账号卡「远端草稿」弹窗。线上真实会话对博客园、CSDN、掘金分别完成「创建临时草稿 → 列表可见 → 更新标题 → 列表反映 → 删除 → 列表确认消失」，全部成功且临时数据已清理；MetaWeblog 为 XML-RPC 协议实现，生产凭据因内网/回环保护区被安全策略拒绝（非代码缺口），由协议单测覆盖。 |
| A12 | 已关闭 | `content_policy.py` 为 MetaWeblog 启用 `convert_tables_to_text=True`，测试覆盖表格转文本、代码围栏保护与 CSDN 保留 Markdown 表格。 |

### 线上验收记录

- 部署：`c2a3c6d5c` 拉取并 `pnpm build`、`systemctl restart harbor` 后 `/health` 200；线上 `config.yaml` 增加 `publishing_platform` 工具注册。
- 接口：`GET /api/publishing/platforms` 四平台 `capability_map` 均含 `get_drafts/update_post/delete_post=true` 与完整 `tool_groups`；`GET /api/publishing/accounts` 三可用平台 `structure_status=stable`；`GET /api/publishing/accounts/{platform}/remote-drafts` 三平台返回 200（CSDN/掘金有真实草稿，博客园暂无草稿）；`POST /api/publishing/drafts/batch` 预检返回 200。
- 真实平台：CSDN/掘金/博客园远端草稿列表、更新、删除全链路实测成功并清理；CSDN 快速草稿实测成功并清理。
- 浏览器：真实登录线上工作台，验证写稿台平台能力标签包含远端草稿/远端更新/远端删除，批量操作弹窗与远端草稿弹窗布局与交互正常；发现并修复弹窗横向滚动条、删除/加载文案错误与结构告警被按钮挤压成窄列的问题。截图：`screenshots/harbor-publishing-batch-dialog-2026-12-31.png`、`harbor-publishing-account-remote-drafts-2026-12-31.png`、`harbor-publishing-remote-drafts-dialog-2026-12-31.png`、`harbor-publishing-structure-alert-2026-12-31.png`、`harbor-publishing-structure-confirmed-2026-12-31.png`。
- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → `133 passed`；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、服务器 `pnpm build` 通过。

## 第四波代码治理审计（2026-12-31）

本轮按“检查完成情况、更新已有代码、去除旧代码旧内容、模块化、优化强化”的要求做全量代码审计与重构，未引入新功能、未改外部 API 契约。

| 编号 | 发现 | 处理 | 验证 |
| --- | --- | --- | --- |
| B1 | `backend/app/gateway/routers/publishing.py` 2722 行单文件混放全部模型、辅助函数与 65 个路由；`create_draft_record` 上重复声明两个相同的 `@router.post("/drafts")` 装饰器 | 拆为 `app/gateway/routers/publishing/` 包：`schemas.py`（Pydantic 模型与校验）、`common.py`（锁、响应转换、适配器解析、发布结果持久化）、`platforms.py`、`assist.py`、`operations.py`、`distribution.py`、`templates.py`、`drafts.py`、`media.py`、`publications.py`；删除重复装饰器；保留测试依赖的兼容属性与动态重定向 | 拆分前后路由集合对比：65 个唯一方法+路径一致、缺失 0、新增 0；发布域 `133 passed`；`ruff check` 通过 |
| B2 | `backend/app/publishing/daily.py` 1359 行，其中约 250 行为静态选题与标签数据 | 拆出 `app/publishing/daily_topics.py`；`daily.py` 继续导出 `_TOPICS` / `_LENGTH_RULES` / `_PLATFORM_TAGS` 等名称，内部调用与测试 monkeypatch 点保持不变 | `test_publishing_daily.py`、`test_publishing_closeout.py` `24 passed`；全量发布域 `133 passed` |
| B3 | 前端 `draft-editor.tsx` 1499 行包含纯数据转换、控件、设置面板与主流程；`operations-center.tsx` 861 行混合辅助函数与多个卡片组件 | 拆出 `draft-editor-model.ts`、`draft-editor-fields.tsx`、`draft-platform-settings.tsx`、`operations-cards.tsx`；`draft-editor.tsx` 1029 行，`operations-center.tsx` 452 行 | `tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过 |
| B4 | 根 `README.md` 仍写“正在从旧 Harbor 迁移…当前已落地 cnblogs-publish”；`docs/guide/publishing.md` 仍写四页签，缺收口能力说明 | README 改为当前内容发布能力清单；指南更新为六页签并补充批量操作、远端草稿、页面结构健康、CLI/智能体工具和模块结构章节 | 文档复核无“旧 Harbor 迁移”与“四个页签”过期描述（历史计划文件保持原记录） |
| B5 | 疑似死代码候选（`collect_traffic`、`run_batch`、`update_batch_run`、`build_pack`、`upload_pack` 等）需要确认能否删除 | 逐一检查全仓与同文件调用：均为真实调用链（路由/任务/内部函数），未删除；快速引用扫描未发现未被引用的发布域模块；历史 `config.yaml.bak-*`、本地 `screenshots/`、临时目录均为本地忽略/验收证据，保留不动 | 静态引用核对记录与 `git status` |

### 线上验收

- 代码提交 `be1b72802` 推送 GitHub / Gitee / GitCode 三端并部署到 `1.15.52.23:/opt/harbor`；`/health` 200。
- 线上真实接口：`GET /api/publishing/platforms` 四平台数据与 `capability_map`/`tool_groups` 正常；`GET /api/publishing/accounts` 三可用平台 `ok/stable`、MetaWeblog `needs_login`；工单/草稿列表等只读接口无回归；真实浏览器打开写稿台与运营复盘页确认平台设置面板、批量弹窗入口、运营卡片渲染正常且无横向溢出。
- 浏览器复验发现工作台六页签在 1920 宽、侧栏展开时文字被截断；提交 `2fd7fbfb7` 与 `a648f2282` 两种尺寸收紧图标/间距/字号后三端推送并重新构建部署，刷新线上页面确认六个页签完整显示，截图 `screenshots/harbor-publishing-workbench-tabs-2026-12-31.png`；`git status` 复核发现拆包后旧 `backend/app/gateway/routers/publishing.py` 删除未入库，补提交 `a5beefb59` 移除（2722 行）并同步线上。



## 第五波性能与分页优化（2026-12-31）

| 编号 | 状态 | 处理与证据 |
| --- | --- | --- |
| C1 | 已关闭 | 发布记录接口与存储层支持 `offset/total`，前端发布记录无限分页与“加载更早的发布记录”，页签计数取真实总数并修正副标题文案；`test_publishing_router.py` 新增 35 条记录分页/越界/隔离/非法参数测试；线上 `total=26`，offset 0/10/20/30 切片 10/10/6/0。 |
| C2 | 已关闭 | 拆出 `publishing-flow.tsx`；稿编辑器/账号卡/历史/收件箱/运营/概览/AI 弹窗/全部业务弹窗改为 `next/dynamic` 懒加载；发布页初始块 1771.5 KB → 1602.5 KB（-169 KB，约 -9.5%）；线上浏览器 chunk 数 35→36（平台账号）→37（发布记录）→38（批量弹窗）按需递增。 |
| C3 | 已关闭 | `_PUBLISH_LOCKS` 改为 `WeakValueDictionary`，新增释放测试；发布域测试 `135 passed`。 |
| C4 | 已关闭 | 媒体列表三次排序合并为一次；运营 `system_status` 改用全量发布记录统计（线上 `publications_total=26`）。 |
| C5 | 已关闭 | 四个 `gap.md` 的旧“待做/未做”统一改为已收口/已完成；指南与参考文档补充第五波记录。 |

### 线上验收

- 提交 `9d6c0eb2c`、`ae75a57a3` 已三端推送并部署到 `1.15.52.23:/opt/harbor`，服务器 `pnpm build` exit 0，重启后 `/health` 200。
- 浏览器：键盘右方向键从写稿台切到平台账号（焦点与面板同步），继续切到发布记录正常加载；`tabpanel` 的 `aria-labelledby` 与页签 `aria-controls` 对应；批量操作弹窗打开正常。截图 `screenshots/harbor-publishing-history-2026-12-31.png`。
