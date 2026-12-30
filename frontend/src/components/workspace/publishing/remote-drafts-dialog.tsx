"use client";

import { Loader2, RefreshCw, Trash2, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useI18n } from "@/core/i18n/hooks";
import {
  deletePublishingRemoteDraft,
  fetchPublishingDrafts,
  fetchPublishingRemoteDrafts,
  updatePublishingRemoteDraft,
} from "@/core/publishing/api";
import type {
  PublishingDraftSummary,
  PublishingPlatform,
  PublishingRemoteDraft,
} from "@/core/publishing/types";

export function PublishingRemoteDraftsDialog({
  open,
  platform,
  onOpenChange,
}: {
  open: boolean;
  platform: PublishingPlatform | null;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [items, setItems] = useState<PublishingRemoteDraft[]>([]);
  const [drafts, setDrafts] = useState<PublishingDraftSummary[]>([]);
  const [selectedDraft, setSelectedDraft] = useState<Record<string, string>>(
    {},
  );
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load(platformId: string) {
    setLoading(true);
    setError(null);
    try {
      const [remote, local] = await Promise.all([
        fetchPublishingRemoteDrafts(platformId),
        fetchPublishingDrafts(),
      ]);
      setItems(remote);
      setDrafts(local);
    } catch (caught) {
      const message =
        caught instanceof Error ? caught.message : pt.remoteDraftsLoadFailed;
      setError(message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (open && platform) {
      setItems([]);
      setSelectedDraft({});
      setConfirmDeleteId(null);
      void load(platform.id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, platform?.id]);

  async function handleUpdate(item: PublishingRemoteDraft) {
    if (!platform) return;
    const draftId = selectedDraft[item.id];
    if (!draftId) return;
    setBusyId(item.id);
    try {
      await updatePublishingRemoteDraft(platform.id, item.id, draftId);
      toast.success(pt.remoteUpdated);
      await load(platform.id);
    } catch (caught) {
      toast.error(
        caught instanceof Error ? caught.message : pt.remoteUpdateFailed,
      );
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(item: PublishingRemoteDraft) {
    if (!platform) return;
    setBusyId(item.id);
    try {
      await deletePublishingRemoteDraft(platform.id, item.id);
      toast.success(pt.remoteDeleted);
      setConfirmDeleteId(null);
      await load(platform.id);
    } catch (caught) {
      toast.error(
        caught instanceof Error ? caught.message : pt.remoteDeleteFailed,
      );
    } finally {
      setBusyId(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-x-hidden overflow-y-auto rounded-[24px] p-6 sm:max-w-[760px]">
        <DialogHeader>
          <DialogTitle>
            {pt.remoteDrafts}
            {platform ? ` · ${platform.name}` : ""}
          </DialogTitle>
          <DialogDescription>{pt.remoteDraftsHint}</DialogDescription>
        </DialogHeader>

        <div className="min-w-0 space-y-3">
          <div className="flex justify-end">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={loading || !platform}
              onClick={() => platform && void load(platform.id)}
            >
              <RefreshCw
                className={loading ? "size-3.5 animate-spin" : "size-3.5"}
              />
              {pt.refreshRemoteDrafts}
            </Button>
          </div>

          {loading && items.length === 0 ? (
            <div className="flex items-center justify-center gap-2 py-10 text-sm text-[var(--harbor-muted-fg)]">
              <Loader2 className="size-4 animate-spin" />
              {pt.loadingRemoteDrafts}
            </div>
          ) : error ? (
            <p className="rounded-xl bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          ) : items.length === 0 ? (
            <p className="rounded-xl border border-dashed border-[var(--harbor-border)] px-4 py-10 text-center text-sm text-[var(--harbor-muted-fg)]">
              {pt.remoteDraftsEmpty}
            </p>
          ) : (
            <div className="space-y-2">
              {items.map((item) => (
                <article
                  key={item.id}
                  className="rounded-2xl border border-[var(--harbor-border)] p-3.5"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <a
                        href={item.url || undefined}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="block truncate text-[15px] font-medium text-[var(--harbor-ink)] underline-offset-2 hover:underline"
                      >
                        {item.title || pt.untitled}
                      </a>
                      <p className="mt-0.5 font-mono text-xs text-[var(--harbor-muted-fg)]">
                        #{item.id}
                        {item.updated_at ? ` · ${item.updated_at}` : ""}
                      </p>
                    </div>
                    {confirmDeleteId === item.id ? (
                      <div className="flex shrink-0 items-center gap-2">
                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          disabled={busyId === item.id}
                          onClick={() => void handleDelete(item)}
                        >
                          {pt.deleteRemoteConfirm}
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busyId === item.id}
                          onClick={() => setConfirmDeleteId(null)}
                        >
                          {pt.cancel ?? "取消"}
                        </Button>
                      </div>
                    ) : (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busyId === item.id}
                        onClick={() => setConfirmDeleteId(item.id)}
                        className="shrink-0 text-destructive"
                      >
                        <Trash2 className="size-3.5" />
                        {pt.deleteRemote}
                      </Button>
                    )}
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <select
                      value={selectedDraft[item.id] ?? ""}
                      onChange={(event) =>
                        setSelectedDraft((current) => ({
                          ...current,
                          [item.id]: event.target.value,
                        }))
                      }
                      className="h-9 min-w-0 flex-1 rounded-full border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-sm"
                    >
                      <option value="">{pt.selectLocalDraft}</option>
                      {drafts.map((draft) => (
                        <option key={draft.id} value={draft.id}>
                          {draft.title || pt.untitled} · {draft.platform}
                        </option>
                      ))}
                    </select>
                    <Button
                      type="button"
                      size="sm"
                      disabled={
                        busyId === item.id || !selectedDraft[item.id]
                      }
                      onClick={() => void handleUpdate(item)}
                    >
                      {busyId === item.id ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Upload className="size-3.5" />
                      )}
                      {pt.updateFromLocal}
                    </Button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {pt.close}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
