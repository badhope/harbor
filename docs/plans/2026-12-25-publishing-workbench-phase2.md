# Harbor 发布工作台 Phase 2 计划

来源：`docs/audit/publishing-workbench-gap.md` 的下一阶段优先级。
原则：只补发布域；对话、智能体、技能、定时任务、浏览器自动化继续复用现有能力；未真正实现的平台不放进平台列表。

## Phase 1：把单平台发布闭环做完整

- [x] 标签 / 合集选项提示：发布工作台可通过 `generate.py options` 拉取真实合集与分类，编辑器提供输入建议。
- [x] 稿件版本历史：
  - [x] 每次新建、保存保留版本快照，按用户隔离，保留最近 50 个版本。
  - [x] 支持版本列表、查看版本正文与恢复；恢复生成新的当前 revision，不覆盖历史。
  - [x] 恢复仍使用 `expected_revision` 防止覆盖其他页面刚保存的内容。
- [x] 媒体库 / 图床：
  - [x] 后端保存用户媒体记录，上传调用现有 `cnblogs-publish` 的 `upload-image`，图片文件限制类型与大小。
  - [x] 发布工作台提供上传、预览、删除本地记录、设为题图、插入正文。
  - [x] 删除媒体记录只移除 Harbor 记录，不删除博客园远端图片。
- [x] 发布前质检：
  - [x] 新增 preflight 接口，复用发布脚本 `--dry-run --strict`，不产生发布记录，不上传本地图片。
  - [x] 编辑器展示检查通过或逐项失败原因，发布前不写入平台。
- [x] 文档、权限与测试同步；版本号递增最后一位。

## Phase 2：多平台与内容画像

- [x] 定义当前 Harbor 架构下的平台适配器接口：`check_account`、`get_options`、`preflight`、`publish`、`verify` 五类能力齐全后才注册到平台列表。
- [x] 接入两个真实可用的平台：
  - [x] 博客园：保留原有服务器浏览器会话，薄封装现有 `cnblogs-publish` 发布、预检、选项与回读复检。
  - [x] 自建博客（MetaWeblog XML-RPC）：覆盖 WordPress、Typecho、Halo 等，支持连接检查、分类读取、Markdown 转 HTML 发布、`getPost` 回读校验与复检；端点禁止私网、回环与保留地址（自建内网场景可用 `HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS=1` 显式放开）。
  - [x] CSDN / 掘金等尚未完成真实登录态检查与发布回读验证的平台不注册、不展示空壳入口，待按同样标准补齐后再加入。
- [x] 平台凭据按用户加密保存：使用现有 `CredentialsCipher`（Fernet `fernet:v2:`），仅存端点、用户名与密码密文；接口永不回显密码。不沿用旧版全局明文 `config.json`。
- [x] 内容画像 / 平台 SOP：按用户保存语气、禁区、常用标签与补充规则；preflight 将禁区命中作为错误、常用标签全部不匹配作为提示；新增 `publishing_profile` 智能体工具读取同一份画像。
- [x] 工作台前端：平台选择、按平台显示字段、自建博客凭据配置/更新/清除对话框、发布偏好对话框；i18n 中英文同步。
- [x] 文档、专项测试（MetaWeblog 假服务端端到端、凭据加密、画像与权限）与版本号更新。

## Phase 3：CSDN 与掘金真实适配器（2026-12-25）

- [x] CSDN 适配器：真实会话检查（`UserName` cookie + 文章列表 API）；实时读取编辑器 29 个专栏（失败退回核心专栏）；严格预检（摘要 10–256、标签 6–8、专栏、封面、禁止仓库图床直链）；真实 Markdown 编辑器发布（标题、清空预选标签并逐个添加、封面上传、摘要、专栏、原创、可见范围、强制关闭 GitCode 备份），仅以 `creation/success/<id>` 判定成功；打开文章页回读标题、正文片段、状态与标签。
- [x] 掘金适配器：真实会话检查（`/user_api/v1/user/get`）；实时分类接口读取 10 个分类；严格预检（标题、摘要 ≤100、标签 2–5、分类、封面 1200×675 建议、禁止仓库直链）；草稿 API 创建后补齐发布面板（分类、标签嵌套结构解析、封面 `coverselector` 上传、摘要），捕获 `article/publish` 响应读取 `article_id`，成功后回读文章页（含 CDN 索引重试）。
- [x] 注册表与单测：平台顺序 `cnblogs / csdn / juejin / metaweblog`；CSDN 标签规则、掘金嵌套标签结构单测；真实账号发布并回读通过，测试文章全部清理。
- [x] 前端字段与提示：CSDN/掘金摘要、封面、标签/分类/专栏、可见范围与平台说明；切换平台重置平台专属字段；中英文 i18n 同步；tsc / ESLint / 生产构建通过，桌面和手机端工作台实测无横向溢出。
- [x] 文档与版本：更新 publishing 指南、差距审计与项目记忆；版本号递增至 `0.0.6`。

## Phase 4：工作台视觉与信息密度重做（2026-12-25）

- [x] 页面头部压缩为一行说明与两个操作（发布偏好、新建稿件）；原常驻的 hero 与三张图表卡移入独立「概览」页签，写稿页面不再同时堆放标题、指标卡、草稿列表和编辑器。
- [x] 主工作台改为「写稿台 / 平台账号 / 发布记录 / 概览」四个页签；页签只留标题与数量，去掉副标题与说明行；仅渲染当前页签，状态写入 `sessionStorage`。
- [x] 写稿台改为单列布局：移除桌面端左侧草稿列表，统一为「当前稿件」下拉选择器；编辑器宽度限制在 1040px，避免宽屏行过长。
- [x] 编辑器去掉重复的大标题、版本日期行与步骤说明，仅保留平台标签、保存/发布按钮和三步页签（写内容 / 发布设置 / 检查发布）；发布步骤去掉封面摘要大卡，改为简短发布信息 + 预检与发布按钮。
- [x] 概览页签保留近 7 天节奏柱状图、复检通过率环图、平台连接健康列表与稿件结构条，三张卡等宽 4/4/4 排布，避免环图文字换行。
- [x] 手机端 390px：四页签两列排布，头部按钮铺满，编辑器按钮全宽，草稿选择器与步骤条不再拥挤；桌面与手机端 Playwright 实测无横向溢出。
- [x] tsc / ESLint / 生产构建通过；中英文界面实测通过；文档与项目记忆同步。


## Phase 5：平台发布选项控制能力补齐（2026-12-25）

- [x] 草稿模型与存储：新增 `article_type`（`original / repost / translated`，默认原创）与 `source_url`，同步 `DraftFields`、`DraftUpdateRequest`、`DRAFT_FIELD_KEYS`、旧草稿缺省回填与版本恢复；前端类型、编辑器映射与保存载荷同步。
- [x] CSDN 文章类型与原文链接：发布设置新增文章类型下拉与按类型显示的原文链接；预检要求转载必填原文链接、翻译缺链接给提示、校验 URL 协议；真实发布弹窗按 radio id 选择原创/转载/翻译并回读，转载/翻译填写 `.text-originallink` 并回读；结果字段记录类型与原文链接。
- [x] 掘金专栏自动拉取：`get_options` 通过已保存会话调用 `column/self_center_list` 分页读取账号真实专栏（实测返回「Agent 落地实录」「自托管 AI 基建」），失败给出接口错误；`collections` 不再为空。
- [x] 发布设置下拉与专栏选择：分类与 CSDN 专栏改为真实下拉选择；掘金专栏改为账号专栏 chips，最多选 3 个；进入设置自动加载平台选项（静默成功提示，避免打断），切换平台/稿件取消过期请求；CSDN 加载期间仍可编辑其他字段。
- [x] 封面从媒体库选择：发布设置题图旁新增「从媒体库选图」，选图后填充封面 URL 并显示缩略预览；预览添加 `no-referrer` 兼容博客园防盗链，加载失败自动隐藏坏图标。
- [x] 验证：后端 `tests/test_publishing_platforms.py` 与 `tests/test_publishing_router.py` 共 21 passed；前端 tsc / ESLint / 生产构建通过；Playwright 桌面与 390px 实测 CSDN 文章类型切换、原文链接、专栏下拉、掘金分类下拉与专栏 chips、媒体库设题图与保存回读，无控制台错误和无横向溢出；真实 CSDN 发布弹窗验证 `repost` 与原文链接填写（不提交），真实掘金发布面板验证选择「Agent 落地实录」（不提交并删除临时草稿）。版本递增至 `0.0.7`。

## Phase 6：全部发布选项适配与可随时调整（2026-12-25）

- [x] 草稿模型扩展：新增通用 `platform_settings: dict[str, str|bool]`、`password`、`access="vip"` 与 `PlatformOptionsResponse.extras`，存储、白名单校验、版本恢复与前端类型同步。
- [x] CSDN 发布弹窗全字段：创作声明、文章模板、转载/翻译授权、VIP 可见、多平台发布、GitCode 备份、创作活动/话题（互斥，仅原创+公开可用）、原创/转载/翻译与原文链接；`get_options` 返回真实 29 个专栏与活动/话题/声明/模板选项。
- [x] CSDN 发布方式三模式：立即发布 / 保存为草稿 / 定时发布。草稿模式允许缺少标签、摘要、专栏、封面，点击 CSDN「保存为草稿」并回到编辑器回读标题；定时模式校验带时区 ISO 时间、至少提前 4 小时、不超过 7 天、15 分钟步长，操作 CSDN 定时弹窗并回读后确认；立即发布对已填定时时间给 warning。
- [x] CSDN 专栏选择修复：保存前清空其他已勾选项，仅在目标未勾选时点击，避免编辑器的自动恢复状态把目标反选。
- [x] 博客园：发布/预检透传 `--draft`，支持文章密码与 `publish_at`（预检校验 ISO 8601）。
- [x] 掘金：支持创作话题（最多 1 个、≤60 字符），在发布面板实时搜索并回读已选话题。
- [x] MetaWeblog：支持发布/草稿状态与 `publish_at` -> `dateCreated`，预检校验时间格式。
- [x] 前端：CSDN 发布设置补齐发布方式下拉、条件显示的定时时间（`datetime-local step=900`）、声明/模板/活动/话题等全部字段；检查发布页摘要展示发布方式、声明、模板、定时时间、活动、多平台与 GitCode；发布记录区分草稿/已预约定时发布；中英文文案同步；移动端定时输入与清除按钮纵向排列，修复长日期输入撑破卡片的问题。
- [x] 验证：后端 `tests/test_publishing_platforms.py` + `tests/test_publishing_router.py` 共 25 passed；CSDN 真实草稿/定时发布验收通过并彻底清理产物；掘金话题真实验收通过并清理；本地桌面与 390px 浏览器验收无横向溢出；tsc / ESLint / 生产构建通过。版本递增至 `0.0.8`。


## Phase 7：AI 写作助手与免费模型池容错（2026-12-26）

- [x] 模型配置修复：将过期模型名替换为当前可用免费模型，主链路为 OrcaRouter 免费 DeepSeek（直连），备用为 Z.ai 免费 GLM 4.5 Flash 与 Astra 免费池（DeepSeek V4.1 Flash、GLM 4 Flash、Agnes 3.0 Flash）；密钥仅保存在服务器/本地 `.env`，不进入仓库。
- [x] 写作辅助服务：新增 `backend/app/publishing/assist.py`，复用 Harbor 模型配置，按 `fallbacks` 与配置顺序自动切换到下一个候选模型；单次调用设超时上限，失败/超时/空输出/格式错误自动尝试备用模型，全部失败才返回 503。
- [x] 写作动作：`draft`（根据主题/要求或现有提纲生成完整初稿，返回标题、摘要、Markdown 正文、标签）、`polish`（保留事实/代码/结构润色 Markdown 正文）、`metadata`（从正文提炼标题、摘要与标签）；均注入内容画像口吻、禁区、常用标签与补充规则，并复用画像检查生成提示。
- [x] 写作接口：`POST /api/publishing/assist`，需要 `publishing:write` 权限；限制输入长度，不自动写入或发布稿件，只返回建议结果。
- [x] 工作台前端：编辑器内容步骤新增「AI 写作」入口，打开独立 AI 写作弹窗；提供三个动作、写作要求输入、生成中/失败状态、结果预览（标题/摘要/标签/正文）、模型来源与提示；支持「填入编辑器」，保存稿件后才写入版本历史。
- [x] 验证：后端新增写作辅助单测与路由权限/503 测试；前端 tsc / ESLint / 生产构建通过；真实 Orca 免费模型生成初稿/润色/摘要通过；更新 publishing 指南与项目记忆，版本递增至 `0.0.9`。


## Phase 8：AI 写作用量与可视化统计（v0.1.0，2026-12-26）

- [x] 版本策略切换：Harbor 从 0.0.x 切换到语义化版本 `0.1.0`（v0.1.0），后端两处 pyproject、uv.lock 与前端 package.json 保持一致。
- [x] 用量账本：新增 `backend/app/publishing/assist_usage.py`，按用户保存 `publishing/assist_usage.json`：终身累计（请求/成功/失败/输入/输出/total tokens）、最近 30 天每日统计、按模型统计、最近 20 条生成记录；生成失败也记录，保留失败原因与失败模型列表；不保存提示词与正文，文件权限 600。
- [x] token 采集：`assist._invoke_candidate` 从 LangChain 响应读取 `usage_metadata`（缺失时回退 `response_metadata.token_usage`）；一次生成跨模型回退时累计实际消耗的 tokens（包括返回格式不合法的尝试）。
- [x] 用量接口：新增 `GET /api/publishing/assist/usage`（`publishing:read`），返回今日、累计、7 日曲线、模型分布与最近记录。
- [x] 工作台界面：AI 写作弹窗顶部展示今日次数/约 tokens/累计次数，生成后自动刷新；概览页新增「AI 写作用量」卡片，展示今日次数、累计、成功率、token 总量、近 7 天柱状图和模型分布进度条；中英文文案同步。
- [x] 提示词去模板化：系统提示加入避免机械使用「首先/其次/最后」「第一/第二/第三」、避免重复「不是……而是……」句式与段落长度机械一致的约束。
- [x] 验证：后端 `tests/test_publishing_assist.py` + `tests/test_publishing_assist_usage.py` + `tests/test_publishing_router.py` 共 26 passed；前端 ESLint / tsc / 生产构建通过；线上真实生成记录 token 与次数，概览卡片与弹窗用量条真实回显；桌面与 390px 无横向溢出；CI 纳入新增测试文件。


## Phase 9：AI 写作流式输出与停止生成（v0.2.0，2026-12-26）

- [x] 流式模型调用：`assist._stream_candidate` 使用 LangChain `astream`，单次尝试总超时 75 秒，逐块读取并累计 token 用量，异常时关闭流后切换下一个候选模型。
- [x] 流式生成器：新增 `assist.generate_assist_stream(user_id, payload)`，输出 NDJSON 事件：`attempt`（当前模型与尝试次数）、`delta`（增量内容）、`done`（最终结构化结果）或 `error`（错误信息与状态码）；模型失败/格式错误照常走 fallback 并记录 usage，不再抛异常中断事件流。
- [x] 增量内容提取：`draft` 通过 `_extract_partial_json_string` 从流式 JSON 中实时解出 `content_md`（支持转义引号、换行与 `\uXXXX`，处理分块截断）；`polish` 直接输出 Markdown 增量；`metadata` 显示生成状态提示。
- [x] 流式接口：新增 `POST /api/publishing/assist/stream`（`publishing:write`），返回 `application/x-ndjson`，带 `Cache-Control: no-cache` 与 `X-Accel-Buffering: no` 以关闭反向代理缓冲；保留原非流式 `/assist` 接口兼容。
- [x] 前端流式消费：`assistPublishingDraftStream` 用 Fetch Reader 解析 NDJSON，支持 AbortSignal 取消；弹窗生成时折叠表单，显示当前模型、实时字数与正文预览，底部「停止生成」取消请求并恢复表单；成功后转为结果预览并刷新写作用量。
- [x] 验证：后端新增增量 JSON 提取、draft 流式、polish 流式、模型中断回退、全部失败事件与 NDJSON 路由权限测试，共 31 passed；前端 ESLint / tsc / 生产构建通过；线上真实流式响应逐事件到达且 UI 可见实时预览、可停止生成；桌面与 390px 验收无横向溢出；更新 publishing 指南与项目记忆。


## Phase 10：批量写稿编排（v0.3.0，2026-12-26）

- [x] 批量任务存储与运行器：新增 `backend/app/publishing/assist_batches.py`，按用户将任务写入 `publishing/assist_batches/{id}.json`；支持最多 4 个选题、自动去重与 200 字长度限制；串行调用现有 `assist.generate_assist`（继承流式/非流式共用模型回退、画像、usage 记录），成功后将结果按平台默认字段通过 `create_draft` 保存为正式稿件并写入版本历史，单个选题失败不阻塞后续选题；状态 `running / completed / partial / failed`，进程重启后残留的 running 任务自动标记中断并给出原因。
- [x] 批量任务接口：`POST /api/publishing/assist/batches`（201，`publishing:write`，同一用户已有运行中任务返回 409）、`GET /api/publishing/assist/batches/latest` 与 `GET /api/publishing/assist/batches/{batch_id}`（`publishing:read`）；返回逐项状态、生成稿件 ID、错误原因与进度。
- [x] 前端批量写稿：AI 写作弹窗新增第四个动作「批量初稿」，支持每行一个选题（实时计数/最多 4 个）、共享写作要求、创建任务；任务面板展示状态、进度条、逐项结果与错误，已完成项提供「打开稿件」并自动切换到写稿台选中该稿；轮询任务直到终态，完成后自动刷新稿件列表与写作用量；关闭弹窗后任务在后台继续，重新打开会自动接续最近运行中的任务；支持「再写一批」。中英文文案同步。
- [x] 验证：新增批量队列单元测试（去重/冲突/全成功顺序生成/部分失败保留成功稿/全失败/重启恢复）与路由测试（创建/轮询/最新/404/参数校验/权限），后端共 36 passed；前端 ESLint / tsc / 生产构建通过；线上真实运行 2 个选题批量任务，自动生成并保存 2 篇稿件，打开稿件/进度面板与 390px 移动端验收通过；更新 publishing 指南与项目记忆。

## Phase 11：每日自动发布编排（v0.4.0，2026-12-26）

- [x] 每日发布流水线：新增 `backend/app/publishing/daily.py` 与智能体工具 `publishing_daily_run`（config.yaml 注册），复用 Harbor 现有 `scheduler` 创建定时任务，不新增第二套调度。支持博客园 tutorial/practice、CSDN tutorial/practice/story、掘金 tutorial/opinion 七个时段，按日期与平台/kind 轮换真实项目选题，避免同天重复。
- [x] 质量闸门：生成走现有模型回退链与用户内容画像；篇幅不足自动重试一次；JSON 轻微畸形时做字段容错恢复；对模板化表达与素材未支持的具体数量做一次定向修订，并保留 `config.yaml` 密钥只进 `.env` 等事实边界。
- [x] 配图与平台字段：新增 `automation_images.py` 本地生成平台配色封面（1200×675/800）与步骤/检查图；博客园两篇正文图通过图床上传、题图本地上传；CSDN 预置专栏/声明/模板/关闭 GitCode 备份；掘金预置分类/专栏/封面；严格预检通过后只发布一次并记录状态与回读链接。
- [x] 幂等与验证：每日状态落盘，已完成时段自动跳过，预检或发布失败不自动重试；新增 `tests/test_publishing_daily.py`，发布中枢全套后端测试 54 passed，ruff 通过。
- [x] 线上部署与验收（2026-12-26）：v0.4.0（`06fa3d7`）已部署到上海机 `/opt/harbor`，上传 Noto Sans CJK 粗体/常规字体并重启 `harbor.service`；服务器配置注册 `publishing_daily_run`。线上 Harbor 创建 6 个定时任务（Asia/Shanghai）：博客园 16:40、掘金 12:30/13:10、CSDN 20:35/20:55/21:15；临时干跑任务实测调度器调用工具成功，CSDN 教程任务手动触发真实发布成功（文章 `173104152`，因平台“审核中”回读记为 `published_unverified`，公开页 HTTP 200），其余时段按 cron 自动执行且日内状态幂等。豆包助手 3 个旧发布定时任务已删除，其余 4 个无关任务保留；签到/评论/点赞/沸点等互动动作尚未迁移，需后续单独接入。

## Phase 12：流量复盘、强模型与互动迁移（v0.5.0，2026-12-26）

- [x] 三平台流量采集与周报：新增 `analytics.py` 与 `publishing_weekly_review` 工具，使用已保存会话读取博客园 135 篇、CSDN 779 篇、掘金 178 篇的阅读/点赞/评论/收藏与掘金展现数据；周报保存 `publishing/analytics/reports/{date}.md` 并写 `latest.json` 指导每日写作。实测：7 天成熟文中位 博客园 32.5（-7.1%）、CSDN 375.5（+2.9%）、掘金 25（-55.8%，近 2 篇 48h 展现中位 12）；掘金自动降为每天 1 篇。已创建每周日 21:30 的「每周三平台流量复盘」Harbor 定时任务。
- [x] 写作模型升级：写作助手支持 `HARBOR_PUBLISHING_MODELS` 优先队列（最多 6 次回退），服务器与本地新增 GLM-5.3、Kimi K4、DeepSeek V4、DeepSeek R2、Qwen3.8 27B、GLM-5.3 Flash 六个 Astra 免费强模型；实测 metadata 由 `xingji-glm-5.3` 一次成功、5.0s。
- [x] 选题与标题按流量重构：每日选题库从 Harbor 内部开发日志改为 MCP/Ollama/DeepSeek API/Dify RAG/SSE/SQLite WAL/SSRF/MCP OAuth 等有搜索需求的方向；标题约束前 15 字出现搜索词，每日提示注入最新流量复盘约束；新增 `test_publishing_analytics.py`，相关测试 21 passed。
- [~] 互动迁移：新增 `publishing_engage_run` 与 `publishing_resource_pack` 工具并注册；已建 4 个互动/周报定时任务和 1 个 CSDN 资源包任务（Harbor 共 11 个定时任务）。实测掘金真实执行：已签到、回关、点赞 2 篇、沸点发布成功、私信自动回复（威尔Will）成功；CSDN 流量券已真实使用 1 张，评论无提问时安全跳过，粉丝页巡检；博客园评论/消息巡检、有提问时的消息回复、主动评论已接（实测 1 条评论成功、1 条 clicked_unverified，2 条/天去重）。**尚未完全迁移**：CSDN 资源包自动上传仍为 `clicked_unverified`（zip 生成+校验通过，上传页分类已选中「人工智能 / 自然语言处理」，标签/表单提交仍未过），CSDN 私信自动回复尚未接；旧低流量文章尚未批量改写。

## 验收边界

- 开发期验证：后端单测与目标测试、前端类型检查/ESLint/构建、真实登录的本地接口与浏览器冒烟（含本机假 MetaWeblog 服务）。
- 不为了“看起来功能多”写虚假平台适配器；不新增第二套调度、聊天或通知系统。
