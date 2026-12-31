# Harbor 开源对标学习计划

> 目标：把参考项目里验证过的做法学过来，按 Harbor 自己的命名、数据模型和 Python/Next.js 架构重写；不照搬代码、不引入参考项目的技术栈，许可证不允许的只学思路。最终能力只能比参考多，不能比参考少。
>
> 本文件是唯一总计划：所有剩余缺口都登记在下面的总清单里，不再靠零散对话追问；每完成一项就更新状态、`gap.md`、`CAPABILITY-MATRIX.md` 与 `PROGRESS.md`。`[~]` 表示仅部分落地/尚未真实平台验证，不等于完成。详细审计见 [`AUDIT.md`](AUDIT.md)。2026-12-31 第三波已关闭全部剩余 `[~]`，证据见 `AUDIT.md`「第三波真实收口」。

## 参考仓库与许可证

| 代号 | 仓库 | 固定 commit | 许可证 | 允许边界 |
| --- | --- | --- | --- | --- |
| Wechatsync | `wechatsync/Wechatsync` | `f6ff0b0` | GPL-3.0 | 只借接口设计、内容预处理配置、平台适配/图片上传思路；不拷代码 |
| Postiz | `gitroomhq/postiz-app` | `98ecd96` | AGPL-3.0 | 只借状态机、错误分类、幂等/回滚、产品信息架构；不拷代码 |
| Mixpost | `inovector/mixpost` | `f045f78` | AGPL-3.0 | 只借“一条内容→多账号投递”、日历、版本/标签模型；不拷代码 |
| social-auto-upload | `dreammis/social-auto-upload` | `ea11309` | MIT | 可参考实现并重写（保留出处说明），优先按 Harbor 结构改写 |

参考仓统一放在项目目录 `../../reference/<name>/`，只读使用，不提交到 Harbor 仓库；`meta.json` 记录 commit/许可证/目录，`analysis.md` 记录逐文件对照，`gap.md` 记录 Harbor 缺口和落地状态。

## 总清单（所有待补能力，按参考项目分组）

### Wechatsync —— 平台适配与内容预处理

- [x] P0 平台 `ContentPolicy` + `preprocess_markdown`（清注释/不可信标签/空图片/空白压缩，代码围栏保护）与平台目录暴露。
- [x] P1 适配器显式能力契约 `get_drafts / update_post / delete_post / upload_content_image` 默认实现与目录 `capability_map`。
- [x] P1 统一正文图片上传管道：通用管道与 MetaWeblog/CSDN/掘金上传实现已落地；远程图片下载转存与 SSRF 防护已补，CSDN/掘金本地图 + 远程图均已用线上真实会话小样本验证成功（2026-12-30）。
- [x] P1 平台预处理差异：列表规范化、表格转文本开关、懒加载/`data-src` 图片修复、外链剥离开关。
- [x] P1 CSDN 草稿直连保存快速路径：`csdn_fast_draft` 开关（默认关闭）与失败回退已实现；已用线上真实 CSDN 会话创建临时快速草稿、回读标题/正文并清理，拆分后的 `csdn/publish.py` 也已复验通过。
- [x] P2 统一 `Article` 模型已接入分发创建与映射接口；写稿台能力标签已完成；跨平台草稿批量操作新增前端多选弹窗（预检/发布/删除、严格检查、二次确认、逐条结果），后端预检合并内容画像 errors/warnings，发布也前置阻断画像错误。

### Postiz —— 发布状态机、错误分类与幂等

- [x] P0 7 类发布错误分类、发布记录/分发条目错误类型与处置建议展示。
- [x] P1 `status_stage` 状态阶段、`error_history`（最多 10 条）、核验失败追加历史、单稿未知结果未带 `force=true` 返回 409 提示先复检。
- [x] P1 错误历史运营聚合：运营接口新增 `error_stats`（失败类型计数、提示与最近失败记录），运营页展示失败类型分布。
- [x] P1 `daily` 定时发布复用未知结果保护（同平台当天存在待复检/未知 post_id 结果时跳过自动重发），并写入错误分类、错误历史与结果快照。
- [x] P2 平台并发改为文件锁（`fcntl.flock`）+ 共享状态文件的跨进程并发槽，失败退避（429 拦截、force 可强制）跨进程持久化并清理死进程/超时槽位；每日自动任务仍写入 24h/72h 去重回访快照；审核状态阻断单稿/分发/批量草稿与 daily 自动发布；标题评分改为「流量词 + 历史相似文章表现 + 结构分」可解释评分，流量匹配覆盖 insights 全部文章桶；多进程互斥与退避持久化有子进程测试。

### Mixpost —— 一条内容多平台投递与日历

- [x] P1 分发矩阵批量发布（显式确认、逐平台预检/落库/Webhook、已发布与待复检跳过、幂等）与协作弹窗按钮。
- [x] P1 发布月历（排期草稿 + 发布记录）与运营页月历面板。
- [x] P1 系统状态概览（已回读/待复检/失败发布/失败任务/最近运行）。
- [x] P1 草稿标签/活动筛选：草稿列表接口支持 `tag` / `q` / `platform` 过滤；写稿台草稿选择器增加标题/标签关键词筛选。
- [x] P1 账号级限流/暂停状态（基础版）：`account_state.py` 记录 `paused_until`/原因，限流失败自动暂停 30 分钟，发布前检查返回 429（`force=true` 可强制尝试），批量发布跳过并提示，账号接口返回 `paused`/`health_status`，账号卡显示暂停提示。
- [x] P1 月历叠加每日定时档期（自动任务 next_run 事件，天蓝色标签）与按平台筛选。
- [x] P2 定时发布同平台时间窗冲突提醒（预检同平台 ±1 小时已有排期时给出 warning）。
- [x] P2 分发版本对比与协作弹窗差异提示已完成；批量仅重试失败可用；批次运行记录持久化（`.run.json` + `GET /drafts/{id}/distribution/run`，取消会写入标记与状态）；媒体库前端已接入文件夹筛选/编辑与收藏切换（同步批次仍只在单进程内取消）。

### social-auto-upload —— 会话身份、隔离、快照与拆分

- [x] P1 会话身份指纹 `session.identity.json`（0600）与 CSDN/掘金 `check_account` 串号提示。
- [x] P1 发布结果结构化快照 `publishing/results/<id>.json`（0600，只读复检字段）。
- [x] P1 多账号会话隔离：`accounts/<alias>.json` 与 `use_account_alias` 上下文；`platform_settings.account_alias` 接入发布/批量发布/复检并写记录；`GET /accounts?alias=` 检查指定别名；新增 `PUT/DELETE /platforms/{id}/session` 会话导入删除接口，账号卡支持导入 JSON 会话，CSDN/掘金写稿台支持账号别名字段。
- [x] P1 结果快照读取接口 `GET /publications/{id}/snapshot`（只读，校验归属）与发布记录“结果快照”入口。
- [x] P2 适配器完成包级拆分：`adapters/csdn/`、`adapters/juejin/` 按 `session/options/content_editor/publish/verify/remote` 拆包并统一 Mixin 命名；`tool_groups` 对应真实可执行 `harbor-publish` CLI（`registry.tool_groups()` 返回实际命令）并注册只读智能体工具 `publishing_platform`；账号健康巡检新增页面结构签名基线、漂移告警与人工确认接口/按钮。

## 分阶段路线与验收方式

1. 每项改动先写测试，再改代码；独立 commit，三端（GitHub/Gitee/GitCode）推送。
2. 涉及真实发布的改动必须经过线上回读；纯基础设施改动跑发布域测试与线上健康检查。
3. 每轮更新 `PROGRESS.md`、对应 `gap.md`、`CAPABILITY-MATRIX.md`；界面改动必须线上真实浏览器截图验收。
4. 不把“看了文档”写成“已落地”；剩余项保持未勾选，直到代码、测试、线上验证齐全。

## 代码治理与模块化（2026-12-31 第四波）

- [x] 后端发布路由按域拆为 `app/gateway/routers/publishing/` 包（`schemas` / `common` / `platforms` / `assist` / `operations` / `distribution` / `templates` / `drafts` / `media` / `publications`），拆分前后 65 个唯一端点方法+路径完全一致，顺手移除 `POST /drafts` 重复装饰器；保留 `publishing.router`、`publishing._get_adapter_or_404`、`publishing.MAX_MEDIA_BYTES`、`publishing.automation_images`、`publishing.cnblogs` 兼容属性。
- [x] 日常发布选题/长度规则/标签表数据拆到 `app/publishing/daily_topics.py`，`daily.py` 保留原导出名，测试 monkeypatch 点不变。
- [x] 前端稿编辑器拆出 `draft-editor-model.ts`（状态类型与转换）、`draft-editor-fields.tsx`（字段与开关控件）、`draft-platform-settings.tsx`（CNBlogs/CSDN/掘金/MetaWeblog 平台设置面板）；运营中心拆出 `operations-cards.tsx`（状态/流量/互动/自动化卡片）。
- [x] 陈旧内容清理：根 README 改为当前已落地的内容发布能力（移除“正在从旧 Harbor 迁移”表述）；`docs/guide/publishing.md` 更新为六页签并补充批量操作、远端草稿、结构健康、CLI/工具与代码结构说明。
- [x] 旧代码复核：全仓扫描发布域未被引用模块与候选未引用函数，候选均有真实调用点（含同文件调用/测试调用），未删除仍被使用的代码；无未引用发布模块。
- [x] 验证：发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → `133 passed`；`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过；代码提交 `be1b72802`、`2fd7fbfb7`、`a648f2282`、`a5beefb59`（提交删除被拆包取代的 2722 行旧 `publishing.py` 并确认线上已移除；线上浏览器验收发现并修复工作台六页签在桌面侧栏展开时文字截断，收紧图标/间距/字号）。



## 性能、分页与无障碍优化（2026-12-31 第五波）

- [x] 发布记录接口增加 `offset` 与 `total/limit/offset` 响应字段，存储层提供 `list_publications_page` 与 `list_all_publications`；前端发布记录页改为无限分页、显示已加载/总数并提供“加载更早的发布记录”，页签计数使用真实总数；运营系统状态不再按 500 条截断。
- [x] 工作台首屏性能：`publishing-overview.tsx` 拆出 `publishing-flow.tsx`；稿编辑器、账号卡、发布记录、互动收件箱、运营复盘、概览、AI 写作弹窗与全部业务弹窗改为 `next/dynamic` 按需懒加载，仅激活页签/打开弹窗时挂载。
- [x] 页签无障碍：补齐 `role=tabpanel`、`aria-controls`、`aria-labelledby`、roving `tabIndex` 与方向键/Home/End 切换。
- [x] 资源与旧逻辑清理：发布互斥锁改为弱引用字典自动回收；媒体库三连排序合并为一次排序；四个参考项目 `gap.md` 的陈旧“待做/未做”表述改为真实收口状态。
- [x] 验证：后端 `135 passed`、`ruff check` 通过；前端 `tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过；发布页初始块 1771.5 KB → 1602.5 KB（-169 KB，约 -9.5%），线上 API/浏览器真实复验通过。详见 `docs/audit/2026-12-31-performance-pagination.md`。
