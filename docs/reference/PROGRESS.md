# 对标学习进度看板

| 时间 | 参考项目 | 事项 | 状态 | 产物/提交 |
| --- | --- | --- | --- | --- |
| 2026-12-30 | Wechatsync / Postiz / Mixpost / social-auto-upload | 浅克隆 4 个参考仓并登记 commit、许可证 | 已做完 | `reference/`（仓外只读，未入库） |
| 2026-12-30 | 四个参考项目 | 建立总计划、参考台账与项目级对照文档 | 已做完 | `docs/reference/PLAN.md`、`docs/reference/*/analysis.md`、`gap.md` |
| 2026-12-30 | Wechatsync | P0：平台内容预处理策略（HTML 注释/iframe/script/style/空图片清理，代码围栏保护，平台目录暴露 policy） | 已做完 | `backend/app/publishing/adapters/content_policy.py`、测试 `test_publishing_content_policy.py`；发布域 95 passed，线上验证 content_policy 已返回 |
| 2026-12-30 | Postiz | P0：发布错误结构化分类（7 类、处置提示、可重试标记，旧记录读取时动态分类，接口返回） | 已做完 | `backend/app/publishing/error_kinds.py`、测试 `test_publishing_error_kinds.py`；发布记录接口已返回 error_kind/label/hint/retryable；首轮提交 `033a6c669` 已三端推送并部署 |
| 2026-12-30 | Mixpost | P1：分发矩阵批量发布（显式确认、逐平台预检/落库/Webhook、已发布与待复检跳过、幂等）与协作弹窗批量发布按钮 | 已做完 | `publishing.py`、`collab.py`、`test_publishing_router.py`、`collab-dialog.tsx`；接口 33 passed |
| 2026-12-30 | Postiz | P1：发布记录与分发条目展示错误类型/处置建议 | 已做完 | `publication-history.tsx`、`collab-dialog.tsx`、`types.ts`、`api.ts`、i18n |
| 2026-12-30 | Mixpost | P1：发布月历接口与运营页月历（排期草稿 + 发布记录） | 已做完 | `GET /api/publishing/calendar`、`calendar-panel.tsx`、`operations-center.tsx`；路由测试覆盖 |
| 2026-12-30 | social-auto-upload | P1：会话身份指纹绑定与 CSDN/掘金账号检查串号提示 | 已做完 | `browser_support.py`、`csdn.py`、`juejin.py`、`test_publishing_session_identity.py` |
| 2026-12-30 | 四个参考项目 | 能力覆盖矩阵（参考能力 / Harbor 现状 / 本轮补齐 / 超出与缺口） | 已做完 | `docs/reference/CAPABILITY-MATRIX.md` |
| 2026-12-30 | Wechatsync | P1：正文图片统一上传接口 / `get_drafts/update/delete` 能力契约 / API 优先草稿路径评估 | 待做 | — |
| 2026-12-30 | Postiz | P1：发布状态机统一、错误历史、结果未知确认流（单稿入口强提示） | 待做 | — |
| 2026-12-30 | Mixpost | P1：账号级限流/暂停状态、草稿标签/筛选、系统状态区块 | 待做 | — |
| 2026-12-30 | social-auto-upload | P1：多账号会话隔离、发布结果独立快照；P2：适配器按职责拆分 | 待做 | — |

> 状态只认已提交并验证的改动；“看懂了”不记为完成。每个落地项完成后同步更新本表与对应 `gap.md`。
## 第三轮 P1 补齐（2026-12-30）

| 参考项目 | 事项 | 状态 | 产物 |
| --- | --- | --- | --- |
| Postiz | 发布状态阶段 `status_stage`、错误历史 `error_history`（最多 10 条）、核验失败追加历史、单稿未知结果未带 `force=true` 返回 409 提示先复检 | 已做完 | `status_machine.py`、`publishing.py`、`publication-history.tsx`、`test_publishing_status_machine.py` |
| Wechatsync | 适配器能力契约 `get_drafts/update_post/delete_post/upload_content_image` 默认实现与目录 `capability_map` | 已做完 | `adapters/base.py`、`test_publishing_status_machine.py` |
| Mixpost | 运营接口 `system_status` 与运营页系统状态卡（已回读/待复检/失败发布/失败任务/最近运行） | 已做完 | `publishing.py`、`operations-center.tsx`、类型与 i18n |
| social-auto-upload | 发布记录结构化结果快照 `results/<id>.json`（0600，只读复检字段，发布与复检后写入） | 已做完 | `results.py`、`publishing.py`、路由测试 |

## 第二轮部署与验收（2026-12-30）

- 提交：`7b12d6282 feat(publishing): batch distribution publish, calendar and session identity`，已推送 GitHub / Gitee / GitCode 三端。
- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → **98 passed**；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、`next build` 通过。
- 部署：`/opt/harbor` 已快进到 `7b12d62`，服务器已重建前端并重启 `harbor`；`/health` 返回 healthy，`https://harbor.badhope.top/health` 200。
- 线上验收：`GET /api/publishing/calendar?month=2026-12` 返回合并事件；未确认批量发布返回 400「批量发布需要明确确认（confirm=true）」；`/workspace/publishing` 页面 200。

## 第三轮部署与验收（2026-12-30）

- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → **103 passed**；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、服务器 `pnpm build` 通过。
- 提交：`c8b2ed93f feat(publishing): add status history, unknown-result guard, result snapshots and system status`，已推送 GitHub / Gitee / GitCode 三端并同步 `/opt/harbor`，重启后 `/health` 200。
- 线上验收：`GET /api/publishing/operations` 返回 `system_status`（当前 23 条发布记录、10 已回读、5 待复检、8 失败发布、13 个定时任务、5 个失败任务）；运营页真实浏览器截图确认「发布月历」正常渲染并可切换月份、「系统状态」四格概览正常显示；截图保存 `screenshots/harbor-operations-calendar-status-2026-12-30.png`。
- 线上批量发布与月历接口上一轮已验证；本次未触发真实发布。
- 追加提交 `6dbf663ab fix(publishing): expose adapter capability map in platform catalog`：平台目录接口线上已返回四平台 `capability_map`（publish/verify/cover_upload/columns/get_drafts/update_post/delete_post/upload_content_image），并已三端同步、部署重启。


## 第四轮 P1 持续补齐（2026-12-30）

| 参考项目 | 事项 | 状态 | 产物 |
| --- | --- | --- | --- |
| Wechatsync | 内容预处理扩展（列表规范化、表格转文本、懒加载修复、外链剥离）；通用正文图片管道与 MetaWeblog 真实 `newMediaObject` 上传/失败回退 | 已做完 | `content_policy.py`、`content_images.py`、`metaweblog.py`、测试 |
| Postiz | 运营 `error_stats` 失败类型聚合与前端分布展示；`daily` 未知结果保护、错误分类/历史/快照 | 已做完 | `publishing.py`、`daily.py`、`operations-center.tsx`、测试 |
| Mixpost | 草稿 `tag/q/platform` 过滤与写稿台筛选；账号限流暂停状态（发布 429/批量跳过/账号卡提示/健康状态）；月历叠加定时档期 | 已做完 | `account_state.py`、`publishing.py`、`publishing-workbench.tsx`、`account-card.tsx`、`calendar-panel.tsx` |
| social-auto-upload | `accounts/<alias>.json` 别名会话与 `account_alias` 发布/复检/记录；快照读取接口 | 已做完（后端基础） | `browser_support.py`、`publishing.py`、`results.py`、测试 |

## 第四轮部署与验收（2026-12-30）

- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → **110 passed**；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、服务器 `pnpm build` 通过。
- 提交：`6c9eec0ec feat(publishing): expand content policy, image upload, rate limits, filters and error stats`，已推送 GitHub / Gitee / GitCode 三端并同步 `/opt/harbor`、重建前端、重启 `harbor`；`/health` 200。
- 线上验收：`GET /api/publishing/operations` 返回 `system_status`（含 `paused_accounts`）与 `error_stats`（当前 13 条失败：未分类 5、校验失败 5、限流 2、审核/回读 1）；`GET /api/publishing/drafts?q=SQLite` 返回筛选结果；`GET /api/publishing/accounts` 返回四平台 `health_status`；`GET /api/publishing/calendar?month=2026-12` 事件含 `automation`、`publication` 两类。
- 真实浏览器截图确认：发布月历已叠加定时任务档期（天蓝色标签）、系统状态卡与失败类型分布正常显示；截图保存 `screenshots/harbor-operations-error-stats-calendar-2026-12-30.png`。


## 第四轮补充（2026-12-30）

- 预检新增同平台 ±1 小时排期冲突 warning；发布记录新增“结果快照”入口（调用 `GET /publications/{id}/snapshot`）。
- 提交 `673bab60a feat(publishing): warn on schedule conflicts and link publication snapshots` 已推送三端并部署，前端重建、服务重启后 `/health` 200。


## 第五轮 P1 收口（2026-12-30）

| 参考项目 | 事项 | 状态 | 产物 |
| --- | --- | --- | --- |
| Wechatsync | CSDN 签名直传正文图片、掘金 ImageX（AWS4 签名）正文图片上传并接入发布流程；CSDN 快速草稿 API（`csdn_fast_draft` 默认关闭、失败回退编辑器，写稿台开关） | 已做完 | `csdn.py`、`juejin.py`、`draft-editor.tsx`、平台测试 |
| social-auto-upload | 会话导入/删除接口 `PUT/DELETE /platforms/{id}/session`；账号卡导入 JSON 会话；CSDN/掘金写稿台账号别名字段 | 已做完 | `browser_support.py`、`publishing.py`、`account-card.tsx`、`draft-editor.tsx`、路由测试 |

## 第五轮部署与验收（2026-12-30）

- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → **114 passed**；`ruff check`、前端 `tsc --noEmit`、ESLint、服务器 `pnpm build` 通过。
- 提交：`cd68aea9d feat(publishing): add CSDN/Juejin image upload, fast draft and session import` 已推送 GitHub / Gitee / GitCode 三端并部署，重启后 `/health` 200。
- 线上验收：平台目录返回 `upload_content_image: true`（CSDN/掘金/MetaWeblog）；真实浏览器截图确认平台账号页三个浏览器平台显示“导入会话”入口；截图保存 `screenshots/harbor-account-session-import-2026-12-30.png`。
- P1 清单已全部勾选，剩余为 P2 项（Article 统一模型/能力目录展示、并发限流队列、24h/72h 回访、版本 diff、批次取消重试、媒体文件夹、适配器拆分、工具分组）。


## 第六轮 P2 收口（2026-12-30）

| 参考项目 | 事项 | 状态 | 产物 |
| --- | --- | --- | --- |
| Wechatsync | 统一 `Article` 模型与分发映射、写稿台能力目录标签、跨平台草稿批量预检/发布/删除 | 已做完 | `article.py`、`publishing.py`、`publishing-workbench.tsx`、测试 |
| Postiz | 平台并发信号量队列、24h/72h 回访与标题候选评分、审核状态介入单稿/分发/批量发布 | 已做完 | `publish_queue.py`、`revisit.py`、`collab.py`、`publishing.py`、测试 |
| Mixpost | 分发版本对比前端提示、仅重试失败/取消批次、媒体文件夹与收藏接口 | 已做完 | `collab.py`、`publishing.py`、`store.py`、`collab-dialog.tsx`、测试 |
| social-auto-upload | CSDN/掘金签名上传纯函数拆分、平台工具分组、账号健康巡检 | 已做完 | `csdn_api.py`、`juejin_api.py`、`registry.py`、`publishing.py`、测试 |

## 第六轮部署与验收（2026-12-30）

- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → **119 passed**；`ruff check`、前端 `tsc --noEmit`、ESLint、服务器 `pnpm build` 通过。
- 提交：`281881040 feat(publishing): complete P2 parity items (article, queue, revisit, diff, media, split)` 与修复提交 `9a1640a00 fix(publishing): support dict traffic insights in revisit scoring` 已推送 GitHub / Gitee / GitCode 三端并部署，重启后 `/health` 200。
- 线上验收：`GET /drafts/{id}/article` 返回 Article 与分发映射；`GET /drafts/{id}/distribution/compare` 返回平台差异；`GET /publications/{id}/revisit` 返回 24h/72h 窗口与流量匹配；`GET /accounts/health` 返回健康汇总；平台目录返回 `tool_groups`；媒体库筛选正常。
- 真实浏览器截图确认写稿台已展示平台能力标签（例如“博客园 · 发布 · 回读”）；截图保存 `screenshots/harbor-workbench-capability-badges-2026-12-30.png`。
- `docs/reference/PLAN.md` 全部计划项已勾选。

## 审计纠正（2026-12-30 晚）

- 复核后发现此前把多个 `[~]` 基础版误标为 `[x]`：适配器完整拆分、远端图片转存、CSDN 快速草稿真实接口、进程内队列、24/72h 自动回访、批次取消持久化、媒体库 UI、工具分组实际注册、账号页面结构告警、远端草稿实现等仍未完成。
- 修复 3 个实质错误：Article 映射把 `source_draft_id` 纳入比较导致误判差异；分发批量发布漏查根稿审核状态；跨平台草稿批量发布漏审核阻断与 Webhook。
- 计划书已改回 `[~]` 并在 `docs/reference/AUDIT.md` 记录证据；不再把 Mock 测试和接口存在等同于完整对标。


## 第二波真实修复（2026-12-30）

- 真实会话验证 CSDN/掘金图片上传，发现并修复 CSDN `imageTemplate`/customParam 与掘金 CRC32 十六进制两个 Mock 测不出的问题；本地图与远程图转存均线上实测成功。
- 发布失败指数退避、每日 24h/72h 回访快照、批次运行状态持久化、媒体库收藏/文件夹 UI、MetaWeblog 远端草稿操作均已落地。
- 仍未完成项保留在 `PLAN.md` 的 `[~]` 与 `AUDIT.md`：适配器拆包、CSDN 快速草稿实测、跨平台批量 UI、工具实际注册、账号页面结构告警、其余平台远端草稿、表格默认策略。

## 第七轮审计收口（2026-12-31）

- 关闭 `PLAN.md` / `AUDIT.md` 剩余全部 `[~]`：A1 适配器包级拆分（CSDN/掘金按 session/options/content_editor/publish/verify/remote 拆包）；A3 CSDN 快速草稿真实小样本；A8 批量操作前端弹窗 + 画像合并预检；A9 真实 `harbor-publish` CLI 与 `publishing_platform` 工具注册；A10 页面结构签名基线/漂移告警/人工确认；A11 四平台远端草稿列表/更新/删除 + 前端管理弹窗；A12 MetaWeblog 表格转文本；以及 P2 残留（文件锁跨进程并发槽与持久退避、标题评分相似度+结构分、daily 审核阻断、流量全桶匹配）。
- 测试：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → **133 passed**；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、服务器 `pnpm build` 通过。
- 提交与部署：`c2a3c6d5c feat(publishing): close remaining audit gaps (...)`、`de6ba19f2 fix(publishing): prevent batch and remote draft dialogs from horizontal overflow`、`731e61f6d fix(publishing): correct remote draft dialog actions and loading copy`、`368ffb3f7 fix(publishing): show account structure alert across full card width`，均已推送 GitHub / Gitee / GitCode 三端并部署；线上 `config.yaml` 增加 `publishing_platform` 工具注册，重启后 `/health` 200。
- 线上真实接口：平台目录四平台能力映射与真实工具命令返回正常；账号健康三可用平台 `structure_status=stable`；CSDN/掘金/博客园远端草稿路由返回 200；批量预检接口 200。
- 真实平台实测（线上服务器真实会话）：CSDN 快速草稿创建→列表→更新→删除全链路成功；CSDN、掘金、博客园远端草稿分别完成「创建临时草稿 → 列表可见 → 更新标题 → 列表反映 → 删除 → 确认消失」，临时数据已清理。
- 真实浏览器验收：登录线上工作台确认写稿台展示远端草稿/远端更新/远端删除能力标签；批量操作弹窗与账号页远端草稿弹窗可用。验收中发现并修复：批量弹窗横向溢出（出现横向滚动条、右侧按钮被裁切）、远端草稿删除按钮误显示“批量删除”、加载文案误显示“正在检查账号…”；修复后重新构建部署并复查正常。
- 结构告警真实验收：受控制造博客园基线字段缺失后，线上账号卡显示「页面结构变化」告警（整行展示，说明新增字段）；点击「已人工确认，更新基线」后提示成功、告警消失，基线恢复真实字段集；最终账号状态为 `cnblogs/csdn/juejin = ok/stable`、`metaweblog = needs_login`。截图保存在 `screenshots/harbor-publishing-*-2026-12-31.png`。

## 第八轮代码治理与模块化（2026-12-31）

- 发布路由拆包：`app/gateway/routers/publishing.py`（2722 行）拆为 `app/gateway/routers/publishing/` 包，按模型/公共辅助/平台/写作/运营/分发/模板/稿件/媒体/发布记录分域；修复 `POST /drafts` 重复路由装饰器；保留测试依赖的 `router`、`_get_adapter_or_404`、`MAX_MEDIA_BYTES`、`automation_images`、`cnblogs` 兼容属性。
- 日常发布数据拆分：`daily.py` 的选题/长度规则/标签表拆到 `daily_topics.py`，`_TOPICS`/`_LENGTH_RULES`/`_PLATFORM_TAGS` 导出名与测试 monkeypatch 点不变。
- 前端拆分：稿编辑器拆出 `draft-editor-model.ts`、`draft-editor-fields.tsx`、`draft-platform-settings.tsx`；运营中心拆出 `operations-cards.tsx`。
- 文档更新：根 README 移除“正在从旧 Harbor 迁移”旧表述并列出当前发布能力；`docs/guide/publishing.md` 更新为六页签并补收口能力与代码结构说明。
- 旧代码复核：发布域无未引用模块，候选未引用函数均有真实调用，未误删；保留本地 gitignored 备份/验收截图。
- 验证：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → `133 passed`；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过。
- 提交与部署：`be1b72802 refactor(publishing): split API router, editor and operations modules` 已推送三端并部署；文档提交 `8c8d6d422`；线上真实浏览器验收发现桌面侧栏展开时六页签文字被截断（如“平台账号 3/4”），先后提交 `2fd7fbfb7 fix(publishing): keep workbench tab labels readable at desktop width` 与 `a648f2282 fix(publishing): tighten workbench tab spacing for full labels`，三端推送并重新构建部署；`/health` 200，刷新线上页面确认六页签完整显示（写稿台 33 / 平台账号 3/4 / 发布记录 26 / 互动收件箱 / 运营复盘 / 概览），截图 `screenshots/harbor-publishing-workbench-tabs-2026-12-31.png`；另提交 `a5beefb59 chore(publishing): remove superseded monolithic router file` 删除仓库中残留的旧单文件（线上已确认移除并重启 `/health` 200）。



## 第九轮性能、分页与无障碍优化（2026-12-31）

- 发布记录分页：`store.py` 新增 `list_publications_page` / `list_all_publications`；`GET /api/publishing/publications` 增加 `offset` 并返回 `total/limit/offset`；前端改用 `useInfiniteQuery`，发布记录页显示加载进度与真实总数，有更多历史时显示“加载更早的发布记录”；修正该页误用空状态文案的问题；页签计数使用总数；运营系统状态改用全量统计。
- 首屏性能：拆出 `publishing-flow.tsx`；工作台的稿编辑器、账号卡、发布记录、互动收件箱、运营复盘、概览、AI 写作弹窗、业务弹窗全部改为 `next/dynamic` 按需加载，仅激活/打开时挂载；补加载骨架与页签无障碍（`tabpanel`/`aria-controls`/roving tabindex/方向键与 Home/End）。
- 资源清理：`_PUBLISH_LOCKS` 改为 `WeakValueDictionary` 避免长驻进程泄漏锁对象；媒体库排序去重为一次排序；四个参考项目 `gap.md` 陈旧“待做/未做”表述全部改为真实收口状态。
- 测试与构建：后端 `ruff check` 通过，发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py -q` → **135 passed**；前端 `tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过；发布页初始块 1771.5 KB → 1602.5 KB（-169 KB，约 -9.5%），生成 25 个异步入口。
- 提交与部署：`9d6c0eb2c feat(publishing): paginate publication history and release publish locks`、`ae75a57a3 perf(publishing): lazy-load workbench panels and add history pagination UI` 已推送 GitHub / Gitee / GitCode 三端；服务器拉取、`pnpm build` exit 0、`systemctl restart harbor` 后 `/health` 200。
- 线上验收：`GET /publications?limit=10&offset=0/10/20/30` 返回 `total=26`、切片 10/10/6/0；运营 `system_status.publications_total=26`；真实浏览器确认页签键盘切换、`aria-controls`/`tabpanel` 关联、懒加载 chunk 数 35→36→37→38、批量弹窗打开与发布记录页文案/总数正常。截图 `screenshots/harbor-publishing-history-2026-12-31.png`。

## 第十轮 全仓 Bug 扫描与依赖治理（2026-12-31）

- 静态与安全扫描：Ruff 全仓通过、tsc 全量通过、Bandit 244,478 行 High/Medium 逐项复核（均为沙箱设计、DefusedExpatParser、参数化 SQL、SafeLoader 子类或关键字参数误报）；3 处非安全弱哈希补 `usedforsecurity=False`；飞书 CLI 所有 `urlopen` 统一走 `_open_lark_http`，拒绝非 http/https 协议并补单测。
- 真实缺陷修复：移除国外 IM 渠道后残留的前端失效测试与孤立 LICENSE 清理（导航注册表补 publishing 权限断言、关于页/翻译/来源回退/Buzz 图标/落地页断言同步）；后端 CI 入口测试改指 `ci.yml` 并在 hygiene job 接入 `scripts/check_agent_guidance.py`；适配 `@langchain/langgraph-sdk 1.18.3` 的 `state_updated_at` 与静态 client 类型。
- 前端依赖治理：移除未使用的 `nuxt-og-image`/`h3`/`defu`（-137 包）；升级 Streamdown、LangChain Core/LangGraph SDK、AI SDK、KaTeX；通过 overrides 修补 mermaid/dompurify/lodash-es/uuid/katex/parse5/brace-expansion/minimatch/ws；`pnpm audit --prod` 由 54 项漏洞降至 1 项（仅 Nextra 构建期 Zod 4.3.6，上游 #5036 未修，强升会破坏文档构建已回退）。`pnpm build` 通过。
- 后端依赖治理：`uv.lock` 升级 orjson 3.13.0、setuptools 84.2.1、e2b 2.68.1 / e2b-code-interpreter 2.11.16（移除受漏洞影响的 wcmatch/bracex），修正 lock 中 langchain-openviking 固定约束不一致；`pip-audit` 由 8 项降至仅剩无修复版本的 orjson / Pillow 告警，记录跟踪。
- 验证：改动后端定向测试 `575 passed, 12 skipped`（含 lark、publishing、loop_detection）；agent guidance `14 passed`；`uv lock --check` 通过；前端 tsc、改动文件 ESLint 与定向 Rstest（导航/i18n/来源/关于页/渠道图标/落地页/Streamdown）全部通过；`pnpm build` exit 0。全量测试因规模过大改用分片定向复跑，未跑完部分见审计报告后续待办。
- 审计报告：`docs/audit/2026-12-31-full-repo-bug-scan.md`。
- 部署与线上验收：服务器恢复后按 `--extra browser` 同步后端锁定依赖（orjson 3.13.0 / setuptools 84.2.1）；因 4GB 轻量机运行 `next build` 会触发 OOM 失联，前端改用本地已通过的 `.next` 生产构建产物同步到服务器，`harbor.service` 正常运行，`https://harbor.badhope.top/health` 200，首页标题 `Harbor · 内容港` 200，本地 Gateway 8001 / Next 3000 / Nginx 2026 全部就绪。

## 第十一轮 深度并发与出站安全审计（2027-01-01）

- 并发幂等：定位并修复单稿发布锁在持久化前释放、批量/分发发布在取锁前完成重复与待复检检查导致的重复发布竞态；三条路径改为锁内完成检查、预检、平台发布与结果落库，平台并发槽覆盖到持久化。新增 `tests/test_publishing_publish_race.py` 用可控阻塞持久化构造并发请求，验证单稿并发只发布一次、批量在锁后重新检查并跳过。
- 出站安全：修复 MetaWeblog/CSDN/掘金正文图片与封面下载先校验初始 URL 再 `follow_redirects=True` 的重定向 SSRF 绕过，以及正文图片先整包读入内存再判断 10MB 上限的问题。新增 `fetch_outbound_bytes` 逐跳校验重定向目标（最多 5 跳）、流式截断超限响应、校验 `image/` 类型；五个调用点全部接入，封面后缀优先按响应 `Content-Type` 选择，CSDN 补本地封面文件存在性校验。
- 事件循环优化：运营汇总的暂停账号统计改为线程池批量读取；Article 投影并发读取分发子稿；平台结构确认写入改走 `to_thread`；失败退避查询统一走 `to_thread`。
- 验证：新增定向测试 `7 passed`；发布域全量 `pytest -q tests/test_publishing_*.py` → **138 passed**；改动文件 `ruff check`、`py_compile`、`git diff --check` 通过。审计报告 `docs/audit/2027-01-01-deep-audit.md`。
- 提交与部署：`92051ccb8 fix(publishing): close publish races and harden outbound image fetches` 已推送 GitHub / Gitee / GitCode 三端；服务器拉取到 `92051cc` 并重启 `harbor.service`，日志无异常，`https://harbor.badhope.top/health` 200、首页标题 `Harbor · 内容港` 200。

## 第十二轮 每日自动发布并发与治理（2027-01-01）

- 自动发布槽位增加跨进程文件锁，覆盖“检查状态→生成→预检→发布→落库”整段，避免调度器/手动触发并发重复发布。
- 自动发布接入账号限流暂停、平台失败退避检查及 `platform_publish_slot`；新增 `publishing/publish_outcomes.py`，单稿/批量/分发发布与自动发布共用同一套发布结果状态更新。
- 新增 4 个回归测试（暂停跳过、退避跳过、并发串行化、限流失败更新状态）；`tests/test_publishing_daily.py` **18 passed**，发布域全量 **142 passed**；`ruff check`、`py_compile`、`git diff --check` 通过。详见 `docs/audit/2027-01-01-deep-audit.md` 第五节。
- 提交 `939a31172` 已三端推送并部署，服务器 `/opt/harbor` HEAD `939a311`，`harbor.service` active，线上 `/health` 200、首页 200。

## 第十三轮 批量写稿任务启动竞态与取消清理（2027-01-01）

- 修复 `assist_batches` 创建后到调度前的竞态：新增 60 秒调度宽限期，避免并发轮询/创建将刚写入的 running 任务误判为重启中断；调度失败或超期仍自动转 failed。
- 修复批次取消时未完成条目停留在 pending/running 的问题，统一标记 failed 并记录原因与完成时间。
- 新增 3 个回归测试；`tests/test_publishing_assist_batches.py` **7 passed**，发布域全量 **145 passed**；`ruff check`、`py_compile`、`git diff --check` 通过。详见 `docs/audit/2027-01-01-deep-audit.md` 第六节。
- 提交 `ae116bc41` 已三端推送并部署，服务器 `/opt/harbor` HEAD `ae116bc`，`harbor.service` active，线上 `/health` 200、首页 200。

## 第十四轮 协作与调度状态竞态深查（2027-01-01）

- 修复分发矩阵创建竞态：矩阵读取、平台去重、子稿创建与写回统一进入互斥区，避免并发创建重复子稿/孤儿稿件。
- 批量发布运行状态/取消标记读改写统一加锁，避免完成状态与取消请求互相覆盖。
- 每日自动发布日期参数收紧为严格 `YYYY-MM-DD` 校验，阻断路径穿越与非法日期。
- 新增 4 个回归测试；发布域全量 **149 passed**；`ruff check`、`py_compile`、`git diff --check` 通过。详见 `docs/audit/2027-01-01-deep-audit.md` 第七节。
- 提交 `a645b3f13` 已三端推送并部署，服务器 `/opt/harbor` HEAD `a645b3f`，`harbor.service` active，线上 `/health` 200、首页 200。

## 第十五轮 定时发布 402 停摆修复与账号实查（2027-01-02）

- 排查出 2026-12-31 13:10 后定时任务全败：默认模型 `xingji-deepseek-dl` 被 Astra 返回 402（密钥无权访问该模型），且中间件将 402 归为 `generic` 导致 fallback 链未触发。
- 修复 `_classify_error`：HTTP 402 归为 `quota` 并允许 fallback；新增回归测试，`test_llm_error_handling_middleware.py` **369 passed**。提交 `fea410c` 三端推送并部署。
- 服务器默认模型切到实测可用的 `xingji-free-deepseek`，重排 fallback 与 `HARBOR_PUBLISHING_MODELS`；重启后默认模型直调成功，只读周报任务真实 run `0a91c5ec-856c-4e92-bfc4-da0d6f5818e3` success、`last_error=null`。
- 公开页实查：博客园/CSDN 最新更新停在 12-30，掘金停在 12-31；1 月 1 日、1 月 2 日无新文。已记录误报与文章内容瑕疵，详见 `docs/audit/2027-01-02-model-402-outage.md`。
