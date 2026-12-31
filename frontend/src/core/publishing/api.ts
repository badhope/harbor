import { throwGatewayApiError } from "@/core/api/errors";
import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";

import type {
  Publication,
  PublishingAccount,
  PublishingAssistBatch,
  PublishingAssistBatchInput,
  PublishingAssistInput,
  PublishingAssistResult,
  PublishingAssistStreamEvent,
  PublishingAssistUsage,
  PublishingCoverInput,
  PublishingDistribution,
  PublishingDistributionCompare,
  PublishingDistributionPublishResult,
  PublishingCalendar,
  PublishingInboxItem,
  PublishingDraft,
  PublishingDraftInput,
  PublishingDraftBatchResult,
  PublishingRemoteDraft,
  PublishingDraftSummary,
  PublishingDraftVersionSummary,
  PublishingMedia,
  PublishingPreflight,
  PublishingPlatform,
  PublishingPublicationPage,
  PublishingReview,
  PublishingOperations,
  PublishingProfile,
  PublishingTemplate,
  PublishingTemplateInput,
  PublishingTitleVariants,
  PublishingTopics,
  PublishingWebhook,
  PublishingProfileInput,
  PlatformCredentialsInput,
  PlatformOptions,
} from "./types";

function publishingUrl(path: string): string {
  return `${getBackendBaseURL()}/api/publishing${path}`;
}

const JSON_HEADERS = { "Content-Type": "application/json" };

async function parseOrThrow<T>(
  response: Response,
  fallback: string,
): Promise<T> {
  if (!response.ok) {
    await throwGatewayApiError(response, fallback);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

export async function fetchPublishingPlatforms(): Promise<
  PublishingPlatform[]
> {
  const response = await fetch(publishingUrl("/platforms"));
  return parseOrThrow(response, "加载发布平台失败");
}

export async function importPublishingSession(
  platformId: string,
  state: Record<string, unknown>,
  alias?: string,
): Promise<{ ok: boolean; platform: string; account_alias: string; cookies: number }> {
  const query = alias ? `?alias=${encodeURIComponent(alias)}` : "";
  const response = await fetch(
    publishingUrl(`/platforms/${encodeURIComponent(platformId)}/session${query}`),
    {
      method: "PUT",
      headers: JSON_HEADERS,
      body: JSON.stringify(state),
    },
  );
  return parseOrThrow(response, "导入平台会话失败");
}

export async function fetchPublishingAccounts(): Promise<PublishingAccount[]> {
  const response = await fetch(publishingUrl("/accounts"));
  return parseOrThrow(response, "检查平台账号失败");
}

export async function fetchPublishingDrafts(): Promise<
  PublishingDraftSummary[]
> {
  const response = await fetch(publishingUrl("/drafts"));
  return parseOrThrow(response, "加载稿件失败");
}

export function publicationSnapshotUrl(publicationId: string): string {
  return publishingUrl(`/publications/${encodeURIComponent(publicationId)}/snapshot`);
}

export async function fetchPublishingDraft(
  draftId: string,
): Promise<PublishingDraft> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}`),
  );
  return parseOrThrow(response, "加载稿件失败");
}

export async function createPublishingDraft(
  payload: PublishingDraftInput,
): Promise<PublishingDraft> {
  const response = await fetch(publishingUrl("/drafts"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "新建稿件失败");
}

export async function updatePublishingDraft(
  draftId: string,
  payload: PublishingDraftInput,
  expectedRevision?: number,
): Promise<PublishingDraft> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}`),
    {
      method: "PUT",
      headers: JSON_HEADERS,
      body: JSON.stringify({
        ...payload,
        ...(expectedRevision === undefined
          ? {}
          : { expected_revision: expectedRevision }),
      }),
    },
  );
  return parseOrThrow(response, "保存稿件失败");
}

export async function deletePublishingDraft(draftId: string): Promise<void> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}`),
    { method: "DELETE" },
  );
  await parseOrThrow(response, "删除稿件失败");
}

export async function publishPublishingDraft(
  draftId: string,
  strict: boolean,
): Promise<Publication> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/publish`),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ strict }),
    },
  );
  return parseOrThrow(response, "发布失败");
}

export async function fetchPublishingPublications(
  limit = 30,
  offset = 0,
): Promise<PublishingPublicationPage> {
  const response = await fetch(
    publishingUrl(
      `/publications?${new URLSearchParams({
        limit: String(limit),
        offset: String(offset),
      })}`,
    ),
  );
  const data = await parseOrThrow<Partial<PublishingPublicationPage>>(
    response,
    "加载发布记录失败",
  );
  const publications = data.publications ?? [];
  return {
    publications,
    total: typeof data.total === "number" ? data.total : publications.length,
    limit: typeof data.limit === "number" ? data.limit : limit,
    offset: typeof data.offset === "number" ? data.offset : offset,
  };
}

export async function verifyPublishingPublication(
  publicationId: string,
): Promise<Publication> {
  const response = await fetch(
    publishingUrl(`/publications/${encodeURIComponent(publicationId)}/verify`),
    { method: "POST" },
  );
  return parseOrThrow(response, "复检失败");
}

export async function fetchPublishingOptions(
  platformId = "cnblogs",
): Promise<PlatformOptions> {
  const response = await fetch(
    publishingUrl(`/platforms/${encodeURIComponent(platformId)}/options`),
  );
  return parseOrThrow(response, "加载平台选项失败");
}


export async function fetchPublishingDraftVersions(
  draftId: string,
): Promise<PublishingDraftVersionSummary[]> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/versions`),
  );
  return parseOrThrow(response, "加载版本历史失败");
}

export async function fetchPublishingDraftVersion(
  draftId: string,
  revision: number,
): Promise<PublishingDraft> {
  const response = await fetch(
    publishingUrl(
      `/drafts/${encodeURIComponent(draftId)}/versions/${revision}`,
    ),
  );
  return parseOrThrow(response, "加载版本内容失败");
}

export async function restorePublishingDraftVersion(
  draftId: string,
  revision: number,
  expectedRevision?: number,
): Promise<PublishingDraft> {
  const response = await fetch(
    publishingUrl(
      `/drafts/${encodeURIComponent(draftId)}/versions/${revision}/restore`,
    ),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(
        expectedRevision === undefined ? {} : { expected_revision: expectedRevision },
      ),
    },
  );
  return parseOrThrow(response, "恢复版本失败");
}



export async function fetchPublishingRemoteDrafts(
  platformId: string,
): Promise<PublishingRemoteDraft[]> {
  const response = await fetch(
    publishingUrl(
      `/accounts/${encodeURIComponent(platformId)}/remote-drafts`,
    ),
  );
  return parseOrThrow(response, "读取远端草稿失败");
}

export async function updatePublishingRemoteDraft(
  platformId: string,
  postId: string,
  draftId: string,
): Promise<{ ok: boolean; post_id: string }> {
  const response = await fetch(
    publishingUrl(
      `/accounts/${encodeURIComponent(platformId)}/remote-drafts/${encodeURIComponent(postId)}/update`,
    ),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ draft_id: draftId }),
    },
  );
  return parseOrThrow(response, "更新远端草稿失败");
}

export async function deletePublishingRemoteDraft(
  platformId: string,
  postId: string,
): Promise<{ ok: boolean; post_id: string }> {
  const response = await fetch(
    publishingUrl(
      `/accounts/${encodeURIComponent(platformId)}/remote-drafts/${encodeURIComponent(postId)}`,
    ),
    { method: "DELETE", headers: JSON_HEADERS },
  );
  return parseOrThrow(response, "删除远端草稿失败");
}

export async function confirmPublishingAccountStructure(
  platformId: string,
): Promise<PublishingAccount> {
  const response = await fetch(
    publishingUrl(
      `/accounts/${encodeURIComponent(platformId)}/structure/confirm`,
    ),
    { method: "POST", headers: JSON_HEADERS },
  );
  return parseOrThrow(response, "确认账号结构失败");
}

export async function preflightPublishingDraft(
  draftId: string,
  strict: boolean,
): Promise<PublishingPreflight> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/preflight`),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ strict }),
    },
  );
  return parseOrThrow(response, "发布前检查失败");
}


export async function batchPublishingDrafts(payload: {
  draft_ids: string[];
  action: "preflight" | "publish" | "delete";
  strict?: boolean;
  confirm?: boolean;
  force?: boolean;
}): Promise<PublishingDraftBatchResult> {
  const response = await fetch(publishingUrl("/drafts/batch"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "批量操作失败");
}

export async function fetchPublishingMedia(
  limit = 100,
): Promise<PublishingMedia[]> {
  const response = await fetch(
    publishingUrl(`/media?${new URLSearchParams({ limit: String(limit) })}`),
  );
  const data = await parseOrThrow<{ media: PublishingMedia[] }>(
    response,
    "加载媒体库失败",
  );
  return data.media;
}

export async function uploadPublishingMedia(
  file: File,
): Promise<PublishingMedia> {
  const body = new FormData();
  body.append("file", file);
  const response = await fetch(publishingUrl("/media"), {
    method: "POST",
    body,
  });
  return parseOrThrow(response, "上传图片失败");
}

export async function updatePublishingMedia(
  mediaId: string,
  payload: { folder?: string; favorite?: boolean },
): Promise<PublishingMedia> {
  const response = await fetch(
    publishingUrl(`/media/${encodeURIComponent(mediaId)}`),
    {
      method: "PATCH",
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    },
  );
  return parseOrThrow(response, "更新媒体信息失败");
}

export async function deletePublishingMedia(mediaId: string): Promise<void> {
  const response = await fetch(
    publishingUrl(`/media/${encodeURIComponent(mediaId)}`),
    { method: "DELETE" },
  );
  await parseOrThrow(response, "删除媒体记录失败");
}


export async function fetchPublishingProfile(): Promise<PublishingProfile> {
  const response = await fetch(publishingUrl("/profile"));
  return parseOrThrow(response, "加载发布偏好失败");
}

export async function savePublishingProfile(
  payload: PublishingProfileInput,
): Promise<PublishingProfile> {
  const response = await fetch(publishingUrl("/profile"), {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "保存发布偏好失败");
}

export async function savePlatformCredentials(
  platformId: string,
  payload: PlatformCredentialsInput,
): Promise<PublishingAccount> {
  const response = await fetch(
    publishingUrl(
      `/platforms/${encodeURIComponent(platformId)}/credentials`,
    ),
    {
      method: "PUT",
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    },
  );
  return parseOrThrow(response, "保存平台凭据失败");
}

export async function deletePlatformCredentials(
  platformId: string,
): Promise<void> {
  const response = await fetch(
    publishingUrl(
      `/platforms/${encodeURIComponent(platformId)}/credentials`,
    ),
    { method: "DELETE" },
  );
  await parseOrThrow(response, "清除平台凭据失败");
}

export async function assistPublishingDraft(
  payload: PublishingAssistInput,
): Promise<PublishingAssistResult> {
  const response = await fetch(publishingUrl("/assist"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "AI 写作生成失败");
}

export async function fetchPublishingAssistUsage(): Promise<PublishingAssistUsage> {
  const response = await fetch(publishingUrl("/assist/usage"));
  return parseOrThrow(response, "加载 AI 写作用量失败");
}

export async function assistPublishingDraftStream(
  payload: PublishingAssistInput,
  options: {
    signal?: AbortSignal;
    onEvent: (event: PublishingAssistStreamEvent) => void;
  },
): Promise<void> {
  const response = await fetch(publishingUrl("/assist/stream"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
    signal: options.signal,
  });
  if (!response.ok) {
    await throwGatewayApiError(response, "AI 写作生成失败");
  }
  if (!response.body) {
    throw new Error("当前浏览器不支持流式生成");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let terminal = false;
  const emitLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    try {
      const event = JSON.parse(trimmed) as PublishingAssistStreamEvent;
      if (event.type === "done" || event.type === "error") terminal = true;
      options.onEvent(event);
    } catch {
      // Ignore an incomplete or non-JSON line; the next chunk will be parsed.
    }
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let newlineIndex = buffer.indexOf("\n");
      while (newlineIndex >= 0) {
        emitLine(buffer.slice(0, newlineIndex));
        buffer = buffer.slice(newlineIndex + 1);
        newlineIndex = buffer.indexOf("\n");
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) emitLine(buffer);
  } finally {
    reader.releaseLock();
  }
  if (!terminal) {
    throw new Error("生成连接中断，请重新尝试");
  }
}

export async function createPublishingAssistBatch(
  payload: PublishingAssistBatchInput,
): Promise<PublishingAssistBatch> {
  const response = await fetch(publishingUrl("/assist/batches"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "创建批量写稿任务失败");
}

export async function fetchPublishingAssistBatch(
  batchId: string,
): Promise<PublishingAssistBatch> {
  const response = await fetch(
    publishingUrl(`/assist/batches/${encodeURIComponent(batchId)}`),
  );
  return parseOrThrow(response, "加载批量写稿任务失败");
}

export async function fetchLatestPublishingAssistBatch(): Promise<PublishingAssistBatch | null> {
  const response = await fetch(publishingUrl("/assist/batches/latest"));
  if (response.status === 204) return null;
  return parseOrThrow(response, "加载最近批量写稿任务失败");
}


export async function fetchPublishingOperations(): Promise<PublishingOperations> {
  const response = await fetch(publishingUrl("/operations"));
  return parseOrThrow(response, "加载运营数据失败");
}


export async function fetchPublishingTopics(): Promise<PublishingTopics> {
  const response = await fetch(publishingUrl("/topics"));
  return parseOrThrow(response, "加载选题库失败");
}


export async function generatePublishingCover(
  payload: PublishingCoverInput,
): Promise<PublishingMedia> {
  const response = await fetch(publishingUrl("/covers"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "生成封面失败");
}


export async function fetchPublishingTemplates(): Promise<PublishingTemplate[]> {
  const response = await fetch(publishingUrl("/templates"));
  const data = await parseOrThrow<{ templates: PublishingTemplate[] }>(
    response,
    "加载模板库失败",
  );
  return data.templates;
}

export async function createPublishingTemplate(
  payload: PublishingTemplateInput,
): Promise<PublishingTemplate> {
  const response = await fetch(publishingUrl("/templates"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "保存模板失败");
}

export async function deletePublishingTemplate(
  templateId: string,
): Promise<void> {
  const response = await fetch(
    publishingUrl(`/templates/${encodeURIComponent(templateId)}`),
    { method: "DELETE" },
  );
  await parseOrThrow<void>(response, "删除模板失败");
}


export async function exportPublishingOperationsReport(): Promise<{
  blob: Blob;
  filename: string;
}> {
  const response = await fetch(publishingUrl("/operations/report"));
  if (!response.ok) {
    await throwGatewayApiError(response, "导出运营报告失败");
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^";]+)"?/.exec(disposition);
  return {
    blob: await response.blob(),
    filename: match?.[1] ?? "harbor-operations-report.md",
  };
}


export async function fetchPublishingInbox(): Promise<PublishingInboxItem[]> {
  const response = await fetch(publishingUrl("/inbox"));
  const data = await parseOrThrow<{ items: PublishingInboxItem[] }>(
    response,
    "加载互动收件箱失败",
  );
  return data.items;
}

export async function syncPublishingInbox(): Promise<{
  created: number;
  date: string | null;
  items: PublishingInboxItem[];
}> {
  const response = await fetch(publishingUrl("/inbox/sync"), { method: "POST" });
  return parseOrThrow(response, "同步互动收件箱失败");
}

export async function updatePublishingInboxItem(
  itemId: string,
  payload: { status?: "unread" | "read" | "handled"; reply_text?: string },
): Promise<PublishingInboxItem> {
  const response = await fetch(
    publishingUrl(`/inbox/${encodeURIComponent(itemId)}`),
    {
      method: "PATCH",
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    },
  );
  return parseOrThrow(response, "更新互动条目失败");
}

export async function fetchPublishingDistribution(
  draftId: string,
): Promise<PublishingDistribution> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/distribution`),
  );
  return parseOrThrow(response, "加载分发矩阵失败");
}

export async function createPublishingDistribution(
  draftId: string,
  platforms: string[],
): Promise<PublishingDistribution> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/distribution`),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ platforms }),
    },
  );
  return parseOrThrow(response, "创建分发稿件失败");
}

export async function publishPublishingDistribution(
  draftId: string,
  platforms?: string[],
  options?: { onlyFailed?: boolean },
): Promise<PublishingDistributionPublishResult> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/distribution/publish`),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({
        confirm: true,
        ...(platforms ? { platforms } : {}),
        ...(options?.onlyFailed ? { only_failed: true } : {}),
      }),
    },
  );
  return parseOrThrow(response, "批量发布分发稿件失败");
}

export async function fetchPublishingDistributionCompare(
  draftId: string,
): Promise<PublishingDistributionCompare> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/distribution/compare`),
  );
  return parseOrThrow(response, "加载分发版本对比失败");
}

export async function cancelPublishingDistributionBatch(draftId: string): Promise<void> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/distribution/cancel`),
    { method: "POST", headers: JSON_HEADERS },
  );
  if (!response.ok) await parseOrThrow(response, "取消分发批次失败");
}

export async function fetchPublishingCalendar(
  month: string,
  platform?: string,
): Promise<PublishingCalendar> {
  const params = new URLSearchParams({ month });
  if (platform) params.set("platform", platform);
  const response = await fetch(publishingUrl(`/calendar?${params.toString()}`));
  return parseOrThrow(response, "加载发布月历失败");
}

export async function fetchPublishingTitleVariants(
  draftId: string,
): Promise<PublishingTitleVariants> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/title-variants`),
  );
  return parseOrThrow(response, "加载候选标题失败");
}

export async function addPublishingTitleVariant(
  draftId: string,
  payload: { title: string; note?: string },
): Promise<PublishingTitleVariants> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/title-variants`),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    },
  );
  return parseOrThrow(response, "添加候选标题失败");
}

export async function deletePublishingTitleVariant(
  draftId: string,
  variantId: string,
): Promise<void> {
  const response = await fetch(
    publishingUrl(
      `/drafts/${encodeURIComponent(draftId)}/title-variants/${encodeURIComponent(variantId)}`,
    ),
    { method: "DELETE" },
  );
  await parseOrThrow<void>(response, "删除候选标题失败");
}

export async function fetchPublishingReview(
  draftId: string,
): Promise<PublishingReview> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/reviews`),
  );
  return parseOrThrow(response, "加载审核记录失败");
}

export async function addPublishingReview(
  draftId: string,
  payload: { decision: "submitted" | "approved" | "changes_requested"; note?: string },
): Promise<PublishingReview> {
  const response = await fetch(
    publishingUrl(`/drafts/${encodeURIComponent(draftId)}/reviews`),
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    },
  );
  return parseOrThrow(response, "提交审核失败");
}

export async function fetchPublishingWebhook(): Promise<PublishingWebhook> {
  const response = await fetch(publishingUrl("/webhook"));
  return parseOrThrow(response, "加载 Webhook 设置失败");
}

export async function savePublishingWebhook(
  payload: PublishingWebhook,
): Promise<PublishingWebhook> {
  const response = await fetch(publishingUrl("/webhook"), {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
  });
  return parseOrThrow(response, "保存 Webhook 设置失败");
}

export async function testPublishingWebhook(payload?: {
  url?: string;
  enabled?: boolean;
}): Promise<{
  ok: boolean;
  status_code: number | null;
  error: string | null;
  skipped?: boolean;
}> {
  const response = await fetch(publishingUrl("/webhook/test"), {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(payload ?? {}),
  });
  return parseOrThrow(response, "测试 Webhook 失败");
}
