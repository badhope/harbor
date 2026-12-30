# Harbor 开源对标审计记录（2026-12-30）

结论：此前的“全部完成”标记过于乐观。逐项对照参考实现与真实代码后，确认多项是**基础版/接口版**，不是完整对标。以下按严重程度记录问题与处理。

## 已修复的实质错误

1. **Article 映射误判**：`article_mapping` 之前把 `source_draft_id` 纳入比较，导致分发子稿即使内容完全相同也被标为 `differs_from_article=true`。已改为只比较内容字段并补测试。
2. **分发批量发布漏审核根稿**：之前只检查子稿 `review_status`，根稿处于 `submitted/changes_requested` 时子稿仍可能发布。已加入根稿审核阻断。
3. **跨平台草稿批量发布漏审核与 Webhook**：之前批量发布不检查稿件审核状态，且 `background_tasks=None` 导致不触发 Webhook。已补审核阻断并传入 BackgroundTasks。

## 仍不完整/未达标项（计划已改回 `[~]`）

| 编号 | 参考项目 | 问题 | 证据/现状 | 影响 |
| --- | --- | --- | --- | --- |
| A1 | social-auto-upload | 大适配器未按职责拆分 | `csdn.py` 约 1648 行、`juejin.py` 约 1065 行；只拆出 `csdn_api.py`/`juejin_api.py` 签名上传纯函数 | 维护成本高，不是参考项目的 session/options/content_editor/publish/verify 结构 |
| A2 | Wechatsync | 正文图片只上传本地图片 | 发布流程 `uploader` 对 `http(s)` 返回原链接，不下载转存；CSDN/掘金上传仅 Mock 单测，未真实平台验证 | 远程图片不会进平台图床 |
| A3 | Wechatsync | CSDN 快速草稿未小样本实测 | `saveArticle` 签名请求仅 Mock 测试，payload 字段（tags/categories 等）可能与真实接口有差异；默认关闭 | 不能宣称真实可用 |
| A4 | Postiz | 并发队列/失败退避名不副实 | `publish_queue.py` 只有进程内 asyncio 信号量；失败退避只通过限流暂停 30 分钟，不是通用退避 | 多 worker/多实例不共享，瞬时失败没有统一退避策略 |
| A5 | Postiz | 24h/72h 回访不完整 | 只有按需 GET 接口，没有定时触发任务与发布后 24/72 小时快照；流量只匹配最新 insights 的 top/low 文章，标题评分是关键词启发式 | 不是自动回访闭环 |
| A6 | Mixpost | 批次取消只有文件标记 | 同步循环在每项前检查 `.cancel` 文件，无批次作业表/状态/取消结果持久化；跨进程不可靠 | 只适合单进程轻量使用 |
| A7 | Mixpost | 媒体文件夹/收藏无 UI | 只有 `PATCH /media/{id}` 与列表筛选参数，媒体库弹窗未接入 | 用户无法从页面使用 |
| A8 | Wechatsync | 跨平台草稿批量操作无前端入口 | 只有 `POST /drafts/batch` API；预检未合并内容画像检查 | 能力只在 API 层 |
| A9 | social-auto-upload | 工具分组只是元数据 | `registry.tool_groups()` 生成字符串列表，没有按平台注册实际工具/CLI 命令组 | 不是真正的工具注册体系 |
| A10 | social-auto-upload | 账号健康巡检不完整 | `GET /accounts/health` 只分类登录态/配置/身份/限流；没有页面结构变化检测 | 覆盖不足 |
| A11 | Wechatsync | 远端草稿能力只有契约 | `get_drafts/update_post/delete_post` 默认抛 `PlatformError`，四个适配器均未实现 | 不能真正管理远端草稿 |
| A12 | Wechatsync | 表格转文本策略没有平台启用 | `convert_tables_to_text` 字段与测试存在，但所有平台 policy 都是 False，实际发布不会触发 | 只是可用开关，不是已覆盖差异 |

## 已真实验证的部分

- 发布域单元/路由测试 119+ passed、线上健康检查 200、平台目录 `capability_map`/`tool_groups`、运营 `error_stats`/`system_status`、月历事件、Article 投影、分发对比、回访接口、账号健康接口均有实际响应或浏览器截图验证。
- 真实发布相关能力（CSDN/掘金图片上传、CSDN 快速草稿）尚未在生产发布流程中真实使用，必须做小样本实测后才能勾回 `[x]`。


## 继续修复（2026-12-30 晚第二波）

### 已关闭

- **A2 正文远程图片转存**：CSDN/掘金正文图片支持下载远程图片并上传，带 SSRF 校验；2026-12-30 用线上真实会话对 CSDN、掘金分别验证了本地 PNG 上传和远程 `https://httpbin.org/image/png` 转存，均成功返回平台图片 URL。真实测试还发现并修复了两个 Mock 测不出来的 bug：
  - CSDN 签名请求必须传 `imageTemplate="standard"`，且 OBS 表单要带签名返回的全部 `customParam`（含 `x:watermark` / `x:templateName`），否则 OBS 返回空响应无法解析。
  - 掘金 TOS 的 `Content-CRC32` 必须是 8 位十六进制字符串，原来传十进制导致 `4007 mismatch checksum`。
- **A4 失败退避**：`publish_queue` 增加按平台指数退避（30s 起、封顶 30 分钟），单稿与两种批量发布都接入 429/跳过；成功发布清零，失败类型为限流/瞬时错误时记录。仍是进程内状态，无跨进程队列。
- **A5 24h/72h 回访**：每日发布任务前会自动运行 `run_due_revisits`，按发布龄写入 24h/72h 去重回访快照，并保留历史 `revisits/<publication>.json`；标题评分仍是关键词启发式。
- **A6 批次运行状态**：新增 `.run.json` 运行记录（run_id、状态、计数、取消标记、起止时间）和 `GET /drafts/{id}/distribution/run`；取消同步更新运行记录。仍是同步执行。
- **A7 媒体库 UI**：媒体弹窗接入只看收藏、按文件夹筛选、单图文件夹编辑与收藏切换。
- **A11 部分**：MetaWeblog 适配器实现 `get_drafts / update_post / delete_post` 真实 XML-RPC 调用并补单测；CSDN/掘金/博客园的远端草稿方法仍只有契约。

### 仍未关闭

- **A1 适配器包级拆分**：`csdn.py`/`juejin.py` 主体仍是大类，只拆了签名上传纯函数；未完成 session/options/content_editor/publish/verify 拆包。
- **A3 CSDN 快速草稿真实接口**：仍只有 Mock 测试，未用真实 CSDN 账号创建草稿验证（默认关闭，失败回退编辑器）。
- **A8 跨平台草稿批量前端 UI**：仍只有后端 `POST /drafts/batch`，没有多选操作入口；预检未合并内容画像。
- **A9 工具分组实际注册**：`tool_groups` 仍是目录元数据，不是实际工具/命令注册。
- **A10 账号健康页面结构告警**：仍无页面结构变化检测。
- **A11 其他平台**：CSDN/掘金/博客园未实现远端草稿列表/更新/删除。
- **A12 表格转文本默认策略**：平台 policy 仍未启用 `convert_tables_to_text`。
