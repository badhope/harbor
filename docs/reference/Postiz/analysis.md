# Postiz 逐文件对照笔记

- 仓库：`gitroomhq/postiz-app`，commit `98ecd96`，AGPL-3.0（只学设计，不拷代码）
- 形态：Next.js 前端 + NestJS 后端 + Prisma/PostgreSQL + Redis + Temporal 编排；一文多平台排期/发布/分析/协作。

## 核心文件

| 参考文件 | 行数 | 做了什么 | Harbor 对照 |
| --- | --- | --- | --- |
| `libraries/nestjs-libraries/src/database/prisma/schema.prisma` | 1952 | `Post` 模型：`state`（QUEUE/PUBLISHED/ERROR）、`publishDate`、`group/batchId`、`parentPostId`、`settings`、`error`、`childrenPost`；独立 `Errors` 表按 post+platform 记录错误 body；`Integration` 管账号；`AutomationRunStatus` | Harbor 用 JSON 文件存 `draft` 和 `publication`；失败只有字符串 `error`，无分类、无独立错误历史；`distribution` 用子稿表示平台分发 |
| `libraries/nestjs-libraries/src/integrations/social.abstract.ts` | 797 | `handleErrors(body,status)` 返回 `refresh-token / bad-body / retry / disconnect` 四类；`checkValidity` 发前媒体校验；`checkPostStatus/finalizePost` 把“平台返回 pending”拆成只读轮询+最终提交 | Harbor 适配器 `publish/verify` 已有回读与严格预检，但错误无类型，重试决策只能看字符串；无 pending 中间态 |
| `apps/orchestrator/src/workflows/post-workflows/post.workflow.v1.1.3.ts` | 754 | 等到 `publishDate` 才执行；活动心跳防 worker 消失；不可逆的 publish 动作不做 SDK 级自动重试；超时/无法确认时 `markUnconfirmed` 让用户核对，绝不自动重发 | Harbor 有“发布一次不自动重试”和回读复验，但失败记录没有“结果未知/需人工核对”状态与错误分类处理建议；`daily` 有状态 JSON 去重 |
| `libraries/nestjs-libraries/src/database/prisma/posts/posts.repository.ts` | 1619 | 帖子/状态/队列查询，状态迁移围绕 `State`；统计按平台/时间聚合 | Harbor `store.py` 用文件 CRUD + `operations.py` 聚合；缺少统一状态机枚举与错误历史 |
| `libs/.../integrations/social/*.provider.ts` 各平台实现 | 多文件 | 每个 provider 继承 `SocialAbstract`，声明 `identifier`、错误分类、媒体校验、发布/评论/状态查询 | Harbor 4 个适配器在单文件里同时处理选项/发布/验证，缺少平台错误分类覆写点 |
| 前端 `apps/frontend` | 大 | 发帖编辑器、日历/队列、分析、审批/团队、渠道账号；同一条内容可按平台覆盖 | Harbor 写稿台/运营复盘/协作分发已有核心；缺月历视图、错误分类展示、发布批次状态 |

## 值得学

1. **错误分类驱动重试边界**：`refresh-token / bad-body / retry / disconnect` 对应“重新登录 / 改稿 / 可重试 / 断开账号”，重试决策不靠人工猜错误字符串。
2. **结果未知不自动重试**：不可逆发布动作超时后标记 unconfirmed，先查公开页再决定；这与 Harbor“发布一次、回读验收”原则一致，但 Harbor 可以把它显式化。
3. **状态机分层**：`Post.state`（内容是否进入发布流程）与 `schedule_status`（是否到点处理）分离；Harbor 目前发布记录状态 `verified/published/verification_failed/failed` 与排期是不同字段，可映射并统一。
4. **错误留档**：错误按平台/帖子单独保存 body，而不是覆盖成一条字符串；Harbor 可保留最近错误历史并在运营页展示。
5. **产品信息架构**：渠道账号、发帖编辑器、日历、分析、审批/团队、API/MCP 入口分离，避免工作台单页堆叠（Harbor 已按页签收敛，可继续对照）。

## 不照搬

- 不引入 Temporal/Redis/Prisma 重架构；Harbor 保持 Python 文件存储 + 内置 scheduler，轻量优先。
- 不照搬 OAuth 平台接入与海外 provider；Harbor 面向国内内容平台。
- 不复制 AGPL 代码；只把错误分类、状态机、确认流和 UI 结构映射到 Harbor 自己的实现。