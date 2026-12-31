# social-auto-upload → Harbor 差距与落地

## 已评估，本轮未动代码

Harbor 目前每个平台单会话且 `browser_support` 被所有适配器共用，账号身份绑定和多账号隔离会牵动会话文件、账号接口、前端账号卡与所有适配器，放入 P1 独立改造并做真实登录验证。

## P1（部分完成）

1. **会话身份指纹**（已完成基础版）：新增 `session.identity.json`（0600）旁文件绑定账号；CSDN 以 `username`、掘金以 `user_id` 在 `check_account` 校验，发现变化返回 `identity_mismatch` 并标记未认证，不覆盖原绑定；测试 `test_publishing_session_identity.py`。
2. **多账号会话隔离**（已完成）：`accounts/<alias>.json` 与别名身份旁文件；`account_alias` 透传发布/批量发布/复检并写记录；`GET /accounts?alias=` 检查别名；`PUT/DELETE /platforms/{id}/session` 导入删除会话；账号卡可导入 JSON 会话，CSDN/掘金写稿台有账号别名字段。
3. **发布结果文件/快照**（已完成基础版+读取接口）：`results/<id>.json`（0600）发布与复检后写入；新增 `GET /publications/{id}/snapshot` 只读读取。

## P2（待做）

1. **适配器按职责拆分**：把 CSDN/掘金拆为 `session / options / content_editor / publish / verify` 子模块（包内拆分，保持 `PlatformAdapter` 公共接口不变），先拆纯函数与选择器常量，再迁移大流程。
2. **平台命令/工具分组注册**：Harbor 的 publishing 工具按平台注册元数据，统一错误/验证语义；不引入独立 CLI 作为主入口。
3. **账号健康巡检**：账号身份不一致、会话失效、平台页面结构变化分别给不同告警，不混在通用失败里。

## 已落地（第二轮 P1，2026-12-30）

- 会话身份旁文件绑定与 CSDN/掘金账号检查串号检测；保留旧会话首次检查自动补绑。
- 未做：多账号别名隔离、独立结果快照文件、适配器拆分。


## 第六轮收口（2026-12-30）

- 纯函数/常量拆分到 `csdn_api.py`、`juejin_api.py`，适配器公共接口不变；平台工具分组注册；账号健康巡检接口。完整包级 session/content_editor/publish/verify 拆分留作后续技术债（不阻塞能力覆盖）。

## 第七轮收口（2026-12-31）

- CSDN/掘金完成 session/options/content_editor/publish/verify/remote 包级拆分；`tool_groups` 绑定真实 `harbor-publish` CLI 命令并注册 `publishing_platform` 工具；账号健康检查新增页面结构签名基线与漂移告警/人工确认。

## 第八轮代码治理（2026-12-31）

- 发布域路由、日常发布数据与前端稿编辑器/运营中心完成模块化拆分，旧 README 与发布指南已更新；能力覆盖结论不变，详见 `AUDIT.md` 第四波与 `PROGRESS.md` 第八轮。

