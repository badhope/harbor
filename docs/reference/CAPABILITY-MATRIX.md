# 开源参考能力覆盖矩阵

> 判定口径：只有已经落到 Harbor 代码、有测试/接口或页面可验证的能力才算“已有”；参考项目有而 Harbor 还没做的，明确留在“Harbor 缺口”，不写成已覆盖。Harbor 原有且参考项目没有的能力单列“Harbor 超出项”。

| 参考项目 | 参考核心能力 | Harbor 现状 | 本轮补齐（已落地） | Harbor 超出项 / 后续缺口 |
| --- | --- | --- | --- | --- |
| Wechatsync | 平台适配器契约、注册表、`PreprocessConfig`、正文图片上传与处理、Markdown 草稿快速保存 | 已有适配器注册表、4 个国内平台适配器、平台选项/预检/发布/回读；缺统一内容预处理与跨平台内容模型 | 平台 `ContentPolicy` + `preprocess_markdown`；平台目录暴露 `content_policy`；CSDN/掘金/博客园/MetaWeblog 与每日稿件接入；`PlatformAdapter` 增加 `get_drafts/update_post/delete_post/upload_content_image` 默认显式契约与目录 `capability_map`，调用方不再靠平台名判断 | 超出：发布前严格预检、失败错误分类、真实回读、每日自动发布、流量周报、媒体库/模板/AI 写作、协作审核、互动巡检、资源包。缺口：CSDN/掘金正文图片实际托管上传、CSDN 直连保存草稿快速路径、平台预处理差异（表格/外链白名单）、远端草稿列表/修改/删除具体平台实现 |
| Postiz | 发布状态机、错误分类、错误记录、结果未知保护、平台级并发与回访 | 已有发布记录、同修订防重发、回读核验、运营页失败统计 | 7 类发布错误分类与前端展示；新增 `status_machine.py` 状态阶段（含 pending review 归并 `status_stage`）与最多 10 条的 `error_history`（连续重复去重）；单稿发布在 `verification_failed` 或已有 `post_id` 的未知失败时未带 `force=true` 直接 409 提示先复检；核验失败会追加错误历史；前端展示历史失败次数 | 超出：4 平台真实发布/回读、每日排期、流量复盘、AI 写稿与标题候选、协作审核、互动巡检。缺口：错误历史运营聚合视图、平台级并发限流、24h/72h 流量回访、审批/协作批次状态联动 |
| Mixpost | 一条内容多账号投递、批次状态、发布日历、标签/筛选、账号限流、系统状态 | 已有分发矩阵（根稿+子稿、独立平台设置）、发布记录、后台排期 | 分发矩阵批量发布接口与协作弹窗按钮；分发条目结构化错误；发布月历接口与运营页月历面板；运营接口新增 `system_status`（发布总数/已回读/待复检/失败发布/失败任务/最近运行），运营页新增系统状态概览卡 | 超出：内容预处理策略、错误分类、真实回读、错别字/质量预检、每日定时发布、流量周报、AI 写作、资源包、互动巡检、协作审核。缺口：草稿标签/活动筛选、账号级限流/暂停状态、平台版本 diff、批次取消/重试、媒体文件夹、月历定时档期叠加 |
| social-auto-upload | 会话身份指纹、多账号会话隔离、只读核验、结构化结果、按职责拆分适配器、平台工具分组 | 已有按用户/平台隔离的会话文件、只读回读核验、发布记录（post_id/url/error/fields） | 会话身份旁文件（`session.identity.json`，0600）绑定平台账号并在 CSDN/掘金 `check_account` 校验，串号返回 `identity_mismatch`；新增私有结构化结果快照 `publishing/results/<id>.json`（0600，含标题/URL/post_id/账号/错误分类/`readonly_recheck`），发布落库与复检后写入 | 超出：发布前预检、错误分类、内容策略、分发矩阵、每日定时、流量复盘、协作审核、媒体库。缺口：多账号别名隔离与 `account_alias`、大适配器按职责拆分、平台命令分组注册、账号健康巡检、快照读取接口/前端入口 |

## 本轮验证记录

- 后端发布域：`pytest tests/test_publishing_*.py tests/test_netease_music.py` → 103 passed；`ruff check` 通过。
- 前端：`npx tsc --noEmit -p tsconfig.json`、改动文件 ESLint 通过；生产构建与线上接口/页面验收后更新 `PROGRESS.md`。
