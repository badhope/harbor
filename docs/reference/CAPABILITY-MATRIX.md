# 开源参考能力覆盖矩阵

> 判定口径：只有已经落到 Harbor 代码、有测试/接口或页面可验证的能力才算“已有”；参考项目有而 Harbor 还没做的，明确留在“Harbor 缺口”，不写成已覆盖。Harbor 原有且参考项目没有的能力单列“Harbor 超出项”。

| 参考项目 | 参考核心能力 | Harbor 现状 | 本轮补齐（已落地） | Harbor 超出项 / 后续缺口 |
| --- | --- | --- | --- | --- |
| Wechatsync | 平台适配器契约、注册表、`PreprocessConfig`、正文图片上传与处理、Markdown 草稿快速保存 | 已有适配器注册表、4 个国内平台适配器、平台选项/预检/发布/回读；缺统一内容预处理与跨平台内容模型 | 平台 `ContentPolicy` + `preprocess_markdown`（扩展列表规范化、表格转文本、懒加载修复、外链剥离开关）；平台目录暴露 `content_policy`；CSDN/掘金/博客园/MetaWeblog 与每日稿件接入；`PlatformAdapter` 增加 `get_drafts/update_post/delete_post/upload_content_image` 默认显式契约与目录 `capability_map`；通用正文图片管道与 MetaWeblog `newMediaObject` 真实上传/失败回退已落地 | 超出：发布前严格预检、失败错误分类、真实回读、每日自动发布、流量周报、媒体库/模板/AI 写作、协作审核、互动巡检、资源包。缺口：CSDN/掘金正文图片实际托管上传器、CSDN 直连保存草稿快速路径、远端草稿列表/修改/删除具体平台实现 |
| Postiz | 发布状态机、错误分类、错误记录、结果未知保护、平台级并发与回访 | 已有发布记录、同修订防重发、回读核验、运营页失败统计 | 7 类发布错误分类与前端展示；`status_machine.py` 状态阶段与 `error_history`；单稿未知结果未带 `force=true` 返回 409；核验失败追加历史；运营接口 `error_stats` 聚合失败类型与最近失败并在运营页展示；`daily` 定时发布复用未知结果保护并写入错误分类/历史/快照 | 超出：4 平台真实发布/回读、每日排期、流量复盘、AI 写稿与标题候选、协作审核、互动巡检。缺口：错误历史运营聚合视图、平台级并发限流、24h/72h 流量回访、审批/协作批次状态联动 |
| Mixpost | 一条内容多账号投递、批次状态、发布日历、标签/筛选、账号限流、系统状态 | 已有分发矩阵（根稿+子稿、独立平台设置）、发布记录、后台排期 | 分发矩阵批量发布接口与协作弹窗按钮；分发条目结构化错误；发布月历接口与运营页月历面板；运营接口新增 `system_status`（发布总数/已回读/待复检/失败发布/失败任务/最近运行），运营页新增系统状态概览卡 | 超出：内容预处理策略、错误分类、真实回读、错别字/质量预检、每日定时发布、流量周报、AI 写作、资源包、互动巡检、协作审核。本轮补齐：草稿列表 `tag/q/platform` 过滤与写稿台筛选、账号限流暂停状态（发布 429/批量跳过/账号卡提示）、月历叠加定时档期。缺口：平台版本 diff、批次取消/重试、媒体文件夹、定时发布冲突提醒 |
| social-auto-upload | 会话身份指纹、多账号会话隔离、只读核验、结构化结果、按职责拆分适配器、平台工具分组 | 已有按用户/平台隔离的会话文件、只读回读核验、发布记录（post_id/url/error/fields） | 会话身份旁文件（`session.identity.json`，0600）绑定账号并在 CSDN/掘金校验；结果快照 `results/<id>.json` 落库与复检后写入；新增 `GET /publications/{id}/snapshot` 只读读取；`browser_support` 支持 `accounts/<alias>.json` 别名会话与 `use_account_alias` 上下文，`platform_settings.account_alias` 接入发布/批量发布/复检并写入记录；`GET /accounts?alias=` 检查指定别名 | 超出：发布前预检、错误分类、内容策略、分发矩阵、每日定时、流量复盘、协作审核、媒体库。缺口：前端别名编辑/会话导入入口、大适配器按职责拆分、平台命令分组注册、快照前端入口 |

## 本轮验证记录

- 后端发布域：`pytest tests/test_publishing_*.py tests/test_netease_music.py` → 110 passed；`ruff check` 通过。
- 前端：`npx tsc --noEmit -p tsconfig.json`、改动文件 ESLint 通过；生产构建与线上接口/页面验收后更新 `PROGRESS.md`。
