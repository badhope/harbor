# 深度检查与优化（2027-01-01）

范围：发布域路由与适配器的并发幂等、出站图片抓取安全边界、事件循环阻塞点；不重复上一轮已完成的全仓依赖与规则扫描。

## 一、真实缺陷与修复

### 1. 并发发布竞态可导致同一稿件重复发布

- 单稿发布 `POST /drafts/{draft_id}/publish` 在释放 `_publish_lock` 之后才保存发布结果；第二个请求可在结果落库前再次通过“当前版本未发布”检查并调用平台发布。
- 批量发布 `POST /drafts/batch` 与分发批次发布 `POST /distribution/{root_id}/publish` 的重复发布/待复检/暂停/退避检查都在取得单稿锁之前完成；即使后来取锁，也不会重新检查，和单稿发布并发时同样会重复发布。
- 修复：
  - 三条发布路径统一改为在同一个单稿锁内完成重复检查、审核检查、账号暂停/失败退避检查、预检、平台发布与结果持久化；
  - 平台并发槽覆盖发布与持久化，异常分支同样在锁内落库失败结果；
  - `retry_after_seconds` 文件读取改走 `asyncio.to_thread`，避免在事件循环里做同步 I/O。
- 回归测试：新增 `backend/tests/test_publishing_publish_race.py`，用可控阻塞的持久化步骤构造并发请求，验证单稿并发只调用一次平台发布、第二次返回 409；单稿持久化期间并发批量发布会等待锁并重新命中“当前版本已经发布过”而跳过。

### 2. 正文图片/封面抓取可被重定向绕过内网校验，且下载阶段无内存上限

- MetaWeblog、CSDN、掘金正文图片与封面下载先用 `validate_outbound_url`/`_public_host` 校验初始 URL，再使用 `httpx` 的 `follow_redirects=True`。公网地址可 302 到 `127.0.0.1`、内网或云元数据地址，绕过初始校验形成 SSRF。
- MetaWeblog/CSDN/掘金正文图片先整包读入内存，之后才判断 10MB 上限；大文件可造成非预期内存占用。
- 修复：`app/publishing/net_guard.py` 新增 `fetch_outbound_bytes`：
  - 关闭自动重定向，手动逐跳跟随（最多 5 跳），每一跳都重新执行 URL 与 DNS 内网/保留地址校验；
  - 流式读取并按 `max_bytes` 提前截断，同时校验 `Content-Length`；
  - 可选强制 `image/` 内容类型；
  - `_looks_private` 改用 `not ip.is_global` 覆盖 CGNAT、文档地址等非全局地址。
- 五个调用点全部切到安全抓取：`adapters/metaweblog.py` 的 `_upload_source_image`、`adapters/csdn/session.py`、`adapters/juejin/session.py` 的 `_upload_local_content_source`、`adapters/csdn/common.py` 与 `adapters/juejin/common.py` 的 `_download_cover`。
- 封面本地后缀改为优先按响应 `Content-Type` 决定（新增 `adapters/utils.py` 的 `image_suffix`），避免重定向后 URL 无后缀时保存成错误后缀。
- CSDN 本地封面临时补文件存在性检查，避免缺少封面文件时进入编辑器流程后才失败。
- 回归测试：新增 `backend/tests/test_publishing_outbound.py`，覆盖内网重定向被拒绝且不发起第二次请求、公网重定向正常跟随、错误内容类型拒绝、超限截断、重定向次数上限与封面后缀选择。

### 3. 发布域事件循环阻塞与小优化

- `GET /operations` 汇总 `paused_accounts` 时逐个同步读取账号状态文件，改由 `asyncio.to_thread` 批量统计；
- `GET /drafts/{draft_id}/article` 读取分发于稿原本串行 `to_thread`，改为 `asyncio.gather` 并发；
- `POST /platforms/{platform_id}/structure/confirm` 的同步确认写入改走 `to_thread`。

## 二、验证

- 新增定向测试：`pytest -q tests/test_publishing_outbound.py tests/test_publishing_publish_race.py` → **7 passed**。
- 发布域全量：`pytest -q tests/test_publishing_*.py` → **138 passed**。
- 静态检查：改动文件 `ruff check` 全部通过，`python -m py_compile` 通过，`git diff --check` 通过。

## 三、后续关注

- `fetch_outbound_bytes` 仍受 DNS 重绑定理论窗口影响（校验与实际连接分两次解析）；当前优先封堵明确且可利用的重定向绕过，后续如需更强隔离可在出站代理层固定解析结果。
- 本地图片路径读取仍是发布适配器的显式能力（用于工作区图片与自动生成封面）；若未来开放不可信多租户共用服务器，应把可读路径限制到每个用户自己的工作区根目录。

## 四、部署验证

- 提交 `92051ccb8` 已推送 GitHub / Gitee / GitCode 三端 main。
- 服务器 `/opt/harbor` 拉取到 `92051cc`，`harbor.service` 重启后 `active`，Gateway 日志 `Application startup complete` 无异常；`https://harbor.badhope.top/health` 返回 200 `{"status":"healthy","service":"harbor-gateway"}`，首页 200 且标题为 `Harbor · 内容港`。

## 五、第二轮深查：每日自动发布并发与发布治理（2027-01-01）

### 1. 自动发布槽位可被并发重复执行

- `publishing/daily.py` 的 `_STATE_LOCK` 只保护单次 JSON 读写，`_run_slot` 的“检查当日完成状态 → 选题 → 生成文章 → 创建草稿 → 发布”之间没有整槽互斥。调度器或手动触发与定时任务并发执行时，两边都可能看到未完成状态并各自生成、发布一篇。
- 修复：为每个 `(user_id, platform, kind)` 增加跨进程槽位文件锁（POSIX `fcntl.flock`，文件固定在校验过为普通文件的 `automation/locks/*.lock`；Windows 回退进程内锁），`_run_slot` 在锁内执行完整流程；`to_thread` 获取与释放，避免阻塞事件循环。

### 2. 自动发布绕过账号暂停、失败退避与平台并发槽

- 自动发布只检查当日状态，不检查 `account_state` 的限流暂停与 `publish_queue` 的失败退避；生成前和发布前均未阻断，也不使用平台并发信号量。
- 修复：生成前与发布前都检查 `_publish_block_reason`；发布包进 `publish_queue.platform_publish_slot(platform)`；新增 `publishing/publish_outcomes.py` 统一把发布结果映射为账号限流暂停、平台失败退避与成功清理，`common.py` 单稿/批量/分发发布与 `daily.py` 自动发布共用。

### 3. 验证

- 新增 `tests/test_publishing_daily.py` 用例：限流暂停跳过且不生成、失败退避跳过、并发两次自动发布只生成并发布一次（另一条 skip）、限流失败后账号暂停与退避生效。
- 定向：`pytest -q tests/test_publishing_daily.py` → **18 passed**；发布域全量 `pytest -q tests/test_publishing_*.py` → **142 passed**；改动文件 `ruff check`、`py_compile`、`git diff --check` 通过。

### 4. 部署验证

- 提交 `939a31172` 已推送 GitHub / Gitee / GitCode 三端 main。
- 服务器 `/opt/harbor` 拉取至 `939a311`，`systemctl restart harbor` 后 `active`，Gateway 日志 `Application startup complete` 无异常；`https://harbor.badhope.top/health` 返回 200 `{"status":"healthy","service":"harbor-gateway"}`，首页 200 标题 `Harbor · 内容港`。

## 六、批量写稿任务启动竞态与取消清理（2027-01-01）

### 1. 刚创建的批量写稿任务会被误判为“服务重启中断”

- `assist_batches.create_batch()` 先持久化 `status=running`，路由随后才调用 `start_batch_task()` 把任务登记进 `_ACTIVE_IDS`。在此期间任何并发读取（前端轮询 `GET /assist/batches/latest`、`GET /assist/batches/{id}` 或另一个创建请求的重复检查）都会看到“running 但不在 `_ACTIVE_IDS`”，被 `_mark_stale_failed()` 误判为重启遗留并标记失败；随后调度任务看到状态已失败直接退出，合法任务永久丢失，页面显示“服务重启导致批量任务中断”。
- 修复：创建时在 `_LOCK` 内登记 60 秒调度宽限期 `_PENDING_DISPATCH`，`_mark_stale_failed()` 对宽限期内的新任务不做陈旧判定；`start_batch_task()` 在创建 asyncio 任务前清除待调度标记并登记 `_ACTIVE_IDS`，创建任务失败时回滚；超过宽限期仍未调度的任务（如进程重启或请求异常取消）仍会转为失败，不会永久阻塞新批次。
- 顺带修复：`run_batch` 被取消时只把批次总状态改为 failed，未完成条目仍停留在 `pending/running`；现同步把全部未完成条目标记失败并写入完成时间与原因。

### 2. 回归测试与验证

- 新增 3 个用例：创建后立即读取/查询最新批次仍为 running 且重复创建返回冲突；超过调度宽限期后未调度批次转为失败；批次任务被取消后所有未完成条目同步失败。
- 定向 `pytest -q tests/test_publishing_assist_batches.py` → **7 passed**；发布域全量 `pytest -q tests/test_publishing_*.py` → **145 passed**；`ruff check`、`py_compile`、`git diff --check` 通过。

### 3. 部署验证

- 提交 `ae116bc41` 已推送 GitHub / Gitee / GitCode 三端 main；服务器 `/opt/harbor` 拉取至 `ae116bc`，`systemctl restart harbor` 后 `active`。
- 线上 `https://harbor.badhope.top/health` 返回 200 `{"status":"healthy","service":"harbor-gateway"}`，首页 200 标题 `Harbor · 内容港`。

## 七、协作与调度状态竞态深查（2027-01-01）

### 1. 分发矩阵创建可产生重复子稿并丢失矩阵条目

- `collab.create_distribution()` 在 `_LOCK` 外读取分发矩阵、计算已有平台与 entries，只有写回阶段持锁。两个并发请求（双击、重试、多标签页）都会读到仅含根稿的旧矩阵，各自创建同一平台子稿并互相覆盖 `distributions/{root}.json`，留下一个孤儿稿件且矩阵只记录其中一个。
- 修复：把矩阵读取、根稿检查、平台去重、子稿创建与矩阵写回全部放进 `_LOCK` 临界区；重复请求会在锁内看到已创建的平台并复用同一子稿。

### 2. 批量发布运行状态与取消请求存在读改写竞态

- `start_batch_run` / `update_batch_run` / `mark_batch_cancel` / `clear_batch_cancel` 对 `distributions/{root}.run.json` 与 `.cancel` 做无锁读改写。批量发布结束写回 `status=completed` 与用户点击取消写回 `cancel_requested=true` 并发时，后写者会用旧快照覆盖前者，导致运行状态回退为 `running` 或取消标记丢失。
- 修复：统一在 `_LOCK` 内完成运行状态读改写与取消标记/取消文件操作，`finish_batch_run` 复用加锁后的 `update_batch_run`，保证取消标记与终态都保留。

### 3. 每日自动发布日期参数未校验，可被路径穿越利用

- `daily._local_date()` 对调用方传入的 `date` 原样返回，该值直接拼进 `automation/runs/{date}/`、`automation/assets/{date}/` 与槽位锁相关路径。传入 `../../...` 或非规范日期可越界写入或读错状态目录。
- 修复：严格按 `YYYY-MM-DD` 解析并回写格式校验，拒绝路径分隔符、非补零日期、非法日历日期；`run_daily_publishing` 在任何状态读写前即抛 `ValueError`。

### 4. 回归测试与验证

- 新增 4 个用例：并发 `create_distribution` 只生成一个 CSDN 子稿；取消标记在 `finish_batch_run` 后保留；`_local_date` 拒绝路径穿越/非法日期；`run_daily_publishing` 非法日期在 I/O 前拒绝。
- 发布域全量 `pytest -q tests/test_publishing_*.py` → **149 passed**；改动文件 `ruff check`、`py_compile`、`git diff --check` 通过。

### 5. 部署验证

- 提交 `a645b3f13` 已推送 GitHub / Gitee / GitCode 三端 main；服务器 `/opt/harbor` 拉取至 `a645b3f`，`systemctl restart harbor` 后 `active`。
- 线上 `https://harbor.badhope.top/health` 返回 200 `{"status":"healthy","service":"harbor-gateway"}`，首页 200 标题 `Harbor · 内容港`。
