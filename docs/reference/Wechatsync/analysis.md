# Wechatsync 逐文件对照笔记

- 仓库：`wechatsync/Wechatsync`，commit `f6ff0b0`，GPL-3.0（只借设计，不拷代码）
- 形态：Chrome 扩展 + `@wechatsync/core` 适配器包 + CLI + MCP server，覆盖 29+ 平台，支持文章/图片/草稿、MCP/CLI 同步。

## 核心文件

| 参考文件 | 行数 | 做了什么 | Harbor 对照 |
| --- | --- | --- | --- |
| `packages/core/src/adapters/types.ts` | 189 | 定义 `PlatformAdapter`：meta/preprocessConfig/init/checkAuth/publish/uploadImage/getCategories/getDrafts/update/delete；`PreprocessConfig` 把平台差异声明为开关（outputFormat、removeIframes、processLazyImages、convertTablesToText 等） | `adapters/base.py` 只有抽象 `check_account/get_options/preflight/publish/verify`，缺少可选 `upload_image/get_drafts/update/delete` 与内容预处理策略 |
| `packages/core/src/adapters/registry.ts` | 148 | 按平台 id 注册/缓存适配器实例，提供 `getPreprocessConfig/platformIds` | `registry.py` 用静态 dict 注册 4 个适配器，无实例生命周期与每平台预处理配置 |
| `packages/core/src/adapters/code-adapter.ts` | 387 | API 适配器公共基类：header 规则生命周期、get/postForm/postMultipart、`processImages(content, uploadFn, {skipPatterns,onProgress})` 同时支持 Markdown/HTML 图片并回退原 URL | Harbor 各适配器各自实现图片/封面处理；无统一正文图片上传接口与跳过域名规则 |
| `packages/core/src/adapters/platforms/csdn.ts` | 395 | 通过 `bizapi.csdn.net` 的 HMAC-SHA256 签名 API 保存草稿；`processImages` 走 OBS 直传签名；只返回草稿 URL | Harbor CSDN 适配器走完整编辑器 UI（约 1500 行），选项/专栏/标签/封面/预约更全，但无 API 快速草稿与正文图片上传路径 |
| `packages/core/src/adapters/platforms/juejin.ts` | 602 | 先取 CSRF token；正文 Markdown 图片经 ImageX（Apply/Upload/Commit/GetUrl）上传；封面单独上传；调 `article_draft/create`，默认只保存草稿 | Harbor 掘金适配器走 UI 发布面板（分类/标签/专栏/话题/封面），无 ImageX 直传与 API 草稿快速路径 |
| `packages/core/src/adapters/platforms/cnblogs.ts` | 311 | 取 XSRF-TOKEN；`processImages` 走博客园 `cors-upload`；调 `i.cnblogs.com/api/posts` 创建草稿（postType=2 文章、isPublished=false、isDraft=true） | Harbor 博客园适配器直接复用 `cnblogs.py`，已支持发布与回读；可对照文章/随笔字段与图片上传细节 |
| `packages/core/src/lib/markdown-to-draft.ts` | 173 | Markdown/HTML 保存为草稿的字段拼装，标题/摘要/正文/封面映射 | Harbor `daily._build_draft_fields` 与各适配器 `_fill_form` 各自拼装 |
| `packages/core/src/lib/markdown-image-upload.ts` | 90 | 从 Markdown 提取/替换图片并上传，统一进度回调与失败回退 | Harbor 无共享实现；博客园有单独图片上传 |
| `packages/extension/src/adapters/index.ts` | 665 | 扩展侧注册全部适配器、带超时和统计的发布包装；私有适配器用 glob 动态加载 | Harbor `registry.py` 是静态注册，无适配器级统计/超时封装 |

## 值得学

1. **每平台预处理策略显式化**：平台差异用声明式配置表达，不在正文处理里写隐式分支。
2. **适配器薄接口 + 可选能力**：草稿、图片上传、分类、删除、更新都是可选方法，调用方按能力判断。
3. **正文图片统一上传**：URL/HTML 双格式提取、跳过平台图床域名、进度回调、失败保留原 URL。
4. **API 优先、UI 兜底**：CSDN/掘金用签名 API/草稿 API 保存基础稿，再按需进入编辑器补全发布选项；Harbor 目前全 UI，速度慢且易受编辑器改版影响。
5. **每平台能力声明**：`capabilities` 在 meta 中显式列出（article/draft/image_upload/categories/tags/cover）。

## 不照搬

- 不引入 Chrome 扩展运行时与 TypeScript 适配器源码。
- 不照抄 CSDN API 固定 key/secret（属于第三方客户端常量，安全边界不清，Harbor 只走已登录浏览器会话）。
- 不为了“统一”把 Harbor 已实现的严格预检、预约发布、回读复验降级成只保存草稿。