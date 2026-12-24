# Publishing workbench

Open **Publishing** in the workspace sidebar (`/workspace/publishing`) to
manage drafts and publish them without leaving Harbor. The page is the
publishing-domain UI on top of the existing agent harness: writing can still
happen in chat with an agent or skill, scheduled runs still use Scheduled
tasks, and browser work still uses the browser tools.

## Before publishing

The publishing platform list currently contains CNBlogs. Its saved browser
session lives on the server; the account strip reports whether the session is
valid, which blog it belongs to, or the sanitized reason it is unavailable.
If the session expired, sign in again on the server with the bundled
`cnblogs-publish` login flow and refresh the account strip.

The page requires the `publishing:read` permission; saving, deleting,
publishing, and re-checking require `publishing:write`. Both permissions work
with personal access tokens.

## Drafts and publication records

Create a draft in the left column. The editor stores a Markdown body, summary,
slug, tags, collections, categories, type (article by default), visibility,
AIGC declaration, and the other CNBlogs publishing flags. Saving sends the
draft's current revision; if another tab saved first, Harbor returns a conflict
instead of overwriting it.

**Publish to CNBlogs** invokes the bundled `cnblogs-publish` skill. With
strict checks enabled (the default), the skill validates the daily SOP fields
and verifies the public page after publishing. Publication history keeps the
post ID, links, warnings, verification result, and error message; **Re-check**
runs verification again without creating another post. A failed publish is
recorded once and never retried automatically, so a timeout cannot create a
duplicate post.

Images in the body or cover must use CNBlogs image URLs; repository raw links
are rejected by the publishing skill. Use **Load CNBlogs options** in the
editor to fetch collection and category names as suggestions.

## Data and scope

Draft and publication files are stored per user under Harbor's user data
directory (`publishing/drafts/*.json` and `publishing/publications/*.json`).
Deleting a draft keeps its publication records. Only platforms that implement
publishing, account checks, and verification are listed; unimplemented
platform adapters are tracked in
[docs/audit/publishing-workbench-gap.md](../audit/publishing-workbench-gap.md).
