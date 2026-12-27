# Harbor 全仓代码审计与旧兼容清理（2026-12-27）

## 审计范围与方法

- 代码规模：后端 `backend/app` + `backend/packages` 1126 个 Python 源码文件，前端 `frontend/src` 869 个文件；重点核对自研发布域（`backend/app/publishing/` 约 9.3k 行、`backend/app/gateway/routers/publishing.py`、`frontend/src/core/publishing`、`frontend/src/components/workspace/publishing`），并扫描全仓兼容层、旧品牌、旧路由与死代码。
- 静态检查：`ruff check app packages tests` 全仓；前端 `eslint`（发布域与全仓配置）与 `tsc --noEmit`；前端 `tsc --noUnusedLocals --noUnusedParameters` 检查未使用符号。
- 调用关系：发布域模块导入图、后端 publish 路由 28 个端点与前端 `core/publishing/api.ts` 逐一核对；发布域顶层函数/类符号检查外部引用；后端发布域测试 51 项全量通过。

## 本次清理的实际改动

1. **删除停用的 CSDN 三连死代码**：用户决定跳过后，移除 `_CSDN_TRIPLE_ENABLED`、`_CSDN_ARTICLE_URL_RE`、`_extract_csdn_article_links`、`_triple_csdn_article` 及 `_csdn_dm_reply` 里的三连分支和 `tripled` 返回字段；互三类私信只走短句回复，不再保留“以后可能用”的失效兼容壳。
2. **删除无消费者的旧别名**：移除 `app/gateway/knowledge_scope_admission.py` 的 `RAGFLOW_KNOWLEDGE_SEARCH_PROVIDER` 旧导入别名，测试改用规范名 `RAGFLOW_KNOWLEDGE_TOOL`（直接从 `harbor.knowledge.providers` 导入）。
3. **全仓 lint 清零**：清理 10+ 个未使用导入（后端测试与工具模块），修复 2 处超长行；`ruff check app packages tests` 通过。`backend` 发布域文档与注释去除 legacy 描述。
4. **前端检查**：`frontend` 发布域 ESLint 通过（exit 0），`tsc --noEmit` 通过（exit 0）；全量 `--noUnusedLocals --noUnusedParameters` 仅剩生成的 `src/components/ai-elements/prompt-input.tsx` 模板未使用导入与 2 个测试变量，不属本程序自研代码，按 `frontend/AGENTS.md` 生成的 ui/ai-elements 不手改。
5. **发布域无死导出**：`core/publishing/api.ts` 的 28 个导出函数、`components/workspace/publishing` 的全部组件均有页面/测试消费者；后端 publish 路由与前端 API 调用一一对应，无未调用旧接口、无旧品牌残留（`xingji`/`星际`/`moneyhelper`/`题小星` 均未出现在代码中）。

## 旧兼容审计：区分“必须保留”与“已删无意义”

全仓（`backend/app`、`backend/packages/harness`、`frontend/src`）共有 1045 处 legacy/deprecated/兼容相关命中，逐项分类后**大量属于真实数据升级/上游协议兼容，不能删除**，例如：

- `/api/assistants` 兼容路由：LangGraph SDK `useStream` 初始化时实际调用 `assistants.search()/get()`，不是死接口；
- `json_compat.py`、SQLite/Postgres 数据迁移、旧 checkpoint 数据迁移、旧 password hash（v1）升级：当前部署已有数据仍可能遇到，保留；channel `store.json`/`runtime-config.json` 一次性导入已在第二轮按“无老用户”删除；
- `model_content_compatibility_middleware`、provider dialect/thinking 兼容：上游模型真实行为差异所必需；
- `MetaWeblogAdapter` 及前端 MetaWeblog 账号弹窗：WordPress/Typecho/Halo 平台的真实发布适配器，有路由与测试消费者，不是死兼容；
- 前端 `allowLegacyLive`/`legacyReferences` 等：历史会话/草稿数据读取兼容，删掉会破坏已有会话显示。

真正无消费者的旧别名与停用功能的残留代码已按上面第 1、2 项删除；其余保留项均附有使用方或数据升级路径。

## 验证结果

- `backend/.venv/bin/ruff check app packages tests`：通过（0 error）
- `backend/.venv/bin/python -m pytest tests/test_publishing_*.py -q`：51 passed（发布域 5 个测试文件）
- `frontend/node_modules/.bin/eslint src/core/publishing src/components/workspace/publishing src/app/workspace/publishing --ext .ts,.tsx`：通过
- `frontend/node_modules/.bin/tsc --noEmit`：通过
- 服务器 Harbor `systemctl is-active harbor`：active，代码同步部署。

## 未做/边界

- 未对 1126 个 Python 文件逐行重写；采用全仓静态检查 + 发布域调用关系核对 + 全仓兼容标记分类清理，避免误删真实迁移兼容与上游协议适配。
- 前端生成目录 `src/components/ui`、`src/components/ai-elements` 按仓库规范不手改。
- 部分历史 `.pyc`/`__pycache__` 属本地缓存不入库。


## 第二轮深挖：按“没有老用户”继续删除旧数据兼容（2026-12-27）

用户明确 Harbor 没有老用户，不需要为历史用户数据保留迁移/兼容壳。逐项核对线上数据布局（用户 memory.json 已是摘要 + agents/__default__ facts；仓库根目录已有 config.yaml 和 skills/）后，第二轮实际删除：

1. **删除 IM 渠道旧 JSON 一次性导入整套代码**：
   - `app/channels/store.py`：移除 `SqlChannelStore.import_legacy_json()`、`legacy_path`、`_legacy_binding()`、`_rename_migrated()`、`MIGRATED_SUFFIX`、`_stamp()`；SQL store 只保留数据库读写与 `channels_dir`（用于同目录渠道状态文件），`memory` 模式继续用 `JsonChannelStore` 当前读写。
   - `app/channels/runtime_config_store.py`：移除 `SqlChannelRuntimeConfigStore.import_legacy_json()`、`legacy_path`、`_read_legacy_file()`、`_remove_legacy_file()`；`ChannelService` 启动时不再调用旧导入。
   - 仓储层同步删除只服务旧导入的 `insert_missing()`、`count()` 与导出的 `IMPORT_BATCH_SIZE`，避免留下死方法；对应旧导入测试全部移除，保留当前 JSON/SQL 契约与多副本测试。
2. **删除无老用户后不需要的旧配置/目录兼容**：
   - `config/app_config.py` 删除 `_legacy_config_candidates()` 和 monorepo backend/仓库根 config.yaml 回退，只按显式路径、环境变量、项目根目录解析。
   - `config/extensions_config.py` 删除 legacy backend/仓库根与 `mcp_config.json` 回退，只读取项目根 `extensions_config.json`。
   - `config/skills_config.py` 删除 `_legacy_skills_candidates()`，只使用配置路径、`HARBOR_SKILLS_PATH` 或项目根 `skills/`。
   - `config/paths.py` 删除 SHA-1 旧用户桶迁移 `_legacy_safe_user_id()`；`prepare_user_dir_for_raw_id()` 只返回当前 SHA-256 安全 ID，不再搬旧目录。
   - `config/database_config.py` 删除旧扁平键 `checkpoint_delta_snapshot_frequency` 的旧键迁移校验器。
   - `gateway/routers/uploads.py`、`project_documents.py` 删除 `max_file_count` / `max_single_file_size` 旧上传配置键回退。
3. **文档同步**：更新 `backend/docs/CONFIGURATION.md`、`docs/guide/deployment.md` 中关于旧 JSON 导入、旧配置回退和旧上传键的描述；`docs/audit/publishing-workbench-gap.md` 保留历史指针。
4. **验证**：本轮受影响测试 541 passed / 9 skipped（渠道存储、运行时配置、上传、路径、配置版本、doctor、发布域等），补充配置/存储测试 164 passed / 1 skipped；`ruff check app packages tests` 全仓 0 error。第二轮合计约 1100 行旧代码/旧测试删除（新增/改写 91 行）。

### 仍保留的兼容项（当前实现真实依赖，不按老用户兼容删）

- LangGraph 前端 SDK `useStream` 实际调用的 `/api/assistants` 兼容路由（当前协议依赖）。
- 上游模型方言/thinking 兼容中间件（当前模型协议差异）。
- 前端会话/草稿 `legacyReferences` 等当前 UI 数据读取路径、`MetaWeblogAdapter` 当前平台适配器。
- 其余存储格式升级（如 HarborMem JSON→Markdown 自动迁移）仍保留在存储内部，线上当前数据已是新格式，未在本次改动中触碰；后续若确认不需要迁移历史格式，可继续拆掉对应迁移分支与旧迁移测试。
