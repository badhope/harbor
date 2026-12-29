# social-auto-upload 逐文件对照笔记

- 仓库：`dreammis/social-auto-upload`，commit `ea11309`，MIT（可参考重写并注明出处）
- 形态：Python + Playwright/Patchright 多平台发布 CLI/Skill，支持视频与文章平台；强调多账号、cookie 管理和按平台拆 uploader。

## 核心文件

| 参考文件 | 行数 | 做了什么 | Harbor 对照 |
| --- | --- | --- | --- |
| `sau_cli.py` | 65 | 顶层 CLI 只负责解析 `platform` 子命令并分发到 `sau_commands/<platform>.py`；每个平台自己维护参数与执行函数 | Harbor 是 Web 工作台 + 内置工具，无独立 CLI；模块入口按平台分散在 adapters，但适配器文件很大 |
| `sau_commands/arguments.py` | 65 | 公共路径/标签/图片/时间参数解析；`resolve_account_file(platform, account_name)` 返回 `cookies/{platform}_{account_name}.json` | Harbor `browser_support.session_file(platform)` 固定 `.harbor/<platform>/session.json`，单平台单会话，不支持多账号文件 |
| `uploader/zhihu_uploader/session.py` | 95 | 登录后从页头读取账号身份（name/avatar_path），与 `storage_state` 分开存成 `.identity.json`；校验会话时要求当前页头与绑定身份一致，不一致直接报错；仅明确回到登录路径才返回失效 | Harbor `check_account` 会取账号名/头像但不绑定到会话文件；多账号误用/串号风险靠人工发现 |
| `uploader/zhihu_uploader/verification.py` | 55 | 只读打开结果文件保存的作品 URL；核对结果文件 identity 与当前账号一致、URL 域名/文章 ID 结构、页面标题；不重新上传 | Harbor 有 `verify()` 回读，但发布记录里没有保存账号身份指纹，复检时只按平台会话 |
| `uploader/zhihu_uploader/article.py` / `dayu_uploader/article.py` | 240 / 296 | 文章平台各自把 `article/content/publication/schedule/session/verification/constants` 拆分 | Harbor CSDN 适配器 ~1500 行、掘金 ~1000 行，选项/编辑/发布/验证混在一个文件 |
| `uploader/dayu_uploader/{session,publication,verification}.py` | 91 / 107 / 216 | 大鱼号把会话、发布、验证拆开；验证模块独立处理只读核对 | Harbor 可借鉴按生命周期拆子模块，减少单文件复杂度 |
| `sau_commands/article.py` 与各平台 command | 多文件 | 统一 `--account` 语义，按平台分发；部分平台支持 schedule/定时 | Harbor 定时由内置 scheduler 统一管理，不需要平台命令各自 schedule，但可借账号参数与统一结果语义 |

## 值得学

1. **账号身份绑定会话**：`storage_state` 只说明“某个登录态”，`identity` 说明“是哪个账号”；读取会话后先核对身份，防止多账号场景串号。
2. **按职责拆适配器**：`session / content / publication / schedule / verification / constants` 分层，比单文件堆 UI 选择器更易维护和逐项测试。
3. **只读验证不重发**：结果文件带 URL/identity/title，验证只读打开核对；缺 URL 要求去创作中心按标题时间核对，禁止重新上传。
4. **统一 CLI/工具分发层**：顶层只分发，平台命令各自注册参数；Harbor 的 `publishing_*` 工具/路由也可以按平台分组注册，减少大函数。
5. **明确的账号级路径**：`{platform}_{account}.json` 简单可预测；Harbor 可扩展为 `accounts/<alias>.json` 并保留默认会话兼容。

## 不照搬

- 不引入 Patchright/CLI 框架依赖；Harbor 已用 Playwright，保持现有浏览器层。
- 不照搬视频平台上传流程与第三方脚本；只借账号、会话、验证和模块拆分方式。
- 不复制 MIT 代码原样进 Harbor；按 Harbor 类型/测试/错误模型重写。