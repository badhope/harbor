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
2. **发布状态机显式化**：在发布记录/运营页统一 `draft → scheduled → queued → publishing → published/reviewing → verified / failed` 的语义；保留现有公开 API 字段兼容，只补内部枚举与展示。
3. **错误历史**：为同一草稿/平台的失败保留最近 N 条结构化错误摘要（时间、类型、短消息），不覆盖旧记录；运营页可看高频失败类型。
4. **结果未知确认流**：对 `transient`/`unknown` 且已提交但未回读的发布记录，重试前强提示先复检；`daily` 定时任务里避免把未知结果当作可安全重发。

## P2（待做）

- 按平台并发限制/速率感知的发布队列（参考 Postiz 的 provider 级并发与 rate-limit release，但保持轻量）。
- 发布后 24h/72h 自动流量回访和标题候选评分。
- 审批/协作流程与发布批次状态联动（现有协作审核与分发矩阵可继续整合）。

## 已落地（第二轮 P1，2026-12-30）

- 发布记录与分发条目展示 `error_label / error_hint`，前端类型与 API 已同步；发布记录接口已返回分类字段。
- 批量分发发布对 `verification_failed`、已有 post_id 的未知失败自动跳过并提示先复检，避免把未知结果当安全重发。
- 测试：发布路由 33 passed；前端 tsc/ESLint 通过。
