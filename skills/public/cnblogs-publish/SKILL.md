---
name: cnblogs-publish
description: Use this skill to publish, update, verify, or list CNBlogs (博客园) articles through the admin API with full editor fields (summary, slug, tags, collections, featured image, AIGC, homepage/RSS/comments, site category and homepage candidate for posts). Use when the user asks to 发博客园/同步文章到博客园/更新博客园文章/复检博客园文章/上传图片到博客园图床.
---

# 博客园发布（cnblogs-publish）

通过博客园新版后台接口（`https://i.cnblogs.com/api/*`）完成发布、更新、图片上传与复检。一次请求即可写入标题、Markdown 正文、摘要、slug、标签、合集、个人分类、题图、AIGC 声明、权限、评论、RSS、博客主页显示、首页候选和网站分类，不依赖 MetaWeblog。

**默认发布「文章」（`postType=2`）。** 只有显式指定 `--type post`（或在 JSON 里写 `"type": "post"`）才发布为「随笔」（`postType=1`）。

## 重要：文章与随笔的博客园服务端限制

博客园服务端对两种内容类型有硬限制，工具不会静默丢弃字段：

| 字段 | 文章 `postType=2` | 随笔 `postType=1` |
| --- | --- | --- |
| 摘要、slug、标签、合集、题图、AIGC、评论、RSS、主页显示、权限 | 支持 | 支持 |
| 首页候选区 `inSiteCandidate`、网站分类 `siteCategoryId`、原创精品 `inSiteHome` | **不支持**；提交会返回“文章或日记不允许投稿到首页候选区” | 支持 |
| 个人分类 `categoryIds` | 后台文章个人分类通常为空 | 支持（如 AI Agent、Python自动化） |

所以：

- 普通发布用默认的 **文章**，脚本会在 `warnings` 里说明无法投稿首页候选区。
- 每日 SOP 要求 `inSiteCandidate=true` + 网站分类时，需要 **显式** 用 `--type post` 发随笔，或先向用户确认是否接受随笔形态；绝不能假装文章已投稿候选区。
- 草稿（`--draft`）不会保存首页候选/网站分类，发布时必须去掉 `--draft` 重新提交。
- 更新已有内容时不能切换文章/随笔类型，需新建。

## 登录会话

`login` 用 Playwright 打开博客园登录页，按人类节奏移动鼠标、输入和点击；成功后把 Cookie 保存到仓库外的会话文件（权限 600），后续命令只走普通 HTTP，不再启动浏览器。

```bash
export CNBLOGS_LOGIN_EMAIL="你的登录邮箱"
export CNBLOGS_LOGIN_PASSWORD="你的登录密码"        # 不要写进仓库或文章 JSON
python scripts/generate.py login
# 可选：--password-stdin 从标准输入读密码；--headed 有显示器时显示浏览器；--headless 强制无头
```

默认会话文件位置：优先 `CNBLOGS_SESSION_FILE`，其次 `$HARBOR_HOME/cnblogs/session.json`、当前目录 `.harbor/cnblogs/session.json`（或 `backend/.harbor/...`）、`~/.harbor/cnblogs/session.json`。可用任意命令的 `--session-file` 覆盖。

- 登录失效（401/跳转登录页）时脚本立即非零退出并提示重新 `login`，**不要反复重试登录**，避免触发风控。
- `login` 遇到可点击的阿里云滑块会拟人点击，最多 3 次；遇到 reCAPTCHA 图片验证会停止并报告需要人工处理。
- 无模型 / 无登录需求时，`publish --dry-run` 可以离线校验 JSON 和字段。

## 文章 JSON

```json
{
  "title": "文章标题",
  "content_md": "Markdown 正文（第一行不要再写标题）",
  "summary": "摘要",
  "slug": "my-article-slug",
  "tags": ["标签一", "标签二", "标签三", "标签四", "标签五", "标签六", "标签七", "标签八"],
  "collections": ["开源实战"],
  "categories": ["AI Agent"],
  "site_category": "人工智能/Agentic",
  "featured_image": "cover.png 或 https://img2024.cnblogs.com/...",
  "type": "article",
  "is_aigc": true,
  "access": "public",
  "display_on_home": true,
  "allow_comments": true,
  "rss": true,
  "in_site_candidate": false,
  "in_site_home": false,
  "password": "",
  "publish_at": null
}
```

- `title`、`content_md`（或 `content`/`postBody`）必填；正文第一行重复标题会被拒绝。
- `collections` 可写合集名称或 ID，`categories`、`site_category` 也支持名称/路径/IP；脚本会先查后台元数据再转成 ID，找不到会报错。
- `featured_image` 和正文里的本地图片路径（Markdown `![](...)` 或 HTML `<img src>`）会自动上传到博客园图床并替换成 `https://img2024.cnblogs.com/...`。相对路径按 JSON 文件所在目录解析。`--no-upload-local-images` 可关闭。
- 禁止代码仓库图床：`raw.githubusercontent.com`、`gist.githubusercontent.com`、`gitee.com` / `gitcode.com` 的 raw/blob 图片链接会被直接拒绝。
- `is_aigc` 默认 `true`；`display_on_home`、`allow_comments`、`rss` 默认 `true`；`access` 支持 `public`/`login`/`private`（或 0/8/268435456）。
- `update` 的 JSON 只需写要改的字段，其余保持原值；`publish --post-id <id>` 是整篇重新提交（从原文章补齐缺省字段）。

## 命令

```bash
python scripts/generate.py check                         # 校验会话与账号
python scripts/generate.py options                       # 列出合集、个人/网站分类
python scripts/generate.py publish --file article.json --strict
python scripts/generate.py publish --file article.json --draft
python scripts/generate.py publish --file article.json --strict --dry-run
python scripts/generate.py update --post-id 12345678 --file patch.json --strict
python scripts/generate.py verify --post-id 12345678 --strict
python scripts/generate.py verify --post-id 12345678 --strict --browser   # 浏览器检查 naturalWidth（需 Playwright + Chromium）
python scripts/generate.py upload-image --file cover.png
python scripts/generate.py list --type article --limit 10
python scripts/generate.py audit --type article --limit 10            # 审计最近内容的 SOP 字段完整性
python scripts/generate.py audit --type article --limit 10 --fix      # 安全补齐 RSS、主页显示和评论开关
python scripts/generate.py delete --post-id 12345678     # 仅清理测试内容
```

`--strict` 按每日 SOP 校验：摘要、slug、6-10 个标签、合集、题图、AIGC、允许评论、RSS、主页显示、正文至少 2 张图；随笔/`--type post` 还要求网站分类、`in_site_candidate=true` 和约 300 字以上正文。`publish`/`update` 默认发布后自动 `verify`，可用 `--no-verify` 关闭。

## 发布后复检

`verify` 会重新读取后台详情并检查：

- `isPublished=true`、`isDraft=false`、公开访问、Markdown 正文；
- `--strict` 时检查摘要、slug、标签数量、合集、题图、AIGC、主页显示、评论、RSS；随笔检查网站分类与首页候选；
- 公开页（`https://www.cnblogs.com/badhope/...`）HTTP 200、标题存在，正文第一行不重复标题；题图存在时检查 `og:image` 与 `featuredImage` 一致；
- `--strict` 时检查正文里的每张图片都出现在公开页；所有正文图片必须是博客园图床 URL，并逐张 HTTP 检查可访问；禁止仓库直链；
- `--browser` 时用浏览器检查 `#cnblogs_post_body img` 的 `complete` 和 `naturalWidth > 0`。
- 新文章刚发布时公开页可能短暂 404，复检会自动重试最多 4 次（约 4.5 秒）；仍失败才报失败。

`audit` 会扫描最近的文章/随笔，报告缺失的 SOP 字段；带 `--fix` 时只自动补齐安全的开关类字段（RSS、博客主页显示、评论），不会改动正文、标题、摘要或分类。

## 输出与错误

- 成功：stdout 输出 JSON（含 `post_id`、`url`、`edit_url`、`fields`、`uploaded_images`、`warnings`；带复检时含 `verification`），退出码 0。
- 失败：stderr 输出 `error: ...`，退出码非零；登录失效、字段校验不通过、博客园 API 拒绝都会原样报出。
- 不要把 Cookie、密码、会话文件内容写进仓库、文章或日志。

## 边界

- 本技能只处理博客园内容发布与复检，不负责写稿/选题；每日 SOP 与账号密码只放在私有目录 `/home/user/Doubao/chats/38455664538429954/harbor-private/playbooks/cnblogs.md`，不提交到公开仓库。
- `delete` 只用于清理测试内容或用户明确要求删除的内容，禁止定时任务或自动流程删除已发布正式文章。
- 定时任务中运行时不会有人工交互，遇到登录失效、字段冲突或校验失败必须直接失败并报告，不能停下来等待确认；建议为定时任务配置自定义智能体、只勾选必要技能/工具，并设置最大运行次数、截止时间和失败通知。
- `verify --browser` 和 `login` 需要 Playwright；普通发布/更新/复检只用 Python 标准库。
- 图片上传接口为 `https://upload.cnblogs.com/v2/images/cors-upload`（multipart：`image`、`app=blog`、`uploadType=2`）。