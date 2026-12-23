---
name: cnblogs-publish
description: Use this skill to publish, update, list, or upload images to a CNBlogs (博客园) blog through its MetaWeblog API. Use when the user asks to 发博客园/同步文章到博客园/更新博客园文章/上传图片到博客园图片库.
---

# 博客园发布（cnblogs-publish）

通过博客园官方 MetaWeblog XML-RPC 接口发布和更新文章，不依赖浏览器，也不需要安装额外 Python 包。

## 凭据

先在博客园后台开通 **设置 → 其他设置 → 允许 MetaWeblog 博客客户端访问**，取得：

- MetaWeblog 地址：`https://rpc.cnblogs.com/metaweblog/<博客地址名>`
- MetaWeblog 登录名（不是邮箱）
- MetaWeblog 访问令牌（不是登录密码）

把凭据放进环境变量，**不要写进文章 JSON 或提交到仓库**：

```bash
export CNBLOGS_BLOG_NAME="badhope"                 # 用这个自动拼 endpoint
# 或者显式指定：
# export CNBLOGS_METAWEBLOG_ENDPOINT="https://rpc.cnblogs.com/metaweblog/badhope"
export CNBLOGS_METAWEBLOG_USERNAME="你的 MetaWeblog 登录名"
export CNBLOGS_METAWEBLOG_TOKEN="你的 MetaWeblog 访问令牌"
```

## 文章 JSON

```json
{
  "title": "文章标题",
  "content_md": "Markdown 正文",
  "tags": ["标签一", "标签二"],
  "categories": ["后端"]
}
```

- `content_md` 必填；脚本会自动在 `categories` 中加入 `[Markdown]`，避免博客园把 Markdown 当纯文本渲染。
- `categories` 省略时，沿用旧适配器行为，把 `tags` 同时当作分类。
- 图片不要引用 Git 仓库直链；先用 `upload-image` 上传到博客园图片库，再把返回 URL 写进正文。

## 命令

先检查连通性和凭据：

```bash
python scripts/generate.py check
```

发布 / 更新：

```bash
python scripts/generate.py publish --file article.json
python scripts/generate.py publish --file article.json --draft
python scripts/generate.py update --post-id 12345678 --file article.json
python scripts/generate.py publish --file article.json --dry-run   # 只校验结构，不发请求
```

上传图片：

```bash
python scripts/generate.py upload-image --file cover.png
```

列出最近文章：

```bash
python scripts/generate.py list --limit 10
```

成功时 stdout 输出 JSON（含 `post_id`、`url`、`edit_url`），失败时 stderr 输出 `error: ...` 并返回非零退出码；脚本不会打印访问令牌。

## 边界

- MetaWeblog 不覆盖博客园后台所有字段（封面、摘要、slug、合集、AIGC 声明等）。如果任务要求这些字段，用浏览器控制补齐，并先用 `check` 确认账号状态。
- 不要把 MetaWeblog 访问令牌、Cookie 或浏览器会话写进仓库或日志。
