"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, GitBranch, ListChecks, Sparkles, Trash2 } from "lucide-react";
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
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/core/i18n/hooks";
import {
  addPublishingReview,
  addPublishingTitleVariant,
  cancelPublishingDistributionBatch,
  createPublishingDistribution,
  fetchPublishingDistributionCompare,
  deletePublishingTitleVariant,
  fetchPublishingDistribution,
  fetchPublishingReview,
  fetchPublishingTitleVariants,
  publishPublishingDistribution,
} from "@/core/publishing/api";
import { formatShortDateTime } from "@/core/publishing/format";
import type { PublishingPlatform } from "@/core/publishing/types";

export function PublishingCollabDialog({
  open,
  onOpenChange,
  draftId,
  platforms,
  onApplyTitle,
  onOpenDraft,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draftId: string | null;
  platforms: PublishingPlatform[];
  onApplyTitle: (title: string) => void;
  onOpenDraft: (draftId: string) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();
  const [selectedPlatforms, setSelectedPlatforms] = useState<string[]>([]);
  const [variantTitle, setVariantTitle] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const distributionQuery = useQuery({
    queryKey: ["publishing", "distribution", draftId],
    queryFn: () => fetchPublishingDistribution(draftId!),
    enabled: open && Boolean(draftId),
  });
  const compareQuery = useQuery({
    queryKey: ["publishing", "distribution-compare", draftId],
    queryFn: () => fetchPublishingDistributionCompare(draftId!),
    enabled: open && Boolean(draftId),
  });
  const variantsQuery = useQuery({
    queryKey: ["publishing", "title-variants", draftId],
    queryFn: () => fetchPublishingTitleVariants(draftId!),
    enabled: open && Boolean(draftId),
  });
  const reviewQuery = useQuery({
    queryKey: ["publishing", "review", draftId],
    queryFn: () => fetchPublishingReview(draftId!),
    enabled: open && Boolean(draftId),
  });

  useEffect(() => {
    if (!open) {
      setSelectedPlatforms([]);
      setVariantTitle("");
      setReviewNote("");
      setBusy(null);
    }
  }, [open]);

  const entries = distributionQuery.data?.entries ?? [];
  const existingPlatforms = new Set(entries.map((entry) => entry.platform));
  const availablePlatforms = platforms.filter((platform) => !existingPlatforms.has(platform.id));
  const variants = variantsQuery.data?.variants ?? [];
  const review = reviewQuery.data;

  async function handleCreateDistribution() {
    if (!draftId || busy || selectedPlatforms.length === 0) return;
    setBusy("distribution");
    try {
      await createPublishingDistribution(draftId, selectedPlatforms);
      await queryClient.invalidateQueries({ queryKey: ["publishing", "distribution", draftId] });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "drafts"] });
      setSelectedPlatforms([]);
      toast.success(pt.collabDistributionCreated);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.collabActionFailed);
    } finally {
      setBusy(null);
    }
  }

  async function handleBatchPublish(onlyFailed = false) {
    if (!draftId || busy) return;
    if (!window.confirm(pt.collabBatchPublishConfirm)) return;
    setBusy(onlyFailed ? "batch-retry" : "batch-publish");
    try {
      const result = await publishPublishingDistribution(draftId, undefined, { onlyFailed });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "distribution", draftId] });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "drafts"] });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "publications"] });
      toast.success(`${pt.collabBatchPublishDone} (${result.published}/${result.skipped}/${result.failed})`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.collabActionFailed);
    } finally {
      setBusy(null);
    }
  }

  async function handleCancelBatch() {
    if (!draftId || busy) return;
    try {
      await cancelPublishingDistributionBatch(draftId);
      toast.success(pt.collabBatchCancelled);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.collabActionFailed);
    }
  }

  async function handleAddVariant() {
    if (!draftId || busy || !variantTitle.trim()) return;
    setBusy("variant");
    try {
      await addPublishingTitleVariant(draftId, { title: variantTitle.trim() });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "title-variants", draftId] });
      setVariantTitle("");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.collabActionFailed);
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteVariant(variantId: string) {
    if (!draftId || busy) return;
    setBusy(`variant-${variantId}`);
    try {
      await deletePublishingTitleVariant(draftId, variantId);
      await queryClient.invalidateQueries({ queryKey: ["publishing", "title-variants", draftId] });
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.collabActionFailed);
    } finally {
      setBusy(null);
    }
  }

  async function handleReview(decision: "submitted" | "approved" | "changes_requested") {
    if (!draftId || busy) return;
    setBusy("review");
    try {
      await addPublishingReview(draftId, { decision, note: reviewNote.trim() });
      await queryClient.invalidateQueries({ queryKey: ["publishing", "review", draftId] });
      setReviewNote("");
      toast.success(pt.collabReviewSaved);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.collabActionFailed);
    } finally {
      setBusy(null);
    }
  }

  function reviewLabel(status: string): string {
    if (status === "approved") return pt.collabReviewApproved;
    if (status === "changes_requested") return pt.collabReviewChanges;
    if (status === "submitted") return pt.collabReviewSubmitted;
    return pt.collabReviewNone;
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] max-w-3xl overflow-y-auto rounded-[24px] p-6">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5">
            <GitBranch className="size-5 text-[var(--harbor-accent-strong)]" />
            {pt.collabTitle}
          </DialogTitle>
          <DialogDescription className="text-[14px] leading-6">
            {pt.collabDescription}
          </DialogDescription>
        </DialogHeader>

        <section className="space-y-3">
          <div className="flex items-center gap-2">
            <GitBranch className="size-4 text-[var(--harbor-accent-strong)]" />
            <h3 className="text-[16px] font-semibold text-[var(--harbor-ink)]">{pt.collabDistributionTitle}</h3>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[13px] leading-6 text-[var(--harbor-muted-fg)]">{pt.collabDistributionHint}</p>
            {entries.length > 0 ? (
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy === "batch-retry"}
                  onClick={() => void handleBatchPublish(true)}
                  className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] shadow-none"
                >
                  {pt.collabRetryFailed}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => void handleCancelBatch()}
                  className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] shadow-none"
                >
                  {pt.collabCancelBatch}
                </Button>
                <Button
                  type="button"
                  disabled={busy === "batch-publish"}
                  onClick={() => void handleBatchPublish()}
                  className="h-9 shrink-0 rounded-full bg-[var(--harbor-cta)] px-4 text-[13px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
                >
                  {pt.collabBatchPublish}
                </Button>
              </div>
            ) : null}
          </div>
          {distributionQuery.isLoading ? (
            <p className="text-[14px] text-[var(--harbor-muted-fg)]">{pt.operationsLoading}</p>
          ) : (
            <div className="space-y-2">
              {entries.map((entry) => (
                <div key={entry.draft_id} className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[15px] font-semibold text-[var(--harbor-ink)]">{entry.platform_label}</span>
                      {entry.is_root ? (
                        <span className="rounded-full bg-[var(--harbor-accent-soft)] px-2.5 py-0.5 text-[12px] text-[var(--harbor-accent-strong)]">
                          {pt.collabRoot}
                        </span>
                      ) : null}
                      <span className="rounded-full bg-[var(--harbor-surface)] px-2.5 py-0.5 text-[12px] text-[var(--harbor-muted-fg)]">
                        {entry.status === "draft" ? pt.collabStatusDraft : entry.status === "verified" ? pt.collabStatusPublished : entry.status}
                      </span>
                      {entry.review_status === "submitted" ? (
                        <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-[12px] text-amber-900">
                          {pt.collabReviewPending}
                        </span>
                      ) : entry.review_status === "changes_requested" ? (
                        <span className="rounded-full bg-destructive/10 px-2.5 py-0.5 text-[12px] text-destructive">
                          {pt.collabReviewChangesRequested}
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-1 line-clamp-1 text-[14px] text-[var(--harbor-text-soft)]">
                      {entry.title || pt.untitled}
                    </p>
                    {entry.error ? (
                      <p className="mt-1 text-[12px] leading-5 text-destructive">
                        {entry.error_label ? `${entry.error_label}：` : ""}
                        {entry.error_hint ?? entry.error}
                      </p>
                    ) : null}
                    {(() => {
                      const diff = compareQuery.data?.entries.find((item) => item.draft_id === entry.draft_id);
                      if (!diff || diff.diff_fields.length === 0) return null;
                      return (
                        <p className="mt-1 text-[12px] leading-5 text-[var(--harbor-muted-fg)]">
                          {pt.collabDiffFields(diff.diff_fields.join(" / "))}
                        </p>
                      );
                    })()}
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {entry.publication_url ? (
                      <a
                        href={entry.publication_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-[13px] font-medium text-[var(--harbor-accent-strong)]"
                      >
                        {pt.viewPublished}
                      </a>
                    ) : null}
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => {
                        onOpenChange(false);
                        onOpenDraft(entry.draft_id);
                      }}
                      className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[13px] shadow-none"
                    >
                      {pt.openDraft}
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
          {availablePlatforms.length > 0 ? (
            <div className="rounded-2xl border border-dashed border-[var(--harbor-border-strong)] p-4">
              <p className="text-[13px] text-[var(--harbor-muted-fg)]">{pt.collabCreateFor}:</p>
              <div className="mt-2.5 flex flex-wrap gap-2">
                {availablePlatforms.map((platform) => {
                  const active = selectedPlatforms.includes(platform.id);
                  return (
                    <button
                      key={platform.id}
                      type="button"
                      onClick={() =>
                        setSelectedPlatforms((prev) =>
                          active ? prev.filter((id) => id !== platform.id) : [...prev, platform.id],
                        )
                      }
                      className={
                        active
                          ? "rounded-full bg-[var(--harbor-cta)] px-4 py-2 text-[13px] font-medium text-[var(--harbor-cta-fg)]"
                          : "rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] px-4 py-2 text-[13px] text-[var(--harbor-text-soft)]"
                      }
                    >
                      {platform.name}
                    </button>
                  );
                })}
              </div>
              <Button
                type="button"
                disabled={busy === "distribution" || selectedPlatforms.length === 0}
                onClick={() => void handleCreateDistribution()}
                className="mt-3 h-10 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
              >
                {pt.collabCreateDistribution}
              </Button>
            </div>
          ) : null}
        </section>

        <section className="space-y-3 border-t border-[var(--harbor-border-soft)] pt-5">
          <div className="flex items-center gap-2">
            <Sparkles className="size-4 text-[var(--harbor-accent-strong)]" />
            <h3 className="text-[16px] font-semibold text-[var(--harbor-ink)]">{pt.collabTitlesTitle}</h3>
          </div>
          <p className="text-[13px] leading-6 text-[var(--harbor-muted-fg)]">{pt.collabTitlesHint}</p>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input
              value={variantTitle}
              onChange={(event) => setVariantTitle(event.target.value)}
              placeholder={pt.collabTitlePlaceholder}
              maxLength={200}
              className="h-11 flex-1 rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[15px] shadow-none"
            />
            <Button
              type="button"
              disabled={busy === "variant" || !variantTitle.trim()}
              onClick={() => void handleAddVariant()}
              className="h-11 shrink-0 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              {pt.collabAddTitle}
            </Button>
          </div>
          {variants.length > 0 ? (
            <div className="space-y-2">
              {variants.map((variant) => (
                <div key={variant.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] px-4 py-3">
                  <p className="min-w-0 flex-1 text-[14px] leading-6 text-[var(--harbor-ink)]">{variant.title}</p>
                  <div className="flex shrink-0 items-center gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => {
                        onApplyTitle(variant.title);
                        onOpenChange(false);
                      }}
                      className="h-8 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[13px] shadow-none"
                    >
                      {pt.collabUseTitle}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      disabled={busy === `variant-${variant.id}`}
                      onClick={() => void handleDeleteVariant(variant.id)}
                      className="h-8 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[13px] text-destructive shadow-none"
                    >
                      <Trash2 className="size-3.5" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          ) : null}
        </section>

        <section className="space-y-3 border-t border-[var(--harbor-border-soft)] pt-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <ListChecks className="size-4 text-[var(--harbor-accent-strong)]" />
              <h3 className="text-[16px] font-semibold text-[var(--harbor-ink)]">{pt.collabReviewTitle}</h3>
            </div>
            <span className="rounded-full bg-[var(--harbor-accent-soft)] px-3 py-1 text-[13px] font-medium text-[var(--harbor-accent-strong)]">
              {reviewLabel(review?.status ?? "none")}
            </span>
          </div>
          <Textarea
            value={reviewNote}
            onChange={(event) => setReviewNote(event.target.value)}
            placeholder={pt.collabReviewPlaceholder}
            rows={2}
            maxLength={500}
            className="min-h-[64px] rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 py-2.5 text-[14px] leading-6 shadow-none"
          />
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={busy === "review"}
              onClick={() => void handleReview("submitted")}
              className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none"
            >
              {pt.collabReviewSubmit}
            </Button>
            <Button
              type="button"
              disabled={busy === "review"}
              onClick={() => void handleReview("approved")}
              className="h-10 rounded-full bg-[var(--harbor-cta)] px-4 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              <CheckCircle2 className="size-4" />
              {pt.collabReviewApprove}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={busy === "review"}
              onClick={() => void handleReview("changes_requested")}
              className="h-10 rounded-full border-destructive/30 bg-[var(--harbor-panel)] px-4 text-[14px] text-destructive shadow-none"
            >
              {pt.collabReviewReturn}
            </Button>
          </div>
          {review && review.entries.length > 0 ? (
            <div className="space-y-2">
              {review.entries.slice(-5).reverse().map((entry) => (
                <div key={entry.id} className="rounded-xl bg-[var(--harbor-bg)] px-3.5 py-2.5 text-[13px] leading-6">
                  <span className="font-medium text-[var(--harbor-ink)]">{reviewLabel(entry.decision)}</span>
                  <span className="ml-2 text-[var(--harbor-muted-fg)]">{formatShortDateTime(entry.created_at)}</span>
                  {entry.note ? <p className="mt-0.5 text-[var(--harbor-text-soft)]">{entry.note}</p> : null}
                </div>
              ))}
            </div>
          ) : null}
        </section>

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            className="h-11 rounded-full px-5 text-[15px]"
          >
            {pt.close}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
