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
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <History className="size-4" />
            {pt.versionHistory}
          </DialogTitle>
          <DialogDescription>{pt.versionHistoryDescription}</DialogDescription>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 gap-4 overflow-hidden md:grid-cols-[220px_minmax(0,1fr)]">
          <div className="min-h-[160px] overflow-y-auto rounded-md border p-2">
            {versionsQuery.isLoading ? (
              <p className="text-muted-foreground p-2 text-sm">
                {pt.versionLoading}
              </p>
            ) : versionsQuery.isError ? (
              <p className="text-destructive p-2 text-sm">
                {pt.versionLoadFailed}
              </p>
            ) : versions.length === 0 ? (
              <div className="p-2 text-center">
                <p className="text-sm font-medium">{pt.versionEmptyTitle}</p>
                <p className="text-muted-foreground mt-1 text-xs">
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
                          ? "bg-accent w-full rounded-md border px-2.5 py-2 text-left"
                          : "hover:bg-accent/60 w-full rounded-md border border-transparent px-2.5 py-2 text-left"
                      }
                    >
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium">
                          v{version.revision}
                        </span>
                        {version.revision === currentRevision ? (
                          <Badge variant="secondary" className="text-[10px]">
                            {pt.versionCurrent}
                          </Badge>
                        ) : null}
                      </div>
                      <p className="mt-1 truncate text-xs">
                        {version.title || pt.untitled}
                      </p>
                      <p className="text-muted-foreground mt-1 text-[11px]">
                        {formatTime(version.updated_at)} ·{" "}
                        {pt.versionChars(version.chars)}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="min-h-[220px] overflow-y-auto rounded-md border p-3">
            {selectedRevision === null ? (
              <p className="text-muted-foreground text-sm">
                {pt.versionSelectHint}
              </p>
            ) : detailQuery.isLoading ? (
              <p className="text-muted-foreground text-sm">
                {pt.checkingAccounts}
              </p>
            ) : detailQuery.isError || !selected ? (
              <p className="text-destructive text-sm">
                {pt.versionDetailFailed}
              </p>
            ) : (
              <div className="space-y-3">
                <div>
                  <p className="text-muted-foreground text-xs">
                    {pt.versionDetailTitle}
                  </p>
                  <h3 className="mt-1 font-medium">
                    {selected.title || pt.untitled}
                  </h3>
                  {selected.summary ? (
                    <p className="text-muted-foreground mt-1 text-sm">
                      {selected.summary}
                    </p>
                  ) : null}
                </div>
                <pre className="bg-muted/40 max-h-[300px] overflow-auto rounded-md p-3 font-mono text-xs leading-5 whitespace-pre-wrap">
                  {selected.content_md || "—"}
                </pre>
                <p className="text-muted-foreground text-xs">
                  {pt.versionRestoreHint}
                </p>
              </div>
            )}
          </div>
        </div>

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={restoring}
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
