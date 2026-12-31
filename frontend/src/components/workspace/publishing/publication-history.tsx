"use client";

import {
  CheckCircle2,
  CircleAlert,
  Clock3,
  ExternalLink,
  Newspaper,
  RefreshCw,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import { publicationSnapshotUrl } from "@/core/publishing/api";
import type { Publication, PublicationStatus } from "@/core/publishing/types";

function verificationFailures(record: Publication): string[] {
  const verification = record.verification;
  if (!verification) return [];
  const failures = verification.failures;
  if (Array.isArray(failures)) {
    return failures.map((item) => String(item));
  }
  return [];
}

function statusLabel(
  record: Publication,
  pt: ReturnType<typeof useI18n>["t"]["publishing"],
): string {
  if (record.draft) return pt.statusDraft;
  if (record.fields?.publish_mode === "scheduled") return pt.statusScheduled;
  if (record.status === "verified") return pt.statusVerified;
  if (record.status === "verification_failed") return pt.statusVerificationFailed;
  if (record.status === "published") return pt.statusPublished;
  return pt.statusFailed;
}

function statusTone(status: PublicationStatus): {
  badge: string;
  dot: string;
  icon: React.ReactNode;
} {
  if (status === "verified") {
    return {
      badge: "bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]",
      dot: "bg-[var(--harbor-accent)]",
      icon: <CheckCircle2 className="size-4" />,
    };
  }
  if (status === "published") {
    return {
      badge: "bg-[#c7a86a]/20 text-[#846425]",
      dot: "bg-[#c7a86a]",
      icon: <Clock3 className="size-4" />,
    };
  }
  return {
    badge: "bg-destructive/10 text-destructive",
    dot: "bg-destructive",
    icon: <CircleAlert className="size-4" />,
  };
}

export function PublishingHistory({
  publications,
  total,
  loading,
  loadingMore,
  hasMore,
  verifyingId,
  onVerify,
  onOpenDraft,
  onRetry,
  onLoadMore,
}: {
  publications: Publication[];
  total: number;
  loading: boolean;
  loadingMore?: boolean;
  hasMore?: boolean;
  verifyingId: string | null;
  onVerify: (publicationId: string) => void;
  onOpenDraft?: (draftId: string) => void;
  onRetry?: (record: Publication) => void;
  onLoadMore?: () => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;

  return (
    <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-5 shadow-[0_24px_60px_-48px_var(--harbor-shadow)] md:p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
            {pt.publicationRecords}
          </h2>
          {publications.length > 0 ? (
            <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
              {pt.publicationHistoryDescription}
            </p>
          ) : null}
        </div>
        {total > 0 ? (
          <span className="rounded-full bg-[var(--harbor-accent-soft)] px-3 py-1.5 text-[13px] font-medium text-[var(--harbor-accent-strong)]">
            {publications.length < total
              ? `${publications.length} / ${total}`
              : total}
          </span>
        ) : null}
      </div>

      {loading ? (
        <p className="py-8 text-center text-[15px] text-[var(--harbor-muted-fg)]">
          {pt.checkingAccounts}
        </p>
      ) : publications.length === 0 ? (
        <div className="mt-5 flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] bg-[var(--harbor-bg)] px-6 py-10 text-center">
          <span className="flex size-14 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
            <Newspaper className="size-6" />
          </span>
          <p className="text-[17px] font-medium text-[var(--harbor-ink)]">
            {pt.noPublicationsTitle}
          </p>
          <p className="max-w-md text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
            {pt.noPublicationsDescription}
          </p>
        </div>
      ) : (
        <div className="relative mt-6 space-y-4 before:absolute before:top-3 before:bottom-3 before:left-[7px] before:w-px before:bg-[var(--harbor-border)]">
          {publications.map((record) => {
            const failures = verificationFailures(record);
            const scheduled = record.fields?.publish_mode === "scheduled";
            const publishAt = typeof record.fields?.publish_at === "string" ? record.fields.publish_at : null;
            const displayTime = publishAt ?? record.published_at ?? record.created_at;
            const canRecheck = Boolean(record.post_id) && !record.draft && !scheduled;
            const tone =
              record.draft || scheduled
                ? {
                    badge: "bg-[#c7a86a]/20 text-[#846425]",
                    dot: "bg-[#c7a86a]",
                    icon: <Clock3 className="size-4" />,
                  }
                : statusTone(record.status);
            return (
              <article key={record.id} className="relative pl-8">
                <span
                  aria-hidden="true"
                  className={`absolute top-6 left-0 flex size-4 items-center justify-center rounded-full border-[3px] border-[var(--harbor-panel)] ${tone.dot}`}
                />
                <div className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <h3 className="text-[17px] leading-snug font-semibold text-[var(--harbor-ink)]">
                          {record.title || pt.untitled}
                        </h3>
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-medium ${tone.badge}`}
                        >
                          {tone.icon}
                          {statusLabel(record, pt)}
                        </span>
                      </div>
                      <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px] text-[var(--harbor-muted-fg)]">
                        <span className="font-medium text-[var(--harbor-text-soft)]">
                          {record.platform_name}
                        </span>
                        {record.post_id ? (
                          <span>
                            {pt.postId} {record.post_id}
                          </span>
                        ) : null}
                        <span>{new Date(displayTime).toLocaleString()}</span>
                      </p>
                    </div>
                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      {record.draft_id && onOpenDraft ? (
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() => onOpenDraft(record.draft_id)}
                          className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                        >
                          {pt.openDraft}
                        </Button>
                      ) : null}
                      {record.draft_id && onRetry && record.status === "failed" && !record.post_id ? (
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() => onRetry(record)}
                          className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                        >
                          {pt.retryPublish}
                        </Button>
                      ) : null}
                      {record.url ? (
                        <a
                          href={record.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex h-10 items-center gap-1.5 rounded-full px-3.5 text-[14px] text-[var(--harbor-accent-strong)] transition-colors hover:bg-[var(--harbor-accent-soft)]"
                        >
                          {pt.viewPublished}
                          <ExternalLink className="size-4" />
                        </a>
                      ) : null}
                      <a
                        href={publicationSnapshotUrl(record.id)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex h-10 items-center rounded-full px-3.5 text-[14px] text-[var(--harbor-muted-fg)] transition-colors hover:bg-[var(--harbor-accent-soft)]"
                      >
                        {pt.viewSnapshot}
                      </a>
                      {canRecheck ? (
                        <Button
                          type="button"
                          variant="outline"
                          disabled={verifyingId === record.id}
                          onClick={() => onVerify(record.id)}
                          className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                        >
                          <RefreshCw
                            className={
                              verifyingId === record.id
                                ? "size-4 animate-spin"
                                : "size-4"
                            }
                          />
                          {verifyingId === record.id ? pt.rechecking : pt.recheck}
                        </Button>
                      ) : null}
                    </div>
                  </div>
                  {record.error ? (
                    <div className="mt-3 rounded-lg bg-destructive/5 px-3 py-2 text-[14px] leading-6 break-words text-destructive">
                      <p>{record.error}</p>
                      {record.error_label ? (
                        <p className="mt-1 text-[13px] opacity-80">
                          {record.error_label}
                          {record.error_hint ? `：${record.error_hint}` : ""}
                        </p>
                      ) : null}
                      {(record.error_history?.length ?? 0) > 1 ? (
                        <p className="mt-1 text-[12px] opacity-70">
                          {pt.publicationErrorHistory(record.error_history?.length ?? 0)}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                  {failures.length > 0 ? (
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-[14px] leading-6 text-destructive">
                      {failures.map((failure, index) => (
                        <li
                          key={`${record.id}-failure-${index}`}
                          className="break-words"
                        >
                          {failure}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      )}
      {!loading && hasMore && onLoadMore ? (
        <div className="mt-6 flex justify-center">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onLoadMore}
            disabled={loadingMore}
          >
            {loadingMore ? pt.loadingMorePublications : pt.loadMorePublications}
          </Button>
        </div>
      ) : null}
    </section>
  );
}
