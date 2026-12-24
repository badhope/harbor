"use client";

import { useQuery } from "@tanstack/react-query";
import { History, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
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
  fetchPublishingDraftVersion,
  fetchPublishingDraftVersions,
} from "@/core/publishing/api";
import type { PublishingDraftVersionSummary } from "@/core/publishing/types";

const EMPTY_VERSIONS: PublishingDraftVersionSummary[] = [];

function formatTime(value: string): string {
  if (!value) return "";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}

export function PublishingVersionHistoryDialog({
  draftId,
  open,
  currentRevision,
  restoring,
  onOpenChange,
  onRestore,
}: {
  draftId: string | null;
  open: boolean;
  currentRevision?: number;
  restoring: boolean;
  onOpenChange: (open: boolean) => void;
  onRestore: (revision: number) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [selectedRevision, setSelectedRevision] = useState<number | null>(null);

  const versionsQuery = useQuery({
    queryKey: ["publishing", "versions", draftId],
    queryFn: () => fetchPublishingDraftVersions(draftId!),
    enabled: open && Boolean(draftId),
  });
  const versions = versionsQuery.data ?? EMPTY_VERSIONS;

  useEffect(() => {
    if (!open) {
      setSelectedRevision(null);
      return;
    }
    if (versions.length === 0) return;
    if (
      selectedRevision === null ||
      !versions.some((item) => item.revision === selectedRevision)
    ) {
      setSelectedRevision(versions[0]!.revision);
    }
  }, [open, selectedRevision, versions]);

  const detailQuery = useQuery({
    queryKey: ["publishing", "version", draftId, selectedRevision],
    queryFn: () => fetchPublishingDraftVersion(draftId!, selectedRevision!),
    enabled: open && Boolean(draftId) && selectedRevision !== null,
  });
  const selected = detailQuery.data;
  const selectedIsCurrent = selectedRevision === currentRevision;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden rounded-[24px] p-6 sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 font-landing-serif text-[24px] font-medium">
            <History className="size-5" />
            {pt.versionHistory}
          </DialogTitle>
          <DialogDescription className="text-[14px] leading-6">{pt.versionHistoryDescription}</DialogDescription>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 gap-5 overflow-hidden md:grid-cols-[240px_minmax(0,1fr)]">
          <div className="min-h-[180px] overflow-y-auto rounded-xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-2">
            {versionsQuery.isLoading ? (
              <p className="text-muted-foreground p-3 text-[15px]">
                {pt.versionLoading}
              </p>
            ) : versionsQuery.isError ? (
              <p className="text-destructive p-3 text-[15px]">
                {pt.versionLoadFailed}
              </p>
            ) : versions.length === 0 ? (
              <div className="p-3 text-center">
                <p className="text-[15px] font-medium">{pt.versionEmptyTitle}</p>
                <p className="text-muted-foreground mt-1.5 text-[13px] leading-5">
                  {pt.versionEmptyHint}
                </p>
              </div>
            ) : (
              <div className="space-y-1">
                {versions.map((version) => {
                  const active = version.revision === selectedRevision;
                  return (
                    <button
                      key={version.revision}
                      type="button"
                      onClick={() => setSelectedRevision(version.revision)}
                      className={
                        active
                          ? "border-[var(--harbor-accent)]/30 w-full rounded-xl border bg-[var(--harbor-accent-soft)] px-3 py-2.5 text-left"
                          : "hover:bg-[var(--harbor-bg)] w-full rounded-xl border border-transparent px-3 py-2.5 text-left transition-colors"
                      }
                    >
                      <div className="flex items-center gap-2">
                        <span className="text-[15px] font-medium">
                          v{version.revision}
                        </span>
                        {version.revision === currentRevision ? (
                          <Badge variant="secondary" className="text-[12px]">
                            {pt.versionCurrent}
                          </Badge>
                        ) : null}
                      </div>
                      <p className="mt-1 truncate text-[13px]">
                        {version.title || pt.untitled}
                      </p>
                      <p className="text-muted-foreground mt-1 text-[13px] leading-5">
                        {formatTime(version.updated_at)} ·{" "}
                        {pt.versionChars(version.chars)}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="min-h-[260px] overflow-y-auto rounded-xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] p-4">
            {selectedRevision === null ? (
              <p className="text-muted-foreground text-[15px]">
                {pt.versionSelectHint}
              </p>
            ) : detailQuery.isLoading ? (
              <p className="text-muted-foreground text-[15px]">
                {pt.checkingAccounts}
              </p>
            ) : detailQuery.isError || !selected ? (
              <p className="text-destructive text-[15px]">
                {pt.versionDetailFailed}
              </p>
            ) : (
              <div className="space-y-3">
                <div>
                  <p className="text-[13px] text-[var(--harbor-muted-fg)]">
                    {pt.versionDetailTitle}
                  </p>
                  <h3 className="mt-1.5 text-[18px] font-semibold text-[var(--harbor-ink)]">
                    {selected.title || pt.untitled}
                  </h3>
                  {selected.summary ? (
                    <p className="text-muted-foreground mt-1.5 text-[14px] leading-6">
                      {selected.summary}
                    </p>
                  ) : null}
                </div>
                <pre className="bg-[var(--harbor-surface)] max-h-[320px] overflow-auto rounded-xl p-4 font-mono text-[13px] leading-6 whitespace-pre-wrap">
                  {selected.content_md || "—"}
                </pre>
                <p className="text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
                  {pt.versionRestoreHint}
                </p>
              </div>
            )}
          </div>
        </div>

        <DialogFooter className="gap-3">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={restoring}
            className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[14px] shadow-none"
          >
            {pt.close}
          </Button>
          <Button
            type="button"
            onClick={() => {
              if (selectedRevision !== null) onRestore(selectedRevision);
            }}
            disabled={
              restoring ||
              selectedRevision === null ||
              selectedIsCurrent ||
              detailQuery.isLoading ||
              detailQuery.isError
            }
            className="h-10 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
          >
            <RotateCcw className="size-4" />
            {restoring ? pt.versionRestoring : pt.versionRestore}
            {selectedRevision !== null && !selectedIsCurrent
              ? ` (v${selectedRevision})`
              : ""}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
