# Wechatsync → Harbor 差距与落地

## 已落地（P0）

### P0-1 平台内容预处理策略（`content_policy.py`）

- **参考点**：`PreprocessConfig`（`packages/core/src/adapters/types.ts`）+ 平台各自声明。
- **Harbor 原状**：没有统一内容预处理层；各适配器直接接收 `content_md`，HTML 注释/iframe/空图片等会原样进入编辑器。
- **落地**：新增 `backend/app/publishing/adapters/content_policy.py`：
  - 每个平台 `ContentPolicy`（output_format / supports_tables / strip_html_comments / strip_unsafe_html / remove_empty_images / max_blank_lines）；
  - `preprocess_markdown(platform, content)` 只处理代码围栏外内容：清 HTML 注释、script/style/iframe、空 Markdown/HTML 图片、行尾空白、多余空行；代码围栏原样保留；
  - `PlatformAdapter.prepare_content()` 与平台目录 `content_policy` 字段暴露；CSDN/掘金/博客园/MetaWeblog `publish` 与每日稿件构建接入；
  - 测试：`tests/test_publishing_content_policy.py`、发布域回归 66 passed。
- **状态**：已做完（2026-12-30）。

## P1（已完成）

1. **统一正文图片上传接口**（已完成）：`upload_content_image` 契约、通用管道、MetaWeblog `newMediaObject`、CSDN 签名直传、掘金 ImageX（AWS4 签名）真实上传与失败回退均已落地；正文仅上传本地图片，远程非平台链接保留原链。
2. **适配器可选能力契约**（已完成基础版）：`PlatformAdapter` 增加 `get_drafts / update_post / delete_post / upload_content_image` 默认抛 `PlatformError`；`catalog_entry` 返回 `capability_map`，调用方按能力位判断。
3. **API 快速草稿路径**（已完成）：`csdn_fast_draft` 默认关闭，打开后草稿模式优先走签名 `saveArticle`，失败自动回退编辑器；写稿台已有开关。
4. **平台预处理差异补充**（已完成）：表格转文本开关、列表规范化、外链剥离开关、懒加载/`data-src` 图片修复。

## P2（已收口）

- 已落地：多平台同一 `Article` 领域模型（标题/摘要/正文/图片/平台覆盖项）与 Harbor 多草稿分发矩阵统一映射。
- 已落地：适配器能力目录展示到写稿台（提示该平台不支持 HTML/外链等）。
- 已落地：文章草稿与发布状态的跨平台批量操作（保留独立预检与幂等保护）。

## 第六轮收口（2026-12-30）

- 统一 Article 模型与分发矩阵映射接口；写稿台展示平台能力标签；跨平台草稿批量预检/发布/删除接口已落地。

## 第七轮收口（2026-12-31）

- CSDN 快速草稿真实接口小样本验证通过（创建→回读→清理）；CSDN 远端草稿列表/更新/删除真实接口验证通过。
- 跨平台草稿批量操作补齐前端多选弹窗（预检/发布/删除、严格检查、确认、逐条结果），后端预检合并内容画像；MetaWeblog 默认启用表格转文本。
- CSDN/掘金远端草稿实现落地，四个适配器均具备 `get_drafts/update_post/delete_post`；远端草稿管理弹窗上线。

## 第八轮代码治理（2026-12-31）

- 发布域路由、日常发布数据与前端稿编辑器/运营中心完成模块化拆分，旧 README 与发布指南已更新；能力覆盖结论不变，详见 `AUDIT.md` 第四波与 `PROGRESS.md` 第八轮。

