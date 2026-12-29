# Harbor 开源对标学习计划

> 目标：把参考项目里验证过的做法学过来，按 Harbor 自己的命名、数据模型和 Python/Next.js 架构重写；不照搬代码、不引入参考项目的技术栈，许可证不允许的只学思路。最终能力只能比参考多，不能比参考少。

## 参考仓库与许可证

| 代号 | 仓库 | 固定 commit | 许可证 | 允许边界 |
| --- | --- | --- | --- | --- |
| Wechatsync | `wechatsync/Wechatsync` | `f6ff0b0` | GPL-3.0 | 只借接口设计、内容预处理配置、平台适配/图片上传思路；不拷代码 |
| Postiz | `gitroomhq/postiz-app` | `98ecd96` | AGPL-3.0 | 只借状态机、错误分类、幂等/回滚、产品信息架构；不拷代码 |
| Mixpost | `inovector/mixpost` | `f045f78` | AGPL-3.0 | 只借“一条内容→多账号投递”、日历、版本/标签模型；不拷代码 |
| social-auto-upload | `dreammis/social-auto-upload` | `ea11309` | MIT | 可参考实现并重写（保留出处说明），优先按 Harbor 结构改写 |

参考仓统一放在项目目录 `../../reference/<name>/`，只读使用，不提交到 Harbor 仓库；`meta.json` 记录 commit/许可证/目录，`analysis.md` 记录逐文件对照，`gap.md` 记录 Harbor 缺口和落地状态。

## 分阶段路线

### 阶段 0：基线与计划（已完成）
- 完成 4 个参考仓浅克隆、commit/许可证登记。
- 输出逐文件对照文档与 P0/P1/P2 差距表。
- 在 `PROGRESS.md` 维护每轮落地项、测试、提交和未完成项。

### 阶段 1：Wechatsync —— 平台适配与内容预处理
- 学 `PlatformAdapter` / `AdapterRegistry` / `PreprocessConfig` / `CodeAdapter.processImages` 的职责拆分。
- 本轮 P0：落地 Harbor 的平台内容预处理策略（`content_policy.py`），统一清理 HTML 注释、iframe/script/style、空图片、行尾空白与多余空行，代码围栏原样保留；平台目录暴露 `content_policy`。
- 本轮已完成：平台 `ContentPolicy` 预处理与目录暴露。
- 后续 P1：正文图片统一上传接口（进度、跳过已托管域名、失败回退原 URL、封面/正文分离）；适配器 `get_drafts/update/delete` 可选能力统一成显式契约；Markdown 草稿快速保存路径（API 优先，UI 兜底）评估。
- 后续 P2：平台预处理差异（表格转文本、列表规范化、外链保留白名单）；多平台同一 Article 模型。

### 阶段 2：Postiz —— 发布状态机、错误分类与幂等
- 学 `Post.state`（QUEUE/PUBLISHED/ERROR）、`Errors` 留档、`SocialAbstract.handleErrors` 的错误类型分类，以及发布工作流“结果未知不得自动重试、标记 unconfirmed”的边界。
- 本轮 P0：落地 `error_kinds.py`，把发布失败/回读失败归为 `auth / captcha / rate_limit / validation / review / transient / unknown`，发布记录接口返回 `error_kind / error_label / error_hint / error_retryable`，旧记录读取时动态分类。
- 本轮已完成：发布错误分类、发布记录/分发条目错误类型与建议展示。
- 后续 P1：失败重试前“结果未知”单稿确认；草稿/发布/审核中/待回读状态统一成可枚举状态机；错误历史。
- 后续 P2：发布批次/队列、按平台并发限制、24h/72h 流量回访。

### 阶段 3：Mixpost —— 一条内容多平台投递与日历
- 学一条逻辑帖子关联多个账号投递、独立 `provider_post_id/errors/publish_state`、`PostStatus` 与 `PostScheduleStatus` 分离、日历/标签/版本。
- 本轮已完成：分发矩阵批量发布接口与协作弹窗按钮（逐平台独立预检/落库/幂等，已发布或待复检自动跳过）；发布月历接口 `GET /api/publishing/calendar?month=YYYY-MM` 与运营页月历面板（合并排期草稿与发布记录）。
- 后续 P1：账号级限流状态、草稿标签/活动筛选、月历加入每日定时档期过滤/跳转、系统状态区块。
- 后续 P2：草稿标签/活动筛选、平台版本快照对比、账号级限流 `release/retry-after` 状态。

### 阶段 4：social-auto-upload —— 会话身份绑定与适配器拆分
- 学 `session.py` 的账号身份绑定（storage_state 旁记录账号名/头像，校验时发现串号直接报错）、`verification.py` 的只读核验、`article.py/publication.py/schedule.py/constants.py` 的按职责拆分。
- 本轮已完成：会话身份旁文件 `session.identity.json` 绑定平台账号，CSDN/掘金 `check_account` 校验并返回 `identity_mismatch`。
- 后续 P1：多账号别名隔离与 `account_alias` 发布参数；发布失败保存结构化结果快照文件（URL/标题/账号）。
- 后续 P2：把超大适配器文件按 `session / content / options / publish / verify` 拆分；评估独立 CLI 入口复用现有工具层。

## 验收方式

1. 每个参考项目先写 `analysis.md`（逐文件对照）和 `gap.md`（缺口→动作→状态），再改 Harbor 代码。
2. 每项改动先写测试，再改代码；独立 commit，三端推送。
3. 涉及真实发布的改动必须经过线上回读；纯基础设施改动跑发布域测试与线上健康检查。
4. 每轮更新 `PROGRESS.md`，未完成项明确留下阶段标签，不把“看了文档”写成“已落地”。