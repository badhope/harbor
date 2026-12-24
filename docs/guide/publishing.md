# Publishing workbench

Open **Publishing** in the workspace sidebar (`/workspace/publishing`) to
manage drafts, configure publishing accounts, and publish with verification.
The page is the publishing-domain UI on top of the existing agent harness:
writing can still happen in chat with an agent or skill, scheduled runs still
use Scheduled tasks, and browser work still uses the browser tools.

## Page layout and visual flow

The workbench opens with a serif hero and four overview cards: draft count and
article/post split, recent publication activity, read-back verification rate,
and platform readiness. Below it, each platform account is a full card with a
plain-language status and a single next action.

The editor shows a **From draft to live** strip (Draft → Preflight → Publish →
Verify) that follows the current draft's preflight result and latest
publication record. Drafts, publication records, dialogs, and inputs use
16px-class body text, generous spacing, rounded surfaces, and a restrained
botanical motif in Harbor's paper-and-pine-green palette. All dialogs are
scrollable on short viewports and stack cleanly on mobile.

## Platforms and accounts

Two platforms are registered, and both implement account checks, options,
preflight, publishing, and post-publish verification:

- **CNBlogs** uses the server-side browser session and the bundled
  `cnblogs-publish` skill. The account strip reports whether the session is
  valid, which blog it belongs to, or the sanitized reason it is unavailable.
  If the session expired, sign in again on the server and refresh the strip.
- **Self-hosted blog (MetaWeblog)** works with WordPress, Typecho, Halo, and
  other MetaWeblog XML-RPC blogs. Choose **Configure account**, enter the
  XML-RPC endpoint, username, and application/login password. The password is
  encrypted on the server with Harbor's credentials cipher and never returned
  by the API or shown again in the UI; saving checks the connection first.
  Endpoints pointing at loopback, private, link-local, or reserved addresses
  are rejected; for a self-hosted blog on a private network, set
  `HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS=1` on the Gateway explicitly.

Other platforms (CSDN, Juejin, etc.) are not listed until they have a real
account check, publish, and read-back verification loop; there are no
placeholder entries.

The page requires the `publishing:read` permission; saving, deleting,
publishing, credential changes, and re-checking require `publishing:write`.
Both permissions work with personal access tokens.

## Drafts and publication records

Create a draft in the left column and pick its publishing platform in the
editor. The editor stores a Markdown body, summary, slug, tags, categories,
visibility, plus CNBlogs-specific fields (collections, type, AIGC declaration,
featured image, site category, and other flags) that are hidden for other
platforms. Saving sends the draft's current revision; if another tab saved
first, Harbor returns a conflict instead of overwriting it.

**Publish** uses the draft's platform adapter. With strict checks enabled (the
default), the adapter validates required fields for that platform; CNBlogs
validates its daily SOP and MetaWeblog requires title, body, summary, and tags
while converting Markdown to HTML. Publication history keeps the platform,
post ID, links, warnings, verification result, and error message; **Re-check**
runs verification again without creating another post. A failed publish is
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
set as the cover or inserted at the end of the Markdown body. Deleting a media
record only removes Harbor's local record; it does not delete the uploaded
image from CNBlogs.

CNBlogs body and cover images must use CNBlogs image URLs; repository raw
links are rejected by the publishing skill. Use **Load platform options** in
the editor to fetch collection/category suggestions (CNBlogs) or category
suggestions (MetaWeblog).

## Data and scope

Draft, credential, profile, and publication files are stored per user under
Harbor's user data directory: `publishing/drafts/*.json`,
`publishing/draft_versions/`, `publishing/media/`,
`publishing/credentials/metaweblog.json`, `publishing/profile.json`, and
`publishing/publications/*.json`. Deleting a draft removes its version
snapshots but keeps its publication records. Only platforms that implement
publishing, account checks, and verification are listed; deferred platform
work is tracked in
[docs/plans/2026-12-25-publishing-workbench-phase2.md](../plans/2026-12-25-publishing-workbench-phase2.md).
