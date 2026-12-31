# 开源参考能力覆盖矩阵

> 审计纠正（2026-12-30）：未通过真实平台验证或只有基础接口的项不等于完成，详见 `AUDIT.md`。
>
> 判定口径：只有已经落到 Harbor 代码、有测试/接口或页面可验证的能力才算“已有”；参考项目有而 Harbor 还没做的，明确留在“Harbor 缺口”，不写成已覆盖。Harbor 原有且参考项目没有的能力单列“Harbor 超出项”。

| 参考项目 | 参考核心能力 | Harbor 现状 | 本轮补齐（已落地） | Harbor 超出项 / 后续缺口 |
| --- | --- | --- | --- | --- |
| Wechatsync | 平台适配器契约、注册表、`PreprocessConfig`、正文图片上传与处理、Markdown 草稿快速保存 | 已有适配器注册表、4 个国内平台适配器、平台选项/预检/发布/回读；缺统一内容预处理与跨平台内容模型 | 平台 `ContentPolicy` + `preprocess_markdown`（扩展列表规范化、表格转文本、懒加载修复、外链剥离开关）；平台目录暴露 `content_policy`；CSDN/掘金/博客园/MetaWeblog 与每日稿件接入；`PlatformAdapter` 增加 `get_drafts/update_post/delete_post/upload_content_image` 默认显式契约与目录 `capability_map`；通用正文图片管道与 MetaWeblog/CSDN/掘金真实上传/失败回退已落地；CSDN 快速草稿 API（默认关闭可开关，失败回退编辑器） | 超出：发布前严格预检、失败错误分类、真实回读、每日自动发布、流量周报、媒体库/模板/AI 写作、协作审核、互动巡检、资源包。本轮补齐：统一 Article 模型与分发映射接口、写稿台平台能力标签、跨平台草稿批量预检/发布/删除。本轮补齐：四个适配器远端草稿列表/更新/删除与账号卡弹窗（CSDN/掘金/博客园真实会话验证，MetaWeblog XML-RPC 测试覆盖）；适配器包级拆分、批量操作弹窗、MetaWeblog 表格转文本 |
| Postiz | 发布状态机、错误分类、错误记录、结果未知保护、平台级并发与回访 | 已有发布记录、同修订防重发、回读核验、运营页失败统计 | 7 类发布错误分类与前端展示；`status_machine.py` 状态阶段与 `error_history`；单稿未知结果未带 `force=true` 返回 409；核验失败追加历史；运营接口 `error_stats` 聚合失败类型与最近失败并在运营页展示；`daily` 定时发布复用未知结果保护并写入错误分类/历史/快照 | 超出：4 平台真实发布/回读、每日排期、流量复盘、AI 写稿与标题候选、协作审核、互动巡检。本轮补齐：平台并发信号量、24h/72h 回访与标题评分接口、审核状态介入单稿/分发/批量发布。本轮补齐：文件锁共享槽位 + 持久化失败退避的跨进程并发控制、历史相似度+结构标题评分、daily 审核阻断、流量全桶匹配 |
| Mixpost | 一条内容多账号投递、批次状态、发布日历、标签/筛选、账号限流、系统状态 | 已有分发矩阵（根稿+子稿、独立平台设置）、发布记录、后台排期 | 分发矩阵批量发布接口与协作弹窗按钮；分发条目结构化错误；发布月历接口与运营页月历面板；运营接口新增 `system_status`（发布总数/已回读/待复检/失败发布/失败任务/最近运行），运营页新增系统状态概览卡 | 超出：内容预处理策略、错误分类、真实回读、错别字/质量预检、每日定时发布、流量周报、AI 写作、资源包、互动巡检、协作审核。本轮补齐：草稿列表 `tag/q/platform` 过滤与写稿台筛选、账号限流暂停状态（发布 429/批量跳过/账号卡提示）、月历叠加定时档期。本轮补齐：分发版本对比与前端差异提示、仅重试失败/批次取消、媒体文件夹/收藏接口、定时冲突提醒 |
| social-auto-upload | 会话身份指纹、多账号会话隔离、只读核验、结构化结果、按职责拆分适配器、平台工具分组 | 已有按用户/平台隔离的会话文件、只读回读核验、发布记录（post_id/url/error/fields） | 会话身份旁文件（`session.identity.json`，0600）绑定账号并在 CSDN/掘金校验；结果快照 `results/<id>.json` 落库与复检后写入；新增 `GET /publications/{id}/snapshot` 只读读取；`accounts/<alias>.json` 别名会话与 `use_account_alias`；`account_alias` 接入发布/批量发布/复检并写记录；新增会话导入/删除接口、账号卡导入 JSON 会话与写稿台账号别名字段 | 超出：发布前预检、错误分类、内容策略、分发矩阵、每日定时、流量复盘、协作审核、媒体库。本轮补齐：CSDN/掘金签名上传纯函数拆分、平台工具分组、账号健康巡检接口。本轮补齐：CSDN/掘金按 session/options/content_editor/publish/verify/remote 包级拆分、真实 CLI 与 `publishing_platform` 工具注册、页面结构签名基线与漂移告警 |

## 本轮验证记录（第三波，2026-12-31）

- 后端发布域：`pytest tests/test_publishing_*.py tests/test_netease_music.py` → 133 passed；`ruff check` 通过。
- 前端：`npx tsc --noEmit -p tsconfig.json`、改动文件 ESLint 通过；服务器 `pnpm build` 通过。
- 线上：平台目录、账号健康、远端草稿路由、批量预检接口 200；CSDN/掘金/博客园真实会话远端草稿创建→列表→更新→删除全链路已验证并清理；真实浏览器截图验收批量操作与远端草稿弹窗。
- 详见 `PROGRESS.md` 第七轮与 `AUDIT.md` 第三波真实收口。

## 本轮验证记录（第四波代码治理，2026-12-31）

- 后端：发布路由拆包后 65 个唯一端点方法+路径与拆分前一致（缺失 0、新增 0、重复装饰器 1→0）；发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → `133 passed`；`ruff check` 通过。
- 前端：`npx tsc --noEmit -p tsconfig.json`、改动文件 ESLint、`pnpm build` 通过。
- 文档：README 与 `docs/guide/publishing.md` 已更新为当前六页签与收口能力；详见 `AUDIT.md`「第四波代码治理审计」与 `PROGRESS.md` 第八轮。
- 线上：代码提交 `be1b72802` 部署后 `/health` 200，平台目录、账号健康、发布相关只读接口与真实浏览器页面验收无回归；页签截断修复 `2fd7fbfb7` + `a648f2282` 重新部署后 `health` 200，线上浏览器确认六个页签完整显示。



## 本轮验证记录（第五波性能与分页，2026-12-31）

- 后端：发布记录接口支持 `offset/total`，存储层新增分页与全量读取函数；发布互斥锁改弱引用自动回收；媒体排序去重。`pytest tests/test_publishing_*.py tests/test_netease_music.py` → 135 passed，`ruff check` 通过。
- 前端：`tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过；发布页初始块 1771.5 KB → 1602.5 KB（-169 KB，约 -9.5%），25 个异步入口按需加载。
- 线上：代码提交 `9d6c0eb2c`、`ae75a57a3` 部署后 `/health` 200；发布记录分页真实接口与运营总数通过；真实浏览器验证懒加载、键盘页签切换、发布记录文案/总数与批量弹窗。详见 `docs/audit/2026-12-31-performance-pagination.md`。
