# Mixpost 逐文件对照笔记

- 仓库：`inovector/mixpost`，commit `f045f78`，AGPL-3.0（Lite 版；只学设计，不拷代码）
- 形态：Laravel + Vue/Inertia，自托管多平台社媒排期；Lite 支持日历、媒体库、标签、账号、基础分析、5 个开放平台；Pro 另有审批/团队/队列/API/MCP。

## 核心文件

| 参考文件 | 行数 | 做了什么 | Harbor 对照 |
| --- | --- | --- | --- |
| `src/Models/Post.php` | 209 | 一条 `Post` 通过 `accounts()` 多对多关联多个账号，pivot 保存 `provider_post_id / errors / data`（含 `publish_state`）；`status`（DRAFT/SCHEDULED/PUBLISHED/FAILED）与 `schedule_status`（PENDING/PROCESSING/PROCESSED）分离；`versions()`、`tags()`；`isPublishedOn(account)` 防重复投递，`resetPublishResults()` 清空上次结果 | Harbor 是“每个平台一个 draft/publication 文件”，通过 `distribution` 子稿矩阵关联；缺一条逻辑内容聚合多平台投递结果和每平台 `publish_state` |
| `src/Actions/PublishPost.php` | 40 | 发布前 `isScheduleProcessing()` 防重入；`resetPublishResults` + `setScheduleProcessing`；按账号派发 `AccountPublishPostJob` 批次，`allowFailures` 收集每账号错误后统一置 published/failed | Harbor 发布接口按单稿单平台发布，有重复发布锁；`distribution` 没有批量发布/批次聚合状态 |
| `src/Jobs/AccountPublishPostJob.php` | 107 | 每个账号独立 job：取消/历史/已发布/账号停用/未授权检查；rate limit 到期 `release($retryAfter)`；pending 释放重试；错误写回 pivot；`failed()` 兜底记录意外中断 | Harbor 有单稿发布失败记录和重试按钮，但无账号级 rate-limit 暂停与 pending 中间态；任务重跑需人工确认 |
| `src/Commands/RunScheduledPosts.php` | 35 | 拉取 `status=SCHEDULED && schedule_status=PENDING && scheduled_at<=now` 的帖子逐条触发布；记录上次调度时间戳 | Harbor 用内置 scheduler cron 触发 daily 任务，用 JSON 文件记录当天状态；可借“上次运行时间/到点扫描”做月历和漏发检测 |
| `src/Models/PostVersion.php` | 43 | 每条帖子保存多平台版本；结合 README，一条内容可按平台调整后再发 | Harbor 有单稿版本历史 + 分发子稿，但子稿内容是硬拷贝，缺“同一逻辑帖子的平台版本差异”视图 |
| `src/Enums/PostStatus.php` / `PostScheduleStatus.php` | 21 | 状态与排期状态两个独立枚举 | Harbor 发布状态与 `publish_at` 分属记录字段，缺统一枚举/展示语义 |
| `README.md` | — | 明示产品能力：月/周/日日历、按天排期、一帖按平台调整、媒体库、标签筛选、系统状态与日志 | Harbor 有排期列表与自动档期卡片，缺月历视图、内容标签筛选、系统状态页 |

## 值得学

1. **逻辑帖子 vs 平台投递**：一条内容聚合多平台投递，每平台独立记录结果、错误、发布状态；比“完全独立的子稿”更利于一稿多投与失败隔离。
2. **防重入 + 防重复投递**：`isScheduleProcessing`、`isPublishedOn(account)`、结果重置，三层保护防止重复发。
3. **rate-limit 释放与 pending**：账号级限流保存 `retryAfter` 后释放回队列，不直接判死；Harbor 若加入队列可沿用此边界。
4. **日历 + 标签 + 版本**：月/周/日视图从任意日期排期；标签按活动/主题筛选；同帖可按平台保存版本。
5. **系统状态与日志可见**：把发布运行状态和错误日志放到界面，而不是只留在后台队列。

## 不照搬

- 不引入 Laravel/PHP 或队列基础设施；Harbor 保持 Python + 文件存储 + 内置 scheduler。
- 不照搬 Pro 的团队/审批/API 商业功能代码；Harbor 已有协作审核与 Webhook，按自身数据模型扩展。
- 不复制 AGPL 代码；只借数据关系、状态分离、防重入和日历/标签交互。