"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Images, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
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
  deletePublishingMedia,
  fetchPublishingMedia,
  uploadPublishingMedia,
} from "@/core/publishing/api";
import type { PublishingMedia } from "@/core/publishing/types";

function formatBytes(bytes: number): string {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function formatTime(value: string): string {
  if (!value) return "";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}

export function PublishingMediaLibraryDialog({
  open,
  onOpenChange,
  onUseCover,
  onInsertBody,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onUseCover: (url: string) => void;
  onInsertBody: (media: PublishingMedia) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const mediaQuery = useQuery({
    queryKey: ["publishing", "media"],
    queryFn: () => fetchPublishingMedia(100),
    enabled: open,
  });
  const media = mediaQuery.data ?? [];

  async function handleUpload(file: File | undefined) {
    if (!file || uploading) return;
    if (file.size > 10 * 1024 * 1024) {
      toast.error(pt.mediaLimitHint);
      return;
    }
    setUploading(true);
    try {
      await uploadPublishingMedia(file);
      await queryClient.invalidateQueries({
        queryKey: ["publishing", "media"],
      });
      toast.success(pt.mediaUploaded);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function handleDelete(mediaId: string) {
    if (deletingId) return;
    setDeletingId(mediaId);
    try {
      await deletePublishingMedia(mediaId);
      await queryClient.invalidateQueries({
        queryKey: ["publishing", "media"],
      });
      toast.success(pt.mediaDeleted);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Images className="size-4" />
            {pt.mediaLibrary}
          </DialogTitle>
          <DialogDescription>{pt.mediaLibraryDescription}</DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {mediaQuery.isLoading ? (
            <p className="text-muted-foreground p-4 text-sm">
              {pt.checkingAccounts}
            </p>
          ) : mediaQuery.isError ? (
            <p className="text-destructive p-4 text-sm">{pt.mediaLoadFailed}</p>
          ) : media.length === 0 ? (
            <div className="rounded-md border border-dashed p-8 text-center">
              <p className="text-sm font-medium">{pt.mediaEmptyTitle}</p>
              <p className="text-muted-foreground mt-1 text-sm">
                {pt.mediaEmptyHint}
              </p>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {media.map((item) => (
                <article
                  key={item.id}
                  className="bg-card flex min-w-0 flex-col gap-2 rounded-md border p-3"
                >
                  <div className="bg-muted/40 flex h-40 items-center justify-center overflow-hidden rounded">
                    <img
                      src={item.url}
                      alt={item.original_name || item.name}
                      className="h-full w-full object-contain"
                      loading="lazy"
                    />
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium" title={item.name}>
                      {item.original_name || item.name}
                    </p>
                    <p className="text-muted-foreground mt-1 text-xs">
                      {item.width && item.height
                        ? `${item.width} × ${item.height}`
                        : null}
                      {item.width && item.height && item.bytes ? " · " : null}
                      {formatBytes(item.bytes)}
                      {item.created_at ? ` · ${formatTime(item.created_at)}` : ""}
                    </p>
                    <p
                      className="text-muted-foreground mt-1 truncate text-[11px]"
                      title={item.url}
                    >
                      {item.url}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => onUseCover(item.url)}
                    >
                      <ImagePlus className="size-3.5" />
                      {pt.mediaUseCover}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => onInsertBody(item)}
                    >
                      <Upload className="size-3.5 rotate-90" />
                      {pt.mediaInsert}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="text-destructive hover:text-destructive"
                      onClick={() => void handleDelete(item.id)}
                      disabled={deletingId === item.id}
                      title={pt.mediaDeleteHint}
                    >
                      <Trash2 className="size-3.5" />
                      {pt.mediaDelete}
                    </Button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>

        <DialogFooter className="sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={inputRef}
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp,image/bmp"
              className="hidden"
              onChange={(event) => void handleUpload(event.target.files?.[0])}
            />
            <Button
              type="button"
              size="sm"
              onClick={() => inputRef.current?.click()}
              disabled={uploading}
            >
              <Upload className="size-3.5" />
              {uploading ? pt.mediaUploading : pt.mediaUpload}
            </Button>
            <span className="text-muted-foreground text-xs">
              {pt.mediaLimitHint}
            </span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => onOpenChange(false)}
          >
            {pt.close}
          </Button>
        </DialogFooter>
        <p className="text-muted-foreground text-xs">{pt.mediaDeleteHint}</p>
      </DialogContent>
    </Dialog>
  );
}
