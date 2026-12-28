# Harbor 发布模块质量深审与生态整理（2026-12-28）

审阅范围：`backend/app/publishing/`（适配器、存储、写作辅助、互动、流量、资源包、协作）、`backend/app/gateway/routers/publishing.py`、`backend/packages/harness/harbor/community/publishing/`、`frontend/src/core/publishing/`、`frontend/src/components/workspace/publishing/`。逐文件核对职责边界、重复实现、真实缺陷、硬编码与可替换的手写逻辑。

## 一、模块归属与结构调整

| 检查项 | 结论 | 处理 |
| --- | --- | --- |
| 平台适配器是否都在 `app/publishing/adapters/` | 博客园、CSDN、掘金、MetaWeblog 都有统一基类、注册表和真实调用方 | 保留；删除 `cnblogs.py` 里未被引用的重复 `platform_catalog()`，平台目录唯一来源为 `registry` |
| 平台显示名 | 原先在 `analytics.py`、`collab.py`、`operations.py`、`daily.py` 各写一份，MetaWeblog 还出现「MetaWeblog / 自建博客」不一致 | 统一由 `registry.PLATFORM_LABELS` 从适配器 `name` 生成；各模块只引用 |
| 私有 JSON 存储 | 9 个模块各自实现原子写，部分缺 fsync / 权限 / 临时文件清理，行为不一致 | 新增 `jsonio.py`（`read_json` / `write_json` / `write_text_atomic`），所有发布模块复用同一套原子写协议 |
| 用户身份与品牌 | CSDN 用户名、博客园账号、封面和资源包品牌散落硬编码 | 新增 `identity.py`：`HARBOR_PUBLISHING_AUTHOR`、`HARBOR_PUBLISHING_CNBLOGS_ALIAS`、`HARBOR_PUBLISHING_CSDN_USERNAME`，CSDN 用户名优先从登录会话 Cookie 读取，读不到直接报错 |
| 外发 URL 安全校验 | MetaWeblog 有内网/回环拦截，新加的 Webhook 没有，存在 SSRF 面 | 新增 `net_guard.py` 共享校验；MetaWeblog 与 Webhook 同时受保护（`HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS` 才放行内网） |
| 协作能力归属 | 收件箱、分发矩阵、标题候选、审核、Webhook 都属于发布协作域，放 `app/publishing/collab.py` 合理；原先路由里直接返回裸 dict | 收口到 `collab.py`，路由补全 9 个 Pydantic 响应模型并过滤 `source_key` 等内部字段 |
| 前后端重复格式化 | 5 个组件各自实现 `formatTime`，格式不一致 | 统一进 `core/publishing/format.ts`（`formatShortDateTime` / `formatDateTime`） |
| 适配器重复工具 | CSDN / 掘金重复 `_now`、`_text_list`、`_norm`、`_key_fragments`、`_failure`、`_public_host`、`_cookie_value` | 抽到 `adapters/utils.py`，两边只导入 |
| 工作台页签 | 6 个页签固定 `sm:grid-cols-6`，窄屏文字拥挤 | 改为 `grid-cols-2 sm:grid-cols-3 lg:grid-cols-6` |

## 二、修掉的真实问题

1. **Webhook 测试语义错误**：原实现先保存配置再走 `send_webhook`，开关关闭时测试直接 skipped；且测试会偷偷改配置。现改为直接向目标 URL 发测试请求、不修改已保存配置，禁用状态下也能测地址。
2. **重复发布风险**：同一稿件同一修订版本连续点发布会产生重复文章。新增按「用户+稿件」的异步发布锁 + 已发布去重检查，重复请求返回 409；确认要重发可传 `force=true`。
3. **删除稿件留下孤儿数据**：删除稿件后 `title_variants`、`reviews`、分发矩阵关系仍残留。现同步清理；删除分发组根稿时自动把剩余子稿提升为新的根稿。
4. **Webhook 通知发送方式**：改用 FastAPI `BackgroundTasks`，避免裸 `asyncio.create_task` 可能在响应结束后丢失或异常无人处理。
5. **上传图片只信后缀**：现在用 Pillow `verify()` 校验真实图片内容，伪造后缀/损坏文件返回 400；同步补齐 API 测试素材。
6. **CSDN 用户名硬编码**：流量采集与互动回关不再写死 `weixin_56622231`，从登录会话 Cookie 读取，缺失时给出明确配置错误。
7. **平台显示名不一致**：站内统一使用适配器名称，MetaWeblog 显示为「自建博客」。
8. **写作用量/并发细节**：收件箱同步的已存在键集合移入锁内，避免并发同步重复导入；草稿存储复用原子写后统一带 fsync 与 0600 权限。

## 三、手写实现 → 生态/标准替代

- **手写 JSON 对象定位**：`assist._parse_json_object` 不再用 `find('{') + rfind('}')` 截取，改用标准库 `json.JSONDecoder().raw_decode` 扫描候选对象，能正确处理前后带解释文字、对象内含大括号、后面还有多余 `}` 的模型输出；流式截断的兜底保留。
- **手写后台任务**：Webhook 改用 FastAPI `BackgroundTasks`。
- **手写图片校验**：改用项目已有的 Pillow 进行真实解码校验，不再只判断后缀/MIME。
- **重复原子写 / 安全校验 / 适配器辅助**：分别收敛为 `jsonio.py`、`net_guard.py`、`adapters/utils.py`，后续只维护一份。
- 已确认现有生态使用合理并保留：`httpx` 负责 HTTP、`markdown_it` 负责 MetaWeblog Markdown → HTML、`xmlrpc.client` 负责 XML-RPC、`zoneinfo` 负责时区、`playwright` 负责浏览器发布、`zipfile` 负责资源包，无需替换。

## 四、验证结果

- 全仓 `ruff check app packages tests`：通过
- 发布域后端测试：**68 passed**（含新增 Webhook 禁用测试、重复发布 409/force、稿件删除清理、伪造图片 400、assist raw_decode 回归）
- 前端发布域 ESLint、`tsc --noEmit`、`next build`：全部通过
- 线上接口回归：登录后检查 inbox / webhook / 现有稿件协作接口均 200，部署后服务 active

## 五、验收结论

发布模块的职责边界、存储协议、平台名称、身份配置、外发安全校验和前端格式化已收敛到单一来源；已发现的质量缺陷全部补丁并有回归测试覆盖。本轮未新增第三方依赖，未改变现有线上数据结构。
