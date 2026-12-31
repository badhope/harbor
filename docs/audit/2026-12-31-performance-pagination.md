# 第五波优化审计：发布记录分页、首屏懒加载与并发锁清理（2026-12-31）

本轮围绕“继续完善优化”做运行期审计，重点检查真实使用上限、首屏资源体积、长驻进程资源释放与前端无障碍/模块边界；不改变已有发布流程与线上业务数据。

## 发现与处理

| 编号 | 发现 | 处理 | 验证 |
| --- | --- | --- | --- |
| C1 | 发布记录接口只有 `limit` 没有 `offset`，也没有 `total`；前端固定拉 30 条且页签计数取已加载条数，记录超过 30 条后页签计数会封顶、旧记录无法查看；发布记录页副标题还误用空状态文案 | `store.py` 新增 `list_publications_page` / `list_all_publications`；`GET /publications` 支持 `offset` 并返回 `total/limit/offset`；前端改用 `useInfiniteQuery` 累积分页、显示“已加载 / 总数”、在还有旧记录时展示“加载更早的发布记录”按钮；增加真实副标题文案与中英文 i18n；运营系统状态改用全量发布记录统计，不再截断在 500 条 | 新增路由测试覆盖 35 条记录的三页切片、越界 offset、用户隔离、非法 limit/offset；线上 `limit=10&offset=0/10/20/30` 返回 total=26，切片 10/10/6/0；运营 `publications_total=26` |
| C2 | `publishing-workbench.tsx` 静态导入全部页签、弹窗与编辑器；`draft-editor.tsx` 静态导入 AI 写作弹窗；`publishing-overview.tsx` 同时承载流程卡导致编辑器也被动加载概览代码 | 拆出 `publishing-flow.tsx`；工作台用 `next/dynamic` 懒加载稿编辑器、账号卡、发布记录、互动收件箱、运营复盘、概览及全部弹窗，只在对应页签激活或弹窗打开时挂载；AI 写作弹窗改为打开后才加载；增加加载骨架与页签无障碍属性（`aria-controls`、`tabIndex`、`tabpanel`）及方向键/Home/End 切换 | 本地生产构建发布页初始块从 24 块 1771.5 KB 降到 24 块 1602.5 KB（减少 169 KB，约 9.5%），`react-loadable-manifest` 生成 25 个异步入口；线上浏览器首屏 35 个 chunk，切到平台账号 36、发布记录 37、打开批量弹窗 38，证明按需加载生效 |
| C3 | 发布互斥锁 `_PUBLISH_LOCKS` 用普通 dict 按 `user:draft` 永久累积，长驻服务会缓慢泄漏锁对象 | 改为 `weakref.WeakValueDictionary`，等待/发布期间由调用栈持有强引用，结束后自动回收；保留同 key 并发共享同一把锁 | 新增测试验证同 key 复用同一把锁，释放并 GC 后字典条目清除 |
| C4 | 媒体库列表连续调用三次 `sort`，前两次排序结果被最后一次覆盖；运营概览用 `limit=500` 拉取发布记录 | 合并为一次 `(favorite, created_at)` 降序排序；运营概览改用 `list_all_publications` 做全量统计 | 发布域全量测试通过；线上运营接口 `publications_total=26` |
| C5 | 四个参考项目 `gap.md` 仍保留“P2（待做）”“未做：多账号别名隔离”等与后续收口相矛盾的过期表述 | 统一改为“已收口/已完成”，逐项标明后续轮次实际落地内容；社交平台拆分说明更新为已完成的包级拆分 | 文档扫描无残留“待做/未做”矛盾项 |

## 验证与部署

- 后端：`ruff check app/publishing app/gateway/routers/publishing tests/test_publishing_router.py` 通过；`pytest tests/test_publishing_*.py tests/test_netease_music.py -q` → **135 passed**。
- 前端：`npx tsc --noEmit -p tsconfig.json`、改动文件 ESLint、`pnpm build` 通过。
- 提交：`9d6c0eb2c feat(publishing): paginate publication history and release publish locks`、`ae75a57a3 perf(publishing): lazy-load workbench panels and add history pagination UI`；已推送 GitHub / Gitee / GitCode 三端并部署到 `1.15.52.23:/opt/harbor`。
- 线上：重新构建并重启 `harbor` 后 `/health` 200；真实接口分页与总数核对通过；真实浏览器验证键盘切换页签、面板 `aria-controls`/`tabpanel` 关联、懒加载 chunk 递增、发布记录页文案/26 条总数与批量弹窗正常打开。截图：`screenshots/harbor-publishing-history-2026-12-31.png`。
