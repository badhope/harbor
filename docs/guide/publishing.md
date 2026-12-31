# Publishing workbench

Open **Publishing** in the workspace sidebar (`/workspace/publishing`) to
manage drafts, configure publishing accounts, and publish with verification.
The page is the publishing-domain UI on top of the existing agent harness:
writing can still happen in chat with an agent or skill, scheduled runs still
use Scheduled tasks, and browser work still uses the browser tools.

## Page layout and visual flow

The page header keeps one line of description and two actions (publishing
profile and new draft). The main workbench has six tabs — **Studio**,
**Platform accounts**, **Publication history**, **Inbox**, **Operations**, and
**Overview** — each with a short label and count only. The overview tab holds
the draft split, recent activity, read-back verification rate, and platform
readiness visuals; Operations adds traffic review, automation runs, scheduled
tasks, resource packs, calendar, error statistics and report export; Inbox
lists synced engagement items for manual follow-up.

Studio is a single column: choose the current draft from the selector, then
edit in three steps (**Write**, **Publishing settings**, **Check & publish**).
The editor adapts to the selected platform: title, summary, tags, categories,
collections, cover image, visibility and platform-specific hints change per
platform (CSDN shows article type, original link and public/private visibility;
Juejin hides visibility, notes that articles are public, and lets you pick a
category and up to three account columns; CNBlogs keeps slug, site category
and its flags). The editor also shows a **From draft to live** strip (Draft →
Preflight → Publish → Verify) that follows the current draft's preflight result
and latest publication record. Drafts, publication records, dialogs, and inputs
use 16px-class body text, generous spacing, rounded surfaces, and a restrained
botanical motif in Harbor's paper-and-pine-green palette. All dialogs are
scrollable on short viewports and stack cleanly on mobile.

## Platforms and accounts

Four platforms are registered, and all implement account checks, options,
preflight, publishing, and post-publish verification:

- **CNBlogs** uses the server-side browser session and the bundled
  `cnblogs-publish` skill. The account strip reports whether the session is
  valid, which blog it belongs to, or the sanitized reason it is unavailable.
  If the session expired, sign in again on the server and refresh the strip.
  Publishing settings can save the post as a draft (`--draft`), set a post
  password, and schedule publication with `publish_at` (validated as ISO 8601
  in preflight). The draft flag is passed to both preflight and publish.
- **CSDN** uses the saved server-side browser session (`.harbor/csdn/session.json`).
  Opening Publishing settings automatically reads the account's columns from
  the real editor (falling back to core columns only when the live read fails;
  the button retries manually). The settings expose **article type** (original,
  repost, or translation) and **original URL**; reposts require a URL and
  translations warn when it is missing. Strict preflight requires a 10–256
  character summary, 6–8 tags, at least one column, a cover, valid original URL
  when applicable, and platform image-host URLs (repository raw links are
  rejected). Publishing enters the Markdown editor, types the title, clears the
  preselect tags, adds tags one by one, uploads the cover, sets
  summary/column/article-type/original-link/visibility, forces the GitCode
  backup option off, and verifies the public page after creation.
  Publishing settings also exposes every control in CSDN's publish dialog:
  **publish mode** (`publish` / `draft` / `scheduled`), creation declaration,
  article template, authorized repost/translation, VIP visibility, multi-platform
  publishing, GitCode backup (off by default), creation activity and topic
  (mutually exclusive; only available for original, public articles), and the
  creative declaration/template. **Save as draft** can omit tags, summary,
  column, or cover that are required for publishing; Harbor clicks CSDN's
  "Save as draft" button and reopens the editor to confirm the title. **Schedule**
  requires an ISO 8601 timestamp with timezone, later than now by at least four
  hours and no more than seven days, aligned to a 15-minute step; Harbor fills
  CSDN's scheduling dialog and reads back the chosen date/time before
  confirming. Immediate publish warns that `publish_at` is ignored. Preflight
  mirrors these rules and warns (then skips) activity/topic when the article is
  not original or not public.
- **Juejin** uses the saved server-side browser session (`.harbor/juejin/session.json`).
  Options are read live from Juejin's category API plus the account's own
  column list (`column/self_center_list`, paginated). Publishing settings shows
  categories as a single-choice select and account columns as selectable chips
  (up to three; no selection skips columns). Preflight checks the title, summary
  (up to 100 characters), 2–5 tags, a valid category, at most three columns, a
  cover (1200×675 recommended), and blocks repository raw links. Publishing
  creates a real draft through the API, completes the publish panel with
  category, tags, summary, cover uploaded to Juejin's image host, selected
  columns, and an optional creation topic (at most one, up to 60 characters,
  chosen from the live topic selector), then verifies the published article
  page. Juejin publishes articles publicly; private visibility is not
  supported.
- **Self-hosted blog (MetaWeblog)** works with WordPress, Typecho, Halo, and
  other MetaWeblog XML-RPC blogs. Choose **Configure account**, enter the
  XML-RPC endpoint, username, and application/login password. The password is
  encrypted on the server with Harbor's credentials cipher and never returned
  by the API or shown again in the UI; saving checks the connection first.
  Endpoints pointing at loopback, private, link-local, or reserved addresses
  are rejected; for a self-hosted blog on a private network, set
  `HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS=1` on the Gateway explicitly.
  Publishing settings can submit as a published post or draft
  (`metaweblog_post_status`) and pass an optional `publish_at` timestamp as
  `dateCreated`.

Platforms are listed only after they have a real account check, publish, and
read-back verification loop; there are no placeholder entries.

The page requires the `publishing:read` permission; saving, deleting,
publishing, credential changes, and re-checking require `publishing:write`.
Both permissions work with personal access tokens.

## Drafts and publication records

Create a draft from the header and pick its publishing platform in the editor.
The editor stores a Markdown body, summary, slug, tags, categories, visibility,
article type and original URL, a generic `platform_settings` map for
platform-specific switches and enums (CSDN publish mode, declaration, template,
activity/topic, multi-platform and GitCode flags; CNBlogs draft; Juejin topic;
MetaWeblog post status), plus CNBlogs-specific fields (collections, password,
type, AIGC declaration, featured image, site category, and other flags) that
are hidden for other platforms. `platform_settings` is persisted with the
draft, validated against an allowlist, and retained by version history. Switching platform resets platform-specific
fields such as article type and original URL. Saving sends the draft's current
revision; if another tab saved first, Harbor returns a conflict instead of
overwriting it.

**Publish** uses the draft's platform adapter. With strict checks enabled (the
default), the adapter validates required fields for that platform; CNBlogs
validates its daily SOP, CSDN enforces its column/tag/summary/cover rules,
Juejin enforces its category/tag/summary/cover rules, and MetaWeblog requires
title, body, summary, and tags while converting Markdown to HTML. Publication history keeps the platform,
post ID, links, warnings, verification result, and error message; status text
distinguishes saved drafts and pre-scheduled posts from immediate publishes,
and **Re-check** runs verification again without creating another post (it is
hidden for draft/scheduled records that have no public page yet). A failed publish is
recorded once and never retried automatically, so a timeout cannot create a
duplicate post.

## Version history

Every save stores a snapshot of the draft; Harbor keeps the newest 50
revisions per draft. **Version history** shows the list and a read-only
preview. Restoring an old version saves it as a new current revision instead
of overwriting history, and still checks `expected_revision` so another tab's
newer save is never clobbered. If the editor has unsaved changes, Harbor
saves them first so they remain available as a version before restoring.

## Preflight check

**Preflight check** runs the selected platform's dry-run checks without
uploading images, creating a publication record, or writing anything to the
platform, and shows either a pass or the individual failed checks and
warnings. It also checks the draft against your publishing profile: taboo
words in the title, summary, body, or tags are errors, and tags that match
none of your preferred tags raise a warning. The preflight result is cleared
as soon as the draft changes.

## Publishing profile

**Publishing profile** (top-right of the page) stores per-user preferences in
`publishing/profile.json`: voice/persona, taboo topics or wording, preferred
tags, and extra rules. Preflight reads it directly, and the
`publishing_profile` agent tool returns the same profile so agents and skills
can follow the same preferences. The publishing profile complements the
skill instructions; it does not replace them.

## Media library

**Media library** uploads images directly to the CNBlogs image host through
the bundled `cnblogs-publish` `upload-image` command. Supported formats are
png, jpg, jpeg, gif, webp, and bmp, up to 10MB each. Uploaded images can be
set as the cover or inserted at the end of the Markdown body. Publishing
settings also has a **Choose from media library** button next to the cover
field; selecting an image fills the cover URL and shows a preview. Deleting a
media record only removes Harbor's local record; it does not delete the
uploaded image from CNBlogs.

CNBlogs body and cover images must use CNBlogs image URLs; repository raw
links are rejected by the publishing skill. Publishing settings automatically
loads platform options on first open (CNBlogs collections/categories, CSDN
columns, Juejin categories and account columns, MetaWeblog categories); the
**Load platform options** button retries manually.


## AI writing assistant

The draft editor has an **AI writing** button beside the media library and
version history actions. It opens a dialog with three actions: generate a
complete draft from a topic or existing outline, polish the current Markdown
body, or extract a title, summary, and tags from the body. Results are only
previews until you click **Apply to editor**; saving the draft still creates
the version snapshot, and nothing is published automatically.

The assistant uses the model list in Harbor's `config.yaml` and automatically
falls back through each model's `fallbacks` and the remaining configured models
when a provider is rate-limited, times out, returns an error, or returns an
invalid response. API keys stay in `.env` and are never exposed by the API or
shown in the workbench; only the model's display name is shown with the
result. Draft, polish, and metadata prompts include the per-user publishing
profile (voice, taboos, preferred tags, extra rules), and taboo hits or
missing preferred tags are returned as writing notes.

## Streaming generation

The AI writing dialog uses `POST /api/publishing/assist/stream`, which returns
newline-delimited JSON events (`attempt`, `delta`, `done`, `error`) with proxy
buffering disabled. Draft responses stream the `content_md` field as it is
decoded from the model's JSON; polishing streams Markdown directly. If a model
fails before producing a usable result, the assistant emits another `attempt`
event for the next configured fallback model and resets the live preview. The
**Stop** action aborts the request and restores the form; aborted generations
are not counted in the usage ledger. The original non-streaming
`POST /api/publishing/assist` endpoint remains available for clients that do
not need streaming.

## Batch drafting

The AI writing dialog's **Batch drafts** action accepts up to four topics
(one per line) plus a shared brief. Creating a batch persists a job under
`publishing/assist_batches/` and runs the topics sequentially in the
background through the same model fallback chain, profile rules, streaming
writer core and usage ledger as a single draft. Each successful topic is
saved as a normal draft (with its first version snapshot) so it can be edited
and published like any other draft; a failed topic records its error and does
not stop the remaining topics. Batch statuses are `running`, `completed`,
`partial` and `failed`; jobs left running by a Gateway restart are marked
interrupted on next read. The dialog polls the job, shows per-topic status,
and can open any completed draft directly in the studio; closing the dialog
does not stop the background job.

Endpoints: `POST /api/publishing/assist/batches` (`publishing:write`, one
running batch per user), `GET /api/publishing/assist/batches/latest`, and
`GET /api/publishing/assist/batches/{batch_id}` (`publishing:read`).

## AI writing usage

Each generation is recorded per user in `publishing/assist_usage.json`:
lifetime request/success/failure counts, prompt and completion token totals,
a rolling 30-day daily series, per-model totals, and the latest 20 outcomes
(including failed attempts and which fallback models were skipped). Prompts
and generated content are never stored in the ledger, and the file is written
with owner-only permissions. The AI writing dialog shows today's count,
approximate tokens, and lifetime count; the **Overview** tab adds an **AI
writing usage** card with a 7-day bar chart and model mix. Data is exposed by
`GET /api/publishing/assist/usage` (requires `publishing:read`).

## Data and scope

Draft, credential, profile, and publication files are stored per user under
Harbor's user data directory: `publishing/drafts/*.json`,
`publishing/draft_versions/`, `publishing/media/`,
`publishing/credentials/metaweblog.json`, `publishing/profile.json`, and
`publishing/publications/*.json`. CSDN and Juejin browser sessions live in the
server-side `.harbor/csdn/session.json` and `.harbor/juejin/session.json`;
they are never committed or exposed by the API. Deleting a draft removes its version
snapshots but keeps its publication records. Only platforms that implement
publishing, account checks, and verification are listed; deferred platform
work is tracked in
[docs/plans/2026-12-25-publishing-workbench-phase2.md](../plans/2026-12-25-publishing-workbench-phase2.md).

## Scheduled daily publishing

Harbor's built-in scheduler can run the daily publishing pipeline through the
`publishing_daily_run` agent tool instead of a separate cron service. Create a
Harbor scheduled task (cron schedule, `Asia/Shanghai`) whose prompt tells the
agent to call `publishing_daily_run` once for the target slot, for example:

- `platform="cnblogs"` with `kind=""` runs the tutorial and practice slots;
- `platform="juejin"` with `kind="tutorial"` or `kind="opinion"`;
- `platform="csdn"` with `kind="tutorial"`, `kind="practice"` or
  `kind="story"`.

The pipeline rotates curated AI/Agent topics by date and slot, generates the
draft with the configured fallback model chain, runs a de-AI-tone and
unsupported-number revision pass, creates local cover and explainer images
(using bundled Noto CJK fonts when present), builds platform-specific fields,
runs the platform adapter's strict preflight, publishes once, and records the
result under `publishing/automation/runs/{date}/{platform}-{kind}.json`.
Re-running the same slot on the same day returns `skipped` unless `force=true`;
a failed preflight or publish is recorded and never retried automatically, so
a timeout cannot create a duplicate post. `dry_run=true` generates drafts and
runs preflight without publishing or marking the day complete. Scheduled
interactions such as check-ins, comments and likes remain separate workflows.


## Traffic review and daily interactions

The `publishing_weekly_review` tool reads the account's own metrics with the
saved browser sessions: CNBlogs posts API, CSDN article list API and Juejin
article list API (views, comments, likes, collects, plus Juejin display
counts). It writes a private snapshot and Markdown report under
`publishing/analytics/` and stores `latest.json` with a data-driven guidance
block. Daily publishing injects that guidance into its prompt, and Juejin
automatically drops to one slot per day when the latest two 48h display counts
are below 100.

The `publishing_engage_run` tool runs the migrated daily interaction workflow:
Juejin sign-in, follow-back, AI-feed likes, one varied boiling-point post and
DM digest; CSDN traffic-coupon use, question triage/quick reply, follow-back
and message digest; CNBlogs comment/message digest. Each platform gets its own
Harbor scheduled task and writes a per-day state so repeated triggers skip.

## CSDN resource packs, private messages and low-traffic rewrites (2026-12-26)

- `publishing_resource_pack` builds a runnable zip (README, demo, license, sample
  output) and submits it at `upload.csdn.net/creation/uploadResources`. The
  Element UI category cascader is expanded via its right-arrow and leaf click;
  tags must be entered by focusing `.dynamicTags input` with JS, typing with the
  keyboard and pressing Enter (Playwright click/fill is rejected by the Vue
  control). Success is detected by the page text `恭喜完成上传`. The 2026-12-26
  pack `tool-guard-rules-2026-12-26.zip` is visible and `已通过` in
  `mp.csdn.net/mp_download/manage/download/UpDetailed`.
- CSDN private replies use `https://im.csdn.net/chat` (`im.csdn.net/im/main.html`
  redirects to an empty message center). The workflow prefers conversations
  carrying `.unread-num`, falls back to same-day human threads whose last
  message is not ours, reads `.chatMsg .msg-item` / `.msg-item-right`, writes
  into `#messageText`, clicks `发送` and verifies the last own bubble. Generated
  replies are sanitized (max 100 chars, prompt-echo markers rejected) with a
  deterministic fallback for mutual-like threads.
- Low-traffic rewrites keep facts and improve the searchable title/summary.
  CNBlogs uses `i.cnblogs.com/EditPosts.aspx?postid=...` (`#post-title`,
  `#summary`, `保存修改`). CSDN opens the public article's `编辑` link: Markdown
  articles use `editor.csdn.net/md?articleId=...` (click title display, edit
  title, publish modal summary), while rich-editor articles use
  `mp.csdn.net/mp_blog/creation/editor/...` (title/summary textareas +
  `发布博客`). Juejin opens `编辑` in a popup draft page, edits `.title-input`,
  clicks `更新` then `确定并更新`. All updates are verified on the public page.
  The 2026-12-26 round updated 2 CNBlogs, 2 CSDN and 4 Juejin low-traffic
  articles (titles/summaries); remaining `bottom_30d` entries stay in the weekly
  review queue. Full-body rewrites remain a separate follow-up when metadata
  changes alone do not lift traffic.

## Human-style replies and remaining interaction migrations (2026-12-27)

- All DM/comment generation now goes through `_sanitize_generated_reply`:
  one short sentence, at most 42–46 Chinese characters, no links, no greetings,
  no self-intro, no "看到你的留言/刚读了/欢迎回关/～", no prompt echoes, and no
  cut-off endings. Fallbacks are short concrete lines such as `收到，回访了。`.
- Juejin engagement now also posts one short comment (`_short_article_comment`)
  on a recommended article: `.rich-input` + `.submit-btn` (clicked with JS since
  the tooltip wrapper intercepts pointer events), then verifies the comment text
  on the page. 沸点 snippets were shortened to one casual engineering sentence.
- CSDN like+collect+comment triple was skipped by the user after it hit CSDN's
  slider captcha (`请完成安全验证`); the disabled implementation and helpers
  were deleted instead of keeping dead compatibility code. Mutual-like DMs now
  get only a truthful short reply (`收到，晚点回访。`) and never trigger the
  captcha-prone article actions.
- CNBlogs `comment_reply` reads own-post comment notifications from
  `msg.cnblogs.com/inbox`, opens the article anchor, skips comments already
  answered with `@name`, and otherwise replies via `#tbCommentBody` with a short
  line. Latest notifications were already answered, so the run reported
  `already_replied` twice; the reply path is implemented behind that guard.
- Article prompts (`assist.py`, `daily.py`) and `automation_style.py` now enforce
  1–3 sentence paragraphs, mixed short/long paragraphs, no AI filler words,
  no balanced slogans, no multi-link long DM templates, and titles without
  `System 404` / `Harbor 内容工作室` prefixes. Two bad CSDN titles were fixed:
  `173105876` and `173106147`.

## Model pool refresh and low-traffic body rewrite (2026-12-27 morning)

- The GrexLabs aliases (`glm-5.3-GX`, `kimi-k4-GX`, `deepseek-v4-GX`, `deepseek-r2-GX`) now return
  403 on the Astro free key, and `Qwen3.8-27B-OVH` rejects prompts over 1000 chars (anonymous
  upstream limit). Working long-context models verified: `xingji-free-deepseek`
  (`deepseek-v4.1-flash-OR`), `auto-flm-free` (`auto-FLM-free`), `zl-auto-free`
  (`zl-auto-free`), plus `zai-free-glm` / `orca-free-deepseek` as slow backups. Publishing
  priority is now `xingji-free-deepseek → auto-flm-free → zl-auto-free → xingji-qwen3.8-27b → …`;
  model definitions and fallbacks were updated in server/local `config.yaml` and `.env`.
- Low-traffic CNBlogs articles got full human-style passes via the edit page, keeping all
  code blocks/facts and verifying new openings on the public pages: `24015057` (6/6 fences),
  `23958963` (12/12 fences), `24004657` (4/4 fences). Long AI-style paragraphs were rewritten
  into 1–3 sentence paragraphs; titles/summaries were already updated in the earlier round.
- CSDN slider captcha still blocks likes/comments in this browser session at 08:46; the
  interaction code detects `请完成安全验证`, stops and replies truthfully with a short line.


## CSDN triple skipped (2026-12-27)

User chose to skip CSDN mutual like+collect+comment after repeated slider captcha
(`请完成安全验证`). The disabled triple implementation was removed (no dead
`_CSDN_TRIPLE_ENABLED` flag left behind); mutual-like DMs get only a truthful
short reply (`收到，晚点回访。`) and no article actions are attempted, so the
account no longer repeatedly triggers CSDN risk-control captcha.


## 运营复盘页签（2026-12-27）

- 工作台新增「运营复盘 / Operations」页签，接口 `GET /api/publishing/operations` 聚合 `analytics/latest.json`、`analytics/rewrites.json`、最新 `engagement/<date>/*.json`、`automation/runs/`、`resources/<date>/state.json` 以及未来排期（稿件 `publish_at` 与定时发布记录）。
- 展示平台近 7 天阅读、成熟文中位、相对 30 天中位趋势、建议日更、高/低流量主题与低流量文章；同时展示互动巡检动作结果、自动发布最近运行、资源包状态和待发布排期。
- 原始浏览器 `preview`、`report_path`、`zip_path` 不返回前端；发布记录新增打开稿件入口，定时记录展示计划时间。

- 运营复盘页同时聚合发布相关定时任务（角色、平台、cron、下次运行时间、最近错误），并在账号会话异常或任务上次失败时在顶部告警。

- AI 写作弹窗接入 `GET /api/publishing/topics` 选题库（初稿一键填入选题 brief，批量初稿追加选题）；运营复盘页「自动任务档期」支持立即运行已启用的发布相关定时任务。

- 写稿台题图支持「生成封面」，调用 `POST /api/publishing/covers` 按平台主题生成封面并保存到媒体库；失败发布记录支持带确认弹窗的「重试发布」。

- 写稿台新增「模板」入口：模板文件存于 `publishing/templates/{id}.json`，支持 `GET/POST/DELETE /api/publishing/templates`，可将当前稿件保存为模板、套用标题/摘要/正文/标签/类型或删除。

- 运营复盘页支持「导出报告」：`GET /api/publishing/operations/report` 返回 Markdown 附件报告，包含流量、改写、互动、自动发布、资源包、排期与定时任务档期（不含原始页面 preview 和内部路径）。


## 互动收件箱、分发矩阵、标题候选、审核与 Webhook（2026-12-28）

- 互动收件箱：`GET /api/publishing/inbox`、`POST /api/publishing/inbox/sync`、`PATCH /api/publishing/inbox/{id}`；从最新互动巡检导入条目并可记录人工回复。
- 分发矩阵：`GET/POST /api/publishing/drafts/{id}/distribution`；草稿编辑器「协作与分发」弹窗创建/查看各平台子稿与发布状态。
- 标题候选：`GET/POST/DELETE /api/publishing/drafts/{id}/title-variants`；候选标题最多 12 个。
- 协作审核：`GET/POST /api/publishing/drafts/{id}/reviews`；状态 submitted / approved / changes_requested。
- Webhook：`GET/PUT /api/publishing/webhook`、`POST /api/publishing/webhook/test`；发布事件异步通知。


## 质量约定（2026-12-28）

- 发布域原子 JSON 读写统一使用 `app/publishing/jsonio.py`，不要在新模块里手写临时文件替换。
- 平台显示名从 `registry.PLATFORM_LABELS` 读取；账号/品牌从 `identity.py` 读取，可配置 `HARBOR_PUBLISHING_AUTHOR`、`HARBOR_PUBLISHING_CNBLOGS_ALIAS`、`HARBOR_PUBLISHING_CSDN_USERNAME`。
- 用户可配置的 http(s) 地址必须过 `net_guard.validate_outbound_url`（内网放行开关 `HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS=1`）。
- 同一稿件同一修订版本重复发布会返回 409，确认重发传 `force=true`。

## 收口能力（2026-12-31）

- **批量操作**：写稿台的「批量操作」弹窗支持多选稿件，批量预检、批量发布、批量删除，逐条显示结果；后端 `POST /api/publishing/drafts/batch` 会合并内容画像的 errors/warnings，并在发布前阻断画像错误。
- **远端草稿管理**：博客园、CSDN、掘金、MetaWeblog 均支持 `get_drafts/update_post/delete_post`。在平台账号卡片点击「远端草稿」可查看、更新标题、删除平台上的草稿；对应接口为 `GET/POST/DELETE /api/publishing/accounts/{platform_id}/remote-drafts...`。
- **页面结构健康**：账号检查会把平台页面结构签名写入 `publishing/structure_baselines/<platform>.json`，结构变化时账号卡显示告警并阻止误判为正常，可人工确认新基线（`POST /api/publishing/accounts/{platform_id}/structure/confirm`）。
- **命令行与智能体工具**：`python -m app.publishing.cli platforms` 查看平台能力与工具组，`platform <id> account|options|preflight|publish|verify|remote-list|remote-update|remote-delete` 执行对应操作（变更命令需 `--confirm`）；`publishing_platform` 只读工具可在对话中查询平台能力目录。
- **代码结构**：后端发布路由已按域拆为 `app/gateway/routers/publishing/` 包（`schemas/common/platforms/assist/operations/distribution/templates/drafts/media/publications`），日常发布主题数据拆为 `app/publishing/daily_topics.py`；前端稿编辑器拆出 `draft-editor-model.ts`、`draft-editor-fields.tsx`、`draft-platform-settings.tsx`，运营中心拆出 `operations-cards.tsx`，发布流程卡独立为 `publishing-flow.tsx`。
- **性能与记录体验（2026-12-31）**：工作台页签、编辑器、AI 写作弹窗与业务弹窗按需懒加载；发布记录支持 `limit/offset` 分页并显示“已加载/总数”，有更早记录时可继续加载；页签支持方向键与 Home/End 切换并补齐无障碍关联。
