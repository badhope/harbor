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

## P1（部分完成）

1. **统一正文图片上传接口**（部分完成）：`upload_content_image` 契约、通用 `content_images.process_content_images`、MetaWeblog `newMediaObject` 真实上传与失败回退已完成；CSDN/掘金实际托管上传器待做。
2. **适配器可选能力契约**（已完成基础版）：`PlatformAdapter` 增加 `get_drafts / update_post / delete_post / upload_content_image` 默认抛 `PlatformError`；`catalog_entry` 返回 `capability_map`，调用方按能力位判断。
3. **API 快速草稿路径**：评估掘金 `article_draft/create` 已有（Harbor 已在用）与 CSDN `saveArticle` 直连可行性；只作为“快速保存草稿/失败兜底”，正式发布仍保留 UI 选项与回读，随后小样本实测。
4. **平台预处理差异补充**（已完成）：表格转文本开关、列表规范化、外链剥离开关、懒加载/`data-src` 图片修复。

## P2（待做）

- 多平台同一 `Article` 领域模型（标题/摘要/正文/图片/平台覆盖项）与 Harbor 多草稿分发矩阵统一映射。
- 适配器能力目录展示到写稿台（提示该平台不支持 HTML/外链等）。
- 文章草稿与发布状态的跨平台批量操作（仍保留独立预检与幂等保护）。