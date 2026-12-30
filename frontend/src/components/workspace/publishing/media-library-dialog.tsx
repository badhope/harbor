"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Images, Star, Trash2, Upload } from "lucide-react";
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
  updatePublishingMedia,
  uploadPublishingMedia,
} from "@/core/publishing/api";
import { formatDateTime as formatTime } from "@/core/publishing/format";
import type { PublishingMedia } from "@/core/publishing/types";

function formatBytes(bytes: number): string {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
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
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const [folderFilter, setFolderFilter] = useState("");
  const [folderDrafts, setFolderDrafts] = useState<Record<string, string>>({});

  const mediaQuery = useQuery({
    queryKey: ["publishing", "media"],
    queryFn: () => fetchPublishingMedia(100),
    enabled: open,
  });
  const allMedia = mediaQuery.data ?? [];
  const media = allMedia.filter((item) => {
    if (favoriteOnly && !item.favorite) return false;
    const query = folderFilter.trim().toLowerCase();
    if (query && !(item.folder ?? "").toLowerCase().includes(query)) return false;
    return true;
  });

  async function handleToggleFavorite(item: PublishingMedia) {
    try {
      await updatePublishingMedia(item.id, { favorite: !item.favorite });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "media"] });
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    }
  }

  async function handleSaveFolder(item: PublishingMedia) {
    const nextFolder = (folderDrafts[item.id] ?? item.folder ?? "").trim();
    if (nextFolder === (item.folder ?? "")) return;
    try {
      await updatePublishingMedia(item.id, { folder: nextFolder });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "media"] });
      toast.success(pt.mediaFolderSaved);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    }
  }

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
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden rounded-[24px] p-6 sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 font-landing-serif text-[24px] font-medium">
            <Images className="size-5" />
            {pt.mediaLibrary}
          </DialogTitle>
          <DialogDescription className="text-[14px] leading-6">{pt.mediaLibraryDescription}</DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-2 py-1">
          <Button
            type="button"
            variant={favoriteOnly ? "default" : "outline"}
            onClick={() => setFavoriteOnly((value) => !value)}
            className="h-9 rounded-full px-3.5 text-[13px] shadow-none"
          >
            <Star className={`size-3.5 ${favoriteOnly ? "fill-current" : ""}`} />
            {pt.mediaFavoriteOnly}
          </Button>
          <input
            value={folderFilter}
            onChange={(event) => setFolderFilter(event.target.value)}
            placeholder={pt.mediaFolderFilter}
            className="h-9 min-w-[160px] rounded-full border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] outline-none"
          />
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {mediaQuery.isLoading ? (
            <p className="text-muted-foreground p-6 text-center text-[15px]">
              {pt.checkingAccounts}
            </p>
          ) : mediaQuery.isError ? (
            <p className="text-destructive p-6 text-center text-[15px]">{pt.mediaLoadFailed}</p>
          ) : media.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[var(--harbor-border-strong)] bg-[var(--harbor-bg)] p-10 text-center">
              <p className="text-[17px] font-medium">{pt.mediaEmptyTitle}</p>
              <p className="text-muted-foreground mt-2 text-[14px] leading-6">
                {pt.mediaEmptyHint}
              </p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              {media.map((item) => (
                <article
                  key={item.id}
                  className="flex min-w-0 flex-col gap-3 rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4"
                >
                  <div className="bg-[var(--harbor-muted)] flex h-44 items-center justify-center overflow-hidden rounded-xl">
                    <img
                      src={item.url}
                      alt={item.original_name || item.name}
                      className="h-full w-full object-contain"
                      loading="lazy"
                    />
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-[15px] font-medium" title={item.name}>
                      {item.original_name || item.name}
                    </p>
                    <p className="text-muted-foreground mt-1.5 text-[13px] leading-5">
                      {item.width && item.height
                        ? `${item.width} × ${item.height}`
                        : null}
                      {item.width && item.height && item.bytes ? " · " : null}
                      {formatBytes(item.bytes)}
                      {item.created_at ? ` · ${formatTime(item.created_at)}` : ""}
                    </p>
                    <p
                      className="text-muted-foreground mt-1 truncate text-[12px]"
                      title={item.url}
                    >
                      {item.url}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      value={folderDrafts[item.id] ?? item.folder ?? ""}
                      onChange={(event) =>
                        setFolderDrafts((current) => ({ ...current, [item.id]: event.target.value }))
                      }
                      onBlur={() => void handleSaveFolder(item)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") void handleSaveFolder(item);
                      }}
                      placeholder={pt.mediaFolderPlaceholder}
                      className="h-8 min-w-0 flex-1 rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-3 text-[12px] outline-none"
                    />
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => void handleToggleFavorite(item)}
                      className="h-8 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[12px] shadow-none"
                    >
                      <Star className={`size-3.5 ${item.favorite ? "fill-current" : ""}`} />
                      {item.favorite ? pt.mediaUnfavorite : pt.mediaFavorite}
                    </Button>
                  </div>
                  <div className="flex flex-wrap gap-2 border-t border-[var(--harbor-border-soft)] pt-3">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => onUseCover(item.url)}
                      className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] shadow-none"
                    >
                      <ImagePlus className="size-3.5" />
                      {pt.mediaUseCover}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => onInsertBody(item)}
                      className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] shadow-none"
                    >
                      <Upload className="size-3.5 rotate-90" />
                      {pt.mediaInsert}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      className="text-destructive hover:text-destructive h-9 rounded-full px-3 text-[13px]"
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

        <DialogFooter className="gap-3 sm:justify-between">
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
              onClick={() => inputRef.current?.click()}
              disabled={uploading}
              className="h-10 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              <Upload className="size-3.5" />
              {uploading ? pt.mediaUploading : pt.mediaUpload}
            </Button>
            <span className="text-muted-foreground text-[13px] leading-5">
              {pt.mediaLimitHint}
            </span>
          </div>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[14px] shadow-none"
          >
            {pt.close}
          </Button>
        </DialogFooter>
        <p className="text-[13px] leading-5 text-[var(--harbor-muted-fg)]">{pt.mediaDeleteHint}</p>
      </DialogContent>
    </Dialog>
  );
}
