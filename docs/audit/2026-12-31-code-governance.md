# 2026-12-31 代码治理与模块化审计

## 目标

检查 Harbor 计划完成情况，对已有代码做全量审计、旧内容清理、模块化拆分与测试/线上验收。

## 结论

- `docs/reference/PLAN.md` 无残留 `[~]`/未勾选计划项；第三波收口继续有效。
- 发现并修复 1 个真实缺陷：`publishing.py` 中 `create_draft_record` 重复 `@router.post("/drafts")` 装饰器。
- 完成 4 组模块化拆分（详见 `docs/reference/AUDIT.md` 第四波 B1–B3）。
- 更新 2 处陈旧文档（根 `README.md`、`docs/guide/publishing.md`）。
- 复核疑似死代码：全部有真实调用，未误删。

## 验证

- `ruff check` 通过；发布域 `pytest tests/test_publishing_*.py tests/test_netease_music.py` → `133 passed`。
- 前端 `tsc --noEmit`、改动文件 ESLint、`pnpm build` 通过。
- 拆分前后发布路由方法+路径集合一致（65 个唯一端点，缺失 0、新增 0）。
- 代码提交 `be1b72802` 三端同步并部署；线上 `/health` 200；真实接口与浏览器复验无回归。
- 浏览器复验发现桌面侧栏展开时六页签文字被截断，提交 `2fd7fbfb7`、`a648f2282` 收紧页签图标/间距/字号并三端同步，重新构建部署后 `/health` 200，线上刷新确认六页签完整显示，截图 `screenshots/harbor-publishing-workbench-tabs-2026-12-31.png`。
