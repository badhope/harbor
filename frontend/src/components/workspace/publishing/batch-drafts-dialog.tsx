"use client";

import { Loader2, Play } from "lucide-react";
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
import { batchPublishingDrafts } from "@/core/publishing/api";
import type {
  PublishingDraftBatchResult,
  PublishingDraftSummary,
} from "@/core/publishing/types";

type BatchAction = "preflight" | "publish" | "delete";

export function PublishingBatchDialog({
  open,
  drafts,
  onOpenChange,
  onCompleted,
}: {
  open: boolean;
  drafts: PublishingDraftSummary[];
  onOpenChange: (open: boolean) => void;
  onCompleted: () => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [selected, setSelected] = useState<string[]>([]);
  const [action, setAction] = useState<BatchAction>("preflight");
  const [strict, setStrict] = useState(true);
  const [confirmed, setConfirmed] = useState(false);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<PublishingDraftBatchResult | null>(null);

  useEffect(() => {
    if (open) {
      setSelected([]);
      setResult(null);
      setConfirmed(false);
    }
  }, [open]);

  const needsConfirm = action === "publish" || action === "delete";

  function toggle(id: string) {
    setSelected((current) =>
      current.includes(id)
        ? current.filter((item) => item !== id)
        : [...current, id],
    );
    setConfirmed(false);
  }

  async function run() {
    if (selected.length === 0 || (needsConfirm && !confirmed)) return;
    setRunning(true);
    setResult(null);
    try {
      const response = await batchPublishingDrafts({
        draft_ids: selected,
        action,
        strict,
        confirm: confirmed,
      });
      setResult(response);
      toast.success(
        `${pt.batchSuccess} ${response.success} · ${pt.batchFailed} ${response.failed}`,
      );
      if (response.success > 0) onCompleted();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.batchFailed);
    } finally {
      setRunning(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-x-hidden overflow-y-auto rounded-[24px] p-6 sm:max-w-[720px]">
        <DialogHeader>
          <DialogTitle>{pt.batchOperations}</DialogTitle>
          <DialogDescription>{pt.batchDescription}</DialogDescription>
        </DialogHeader>

        <div className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {(["preflight", "publish", "delete"] as BatchAction[]).map(
              (item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => {
                    setAction(item);
                    setConfirmed(false);
                  }}
                  className={`rounded-full border px-3.5 py-1.5 text-sm ${
                    action === item
                      ? "border-[var(--harbor-accent-strong)] bg-[var(--harbor-accent-soft)] text-[var(--harbor-ink)]"
                      : "border-[var(--harbor-border)] text-[var(--harbor-muted-fg)]"
                  }`}
                >
                  {item === "preflight"
                    ? pt.batchPreflight
                    : item === "publish"
                      ? pt.batchPublish
                      : pt.batchDelete}
                </button>
              ),
            )}
            <label className="ml-auto inline-flex items-center gap-2 text-sm text-[var(--harbor-muted-fg)]">
              <input
                type="checkbox"
                checked={strict}
                onChange={(event) => setStrict(event.target.checked)}
              />
              {pt.batchStrict}
            </label>
          </div>

          <div className="flex items-center justify-between text-sm">
            <span className="text-[var(--harbor-muted-fg)]">
              {selected.length} / {drafts.length}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                className="underline"
                onClick={() => {
                  setSelected(drafts.map((draft) => draft.id));
                  setConfirmed(false);
                }}
              >
                {pt.batchSelectAll}
              </button>
              <button
                type="button"
                className="underline"
                onClick={() => {
                  setSelected([]);
                  setConfirmed(false);
                }}
              >
                {pt.batchSelectNone}
              </button>
            </div>
          </div>

          <div className="max-h-[240px] space-y-1 overflow-y-auto rounded-2xl border border-[var(--harbor-border)] p-2">
            {drafts.map((draft) => (
              <label
                key={draft.id}
                className="flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2 hover:bg-[var(--harbor-accent-soft)]"
              >
                <input
                  type="checkbox"
                  checked={selected.includes(draft.id)}
                  onChange={() => toggle(draft.id)}
                />
                <span className="min-w-0 flex-1 truncate text-sm text-[var(--harbor-ink)]">
                  {draft.title || pt.untitled}
                </span>
                <span className="text-xs text-[var(--harbor-muted-fg)]">
                  {draft.platform}
                </span>
              </label>
            ))}
          </div>

          {needsConfirm ? (
            <label className="flex items-start gap-2 rounded-xl border border-amber-300/60 bg-amber-50/60 p-3 text-sm text-amber-900">
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(event) => setConfirmed(event.target.checked)}
              />
              {pt.batchConfirmHint}
            </label>
          ) : null}

          {result ? (
            <div className="space-y-2">
              <p className="text-sm font-medium">
                {pt.batchResult} · {pt.batchSuccess} {result.success} ·{" "}
                {pt.batchFailed} {result.failed}
              </p>
              <div className="max-h-[220px] space-y-1.5 overflow-y-auto">
                {result.entries.map((entry) => (
                  <div
                    key={`${entry.action}-${entry.draft_id}`}
                    className={`rounded-xl border p-2.5 text-sm ${
                      entry.ok
                        ? "border-emerald-200 bg-emerald-50/50"
                        : "border-rose-200 bg-rose-50/50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-medium">
                        {entry.title || entry.draft_id}
                      </span>
                      <span className="shrink-0 text-xs">
                        {entry.ok ? pt.batchSuccess : pt.batchFailed}
                      </span>
                    </div>
                    {entry.error ? (
                      <p className="mt-1 text-xs text-rose-700">{entry.error}</p>
                    ) : null}
                    {entry.warnings.length > 0 ? (
                      <p className="mt-1 text-xs text-amber-700">
                        {entry.warnings.join("；")}
                      </p>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            {pt.close}
          </Button>
          <Button
            type="button"
            onClick={() => void run()}
            disabled={
              running ||
              selected.length === 0 ||
              (needsConfirm && !confirmed)
            }
          >
            {running ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Play className="size-4" />
            )}
            {running ? pt.batchRunning : pt.batchRun}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
