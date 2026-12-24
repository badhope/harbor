import { throwGatewayApiError } from "@/core/api/errors";
import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";

import type {
  Publication,
  PublishingAccount,
  PublishingDraft,
  PublishingDraftInput,
  PublishingDraftSummary,
  PublishingPlatform,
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
): Promise<Publication[]> {
  const response = await fetch(
    publishingUrl(
      `/publications?${new URLSearchParams({ limit: String(limit) })}`,
    ),
  );
  const data = await parseOrThrow<{ publications: Publication[] }>(
    response,
    "加载发布记录失败",
  );
  return data.publications;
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
