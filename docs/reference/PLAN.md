# Harbor 开源对标学习计划

> 目标：把参考项目里验证过的做法学过来，按 Harbor 自己的命名、数据模型和 Python/Next.js 架构重写；不照搬代码、不引入参考项目的技术栈，许可证不允许的只学思路。最终能力只能比参考多，不能比参考少。
>
> 本文件是唯一总计划：所有剩余缺口都登记在下面的总清单里，不再靠零散对话追问；每完成一项就更新状态、`gap.md`、`CAPABILITY-MATRIX.md` 与 `PROGRESS.md`。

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
- [x] P1 统一正文图片上传管道：通用 `content_images.process_content_images`（跳过平台域名、失败回退原 URL、上传摘要）；MetaWeblog `newMediaObject`、CSDN 签名直传、掘金 ImageX（AWS4 签名）均实现真实上传并接入发布流程。
- [x] P1 平台预处理差异：列表规范化、表格转文本开关、懒加载/`data-src` 图片修复、外链剥离开关。
- [x] P1 CSDN 草稿直连保存快速路径：`csdn_fast_draft` 开关（默认关闭）启用签名 API `saveArticle` 保存草稿，失败自动回退 UI 编辑器；写稿台已加开关。
- [x] P2 多平台统一 `Article` 领域模型（`article.py` + `GET /drafts/{id}/article` 映射分发矩阵）；写稿台展示平台能力目录；跨平台草稿批量预检/批量发布/批量删除 `POST /drafts/batch`（保留独立预检、幂等锁与确认门禁）。

### Postiz —— 发布状态机、错误分类与幂等

- [x] P0 7 类发布错误分类、发布记录/分发条目错误类型与处置建议展示。
- [x] P1 `status_stage` 状态阶段、`error_history`（最多 10 条）、核验失败追加历史、单稿未知结果未带 `force=true` 返回 409 提示先复检。
- [x] P1 错误历史运营聚合：运营接口新增 `error_stats`（失败类型计数、提示与最近失败记录），运营页展示失败类型分布。
- [x] P1 `daily` 定时发布复用未知结果保护（同平台当天存在待复检/未知 post_id 结果时跳过自动重发），并写入错误分类、错误历史与结果快照。
- [x] P2 平台级并发队列（`publish_queue.py` 按平台信号量，环境变量可配）；`GET /publications/{id}/revisit` 24h/72h 回访窗口与标题候选评分（基于最新流量洞察）；审核状态接入分发矩阵/批量发布/单稿发布（审核中与待修改阻断，`force=true` 可强制）。

### Mixpost —— 一条内容多平台投递与日历

- [x] P1 分发矩阵批量发布（显式确认、逐平台预检/落库/Webhook、已发布与待复检跳过、幂等）与协作弹窗按钮。
- [x] P1 发布月历（排期草稿 + 发布记录）与运营页月历面板。
- [x] P1 系统状态概览（已回读/待复检/失败发布/失败任务/最近运行）。
- [x] P1 草稿标签/活动筛选：草稿列表接口支持 `tag` / `q` / `platform` 过滤；写稿台草稿选择器增加标题/标签关键词筛选。
- [x] P1 账号级限流/暂停状态（基础版）：`account_state.py` 记录 `paused_until`/原因，限流失败自动暂停 30 分钟，发布前检查返回 429（`force=true` 可强制尝试），批量发布跳过并提示，账号接口返回 `paused`/`health_status`，账号卡显示暂停提示。
- [x] P1 月历叠加每日定时档期（自动任务 next_run 事件，天蓝色标签）与按平台筛选。
- [x] P2 定时发布同平台时间窗冲突提醒（预检同平台 ±1 小时已有排期时给出 warning）。
- [x] P2 分发版本对比 `GET /drafts/{id}/distribution/compare` 与协作弹窗差异提示；批量发布支持 `only_failed` 仅重试失败、`POST /drafts/{id}/distribution/cancel` 取消批次标记；媒体库支持 `PATCH /media/{id}` 文件夹/收藏与列表筛选。

### social-auto-upload —— 会话身份、隔离、快照与拆分

- [x] P1 会话身份指纹 `session.identity.json`（0600）与 CSDN/掘金 `check_account` 串号提示。
- [x] P1 发布结果结构化快照 `publishing/results/<id>.json`（0600，只读复检字段）。
- [x] P1 多账号会话隔离：`accounts/<alias>.json` 与 `use_account_alias` 上下文；`platform_settings.account_alias` 接入发布/批量发布/复检并写记录；`GET /accounts?alias=` 检查指定别名；新增 `PUT/DELETE /platforms/{id}/session` 会话导入删除接口，账号卡支持导入 JSON 会话，CSDN/掘金写稿台支持账号别名字段。
- [x] P1 结果快照读取接口 `GET /publications/{id}/snapshot`（只读，校验归属）与发布记录“结果快照”入口。
- [x] P2 纯函数与常量拆分（`csdn_api.py`、`juejin_api.py`，公共适配器接口不变）；平台工具分组注册（目录 `tool_groups`）；账号健康巡检 `GET /accounts/health`（`ok/needs_login/not_configured/identity_mismatch/rate_limited` 分类汇总）。

## 分阶段路线与验收方式

1. 每项改动先写测试，再改代码；独立 commit，三端（GitHub/Gitee/GitCode）推送。
2. 涉及真实发布的改动必须经过线上回读；纯基础设施改动跑发布域测试与线上健康检查。
3. 每轮更新 `PROGRESS.md`、对应 `gap.md`、`CAPABILITY-MATRIX.md`；界面改动必须线上真实浏览器截图验收。
4. 不把“看了文档”写成“已落地”；剩余项保持未勾选，直到代码、测试、线上验证齐全。
