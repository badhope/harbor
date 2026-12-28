"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, Inbox as InboxIcon, RefreshCw, Send } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/core/i18n/hooks";
import {
  fetchPublishingInbox,
  syncPublishingInbox,
  updatePublishingInboxItem,
} from "@/core/publishing/api";
import type { PublishingInboxItem } from "@/core/publishing/types";

function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function PublishingInboxPanel() {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<"all" | "unread" | "handled">("all");
  const [platformFilter, setPlatformFilter] = useState("all");
  const [syncing, setSyncing] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [replies, setReplies] = useState<Record<string, string>>({});
  const inboxQuery = useQuery({
    queryKey: ["publishing", "inbox"],
    queryFn: fetchPublishingInbox,
    staleTime: 15_000,
  });
  const allItems = inboxQuery.data ?? [];
  const items = allItems.filter((item) => {
    if (platformFilter !== "all" && item.platform !== platformFilter) return false;
    if (filter === "unread" && item.status !== "unread") return false;
    if (filter === "handled" && item.status !== "handled") return false;
    return true;
  });

  async function handleSync() {
    if (syncing) return;
    setSyncing(true);
    try {
      const result = await syncPublishingInbox();
      await queryClient.invalidateQueries({ queryKey: ["publishing", "inbox"] });
      toast.success(pt.inboxSynced(result.created));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.inboxSyncFailed);
    } finally {
      setSyncing(false);
    }
  }

  async function handleUpdate(
    item: PublishingInboxItem,
    payload: { status?: "unread" | "read" | "handled"; reply_text?: string },
  ) {
    if (updatingId) return;
    setUpdatingId(item.id);
    try {
      await updatePublishingInboxItem(item.id, payload);
      await queryClient.invalidateQueries({ queryKey: ["publishing", "inbox"] });
      if (payload.reply_text?.trim()) {
        setReplies((prev) => ({ ...prev, [item.id]: "" }));
        toast.success(pt.inboxReplySaved);
      } else {
        toast.success(pt.inboxUpdated);
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.inboxUpdateFailed);
    } finally {
      setUpdatingId(null);
    }
  }

  const statusLabel = (status: PublishingInboxItem["status"]) =>
    status === "unread" ? pt.inboxStatusUnread : status === "handled" ? pt.inboxStatusHandled : pt.inboxStatusRead;

  return (
    <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-5 shadow-[0_22px_54px_-48px_var(--harbor-shadow)] md:p-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-3">
            <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
              <InboxIcon className="size-5" />
            </span>
            <h2 className="font-landing-serif text-[24px] font-medium text-[var(--harbor-ink)]">
              {pt.inboxTitle}
            </h2>
          </div>
          <p className="mt-2 max-w-2xl text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
            {pt.inboxDescription}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          onClick={() => void handleSync()}
          disabled={syncing}
          className="h-11 shrink-0 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
        >
          <RefreshCw className={syncing ? "size-4 animate-spin" : "size-4"} />
          {syncing ? pt.inboxSyncing : pt.inboxSync}
        </Button>
      </div>

      <div className="mt-5 flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap gap-1.5">
          {(["all", "unread", "handled"] as const).map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => setFilter(value)}
              className={
                filter === value
                  ? "rounded-full bg-[var(--harbor-cta)] px-4 py-2 text-[13px] font-medium text-[var(--harbor-cta-fg)]"
                  : "rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] px-4 py-2 text-[13px] text-[var(--harbor-text-soft)]"
              }
            >
              {value === "all" ? pt.inboxFilterAll : value === "unread" ? pt.inboxStatusUnread : pt.inboxStatusHandled}
            </button>
          ))}
        </div>
        <select
          aria-label={pt.inboxPlatformFilter}
          value={platformFilter}
          onChange={(event) => setPlatformFilter(event.target.value)}
          className="h-10 rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] px-3 text-[13px] text-[var(--harbor-ink)]"
        >
          <option value="all">{pt.inboxFilterAllPlatforms}</option>
          <option value="cnblogs">博客园</option>
          <option value="csdn">CSDN</option>
          <option value="juejin">稀土掘金</option>
        </select>
        <span className="ml-auto text-[13px] text-[var(--harbor-muted-fg)]">
          {pt.inboxCount(items.length)}
        </span>
      </div>

      {inboxQuery.isLoading ? (
        <p className="py-10 text-center text-[15px] text-[var(--harbor-muted-fg)]">
          {pt.inboxLoading}
        </p>
      ) : items.length === 0 ? (
        <div className="mt-5 flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] bg-[var(--harbor-bg)] px-6 py-12 text-center">
          <span className="flex size-14 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
            <InboxIcon className="size-6" />
          </span>
          <p className="text-[17px] font-medium text-[var(--harbor-ink)]">{pt.inboxEmptyTitle}</p>
          <p className="max-w-lg text-[14px] leading-6 text-[var(--harbor-muted-fg)]">{pt.inboxEmptyHint}</p>
        </div>
      ) : (
        <div className="mt-5 space-y-4">
          {items.map((item) => (
            <article key={item.id} className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-[var(--harbor-accent-soft)] px-2.5 py-1 text-[12px] font-medium text-[var(--harbor-accent-strong)]">
                      {item.platform_label}
                    </span>
                    <span
                      className={
                        item.status === "unread"
                          ? "rounded-full bg-amber-500/12 px-2.5 py-1 text-[12px] font-medium text-amber-800"
                          : item.status === "handled"
                            ? "rounded-full bg-[var(--harbor-accent-soft)] px-2.5 py-1 text-[12px] font-medium text-[var(--harbor-accent-strong)]"
                            : "rounded-full bg-[var(--harbor-surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--harbor-muted-fg)]"
                      }
                    >
                      {statusLabel(item.status)}
                    </span>
                    <span className="text-[13px] text-[var(--harbor-muted-fg)]">{formatTime(item.received_at)}</span>
                  </div>
                  <h3 className="mt-2 text-[17px] leading-7 font-semibold text-[var(--harbor-ink)]">
                    {item.title}
                  </h3>
                  {item.content ? (
                    <p className="mt-1 text-[14px] leading-6 break-words text-[var(--harbor-text-soft)]">
                      {item.content}
                    </p>
                  ) : null}
                </div>
                <div className="flex shrink-0 flex-wrap gap-2">
                  {item.url ? (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex h-9 items-center gap-1.5 rounded-full px-3 text-[13px] font-medium text-[var(--harbor-accent-strong)] hover:bg-[var(--harbor-accent-soft)]"
                    >
                      {pt.inboxOpenSource}
                      <ExternalLink className="size-3.5" />
                    </a>
                  ) : null}
                  {item.status === "unread" ? (
                    <Button
                      type="button"
                      variant="outline"
                      disabled={updatingId === item.id}
                      onClick={() => void handleUpdate(item, { status: "read" })}
                      className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] shadow-none"
                    >
                      <Check className="size-3.5" />
                      {pt.inboxMarkRead}
                    </Button>
                  ) : null}
                </div>
              </div>

              {item.reply_text ? (
                <div className="mt-3 rounded-xl bg-[var(--harbor-panel)] px-3.5 py-2.5 text-[14px] leading-6 text-[var(--harbor-text-soft)]">
                  <span className="font-medium text-[var(--harbor-ink)]">{pt.inboxRecordedReply}：</span>
                  {item.reply_text}
                </div>
              ) : null}

              <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-end">
                <Textarea
                  value={replies[item.id] ?? ""}
                  onChange={(event) =>
                    setReplies((prev) => ({ ...prev, [item.id]: event.target.value }))
                  }
                  placeholder={pt.inboxReplyPlaceholder}
                  rows={2}
                  maxLength={1000}
                  className="min-h-[64px] flex-1 rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 py-2.5 text-[14px] leading-6 shadow-none"
                />
                <Button
                  type="button"
                  disabled={updatingId === item.id || !(replies[item.id] ?? "").trim()}
                  onClick={() =>
                    void handleUpdate(item, {
                      reply_text: replies[item.id] ?? "",
                    })
                  }
                  className="h-11 shrink-0 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
                >
                  <Send className="size-4" />
                  {pt.inboxSaveReply}
                </Button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
