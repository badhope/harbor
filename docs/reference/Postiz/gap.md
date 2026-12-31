# Postiz → Harbor 差距与落地

## 已落地（P0）

### P0-1 发布错误结构化分类（`error_kinds.py`）

- **参考点**：`SocialAbstract.handleErrors` 四类错误 + 工作流对“结果未知”的保护边界。
- **Harbor 原状**：`publication.error` 只有一段字符串，前端/运营页无法一眼区分登录失效、验证码、审核中、校验失败、临时故障。
- **落地**：
  - 新增 `backend/app/publishing/error_kinds.py`：7 类 `auth / captcha / rate_limit / validation / review / transient / unknown`，每类带中文标签、处置提示、`retryable` 标记；
  - `classify_publish_error(error, status)` 支持旧记录读取时动态分类；`classify_record_error(record)` 优先使用已存 `error_kind`；
  - 发布记录落库时写入 `error_kind`，`PublicationResponse` 增加 `error_kind / error_label / error_hint / error_retryable` 字段；旧数据无需迁移；
  - 测试：`tests/test_publishing_error_kinds.py`，发布域回归 66 passed。
- **状态**：已做完（2026-12-30）。

## P1（部分完成）

1. **发布记录展示错误类型与建议**（已完成）：前端 `publication-history.tsx` 显示错误类型标签与处置建议，`collab-dialog.tsx` 分发列表显示错误分类提示；中英文 i18n 已补。
2. **发布状态机显式化**（已完成基础版）：新增 `status_machine.publication_stage`，发布记录返回 `status_stage`（draft / published / verified / reviewing / failed，未知 post_id 失败归 reviewing），保留原状态字段兼容。
3. **错误历史**（已完成记录层+运营聚合）：发布记录 `error_history`；前端展示历史失败次数；运营接口 `error_stats` 聚合失败类型并在运营页展示。
4. **结果未知确认流**（已完成单稿入口+批量+daily）：单稿未带 `force=true` 409；批量自动跳过；`daily` 当天存在待复检/未知 post_id 结果时跳过自动重发。

## P2（待做）

- 按平台并发限制/速率感知的发布队列（参考 Postiz 的 provider 级并发与 rate-limit release，但保持轻量）。
- 发布后 24h/72h 自动流量回访和标题候选评分。
- 审批/协作流程与发布批次状态联动（现有协作审核与分发矩阵可继续整合）。

## 已落地（第二轮 P1，2026-12-30）

- 发布记录与分发条目展示 `error_label / error_hint`，前端类型与 API 已同步；发布记录接口已返回分类字段。
- 批量分发发布对 `verification_failed`、已有 post_id 的未知失败自动跳过并提示先复检，避免把未知结果当安全重发。
- 测试：发布路由 33 passed；前端 tsc/ESLint 通过。


## 第六轮收口（2026-12-30）

- 平台级并发信号量队列；24h/72h 回访窗口与标题候选评分接口；审核状态阻断单稿/分发/批量发布（force 可覆盖）。

## 第七轮收口（2026-12-31）

- 并发槽位与失败退避改为文件锁共享状态，支持跨进程/多 worker；标题评分改为流量词+历史相似文章表现+结构分并给出解释；流量匹配覆盖全部 insights 文章桶；daily 自动发布接入审核阻断。

## 第八轮代码治理（2026-12-31）

- 发布域路由、日常发布数据与前端稿编辑器/运营中心完成模块化拆分，旧 README 与发布指南已更新；能力覆盖结论不变，详见 `AUDIT.md` 第四波与 `PROGRESS.md` 第八轮。

