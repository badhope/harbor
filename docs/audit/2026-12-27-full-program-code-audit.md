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
- `json_compat.py`、SQLite/Postgres 数据迁移、channel `store.json`/`runtime-config.json` 一次性导入、旧 checkpoint 迁移、旧 password hash（v1）升级：老用户数据必须可读可迁移；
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
