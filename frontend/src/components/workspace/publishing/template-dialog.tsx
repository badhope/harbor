"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Save, Trash2 } from "lucide-react";
import { useState } from "react";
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
import { useI18n } from "@/core/i18n/hooks";
import {
  createPublishingTemplate,
  deletePublishingTemplate,
  fetchPublishingTemplates,
} from "@/core/publishing/api";
import type {
  PublishingDraftInput,
  PublishingPlatform,
  PublishingTemplate,
} from "@/core/publishing/types";

export function PublishingTemplateDialog({
  open,
  onOpenChange,
  currentDraft,
  platforms,
  onApply,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  currentDraft: PublishingDraftInput | null;
  platforms: PublishingPlatform[];
  onApply: (template: PublishingTemplate) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const templatesQuery = useQuery({
    queryKey: ["publishing", "templates"],
    queryFn: fetchPublishingTemplates,
    enabled: open,
    staleTime: 15_000,
  });
  const templates = templatesQuery.data ?? [];

  async function handleSaveCurrent() {
    const cleaned = name.trim();
    if (!cleaned || !currentDraft || saving) return;
    setSaving(true);
    try {
      await createPublishingTemplate({
        name: cleaned,
        platform: currentDraft.platform,
        type: currentDraft.type,
        title: currentDraft.title ?? "",
        summary: currentDraft.summary ?? "",
        content_md: currentDraft.content_md ?? "",
        tags: currentDraft.tags ?? [],
      });
      setName("");
      await queryClient.invalidateQueries({
        queryKey: ["publishing", "templates"],
      });
      toast.success(pt.templateSaved);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.templateSaveFailed);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(templateId: string) {
    if (deletingId) return;
    setDeletingId(templateId);
    try {
      await deletePublishingTemplate(templateId);
      await queryClient.invalidateQueries({
        queryKey: ["publishing", "templates"],
      });
      toast.success(pt.templateDeleted);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.templateSaveFailed);
    } finally {
      setDeletingId(null);
    }
  }

  function platformName(platformId: string): string {
    return platforms.find((item) => item.id === platformId)?.name ?? platformId;
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] max-w-2xl overflow-y-auto rounded-[24px] p-6">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5">
            <BookOpen className="size-5 text-[var(--harbor-accent-strong)]" />
            {pt.templates}
          </DialogTitle>
          <DialogDescription className="text-[14px] leading-6">
            {pt.templatesDescription}
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-2.5 rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4 sm:flex-row">
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={pt.templateNamePlaceholder}
            maxLength={80}
            disabled={saving || !currentDraft}
            className="h-11 min-w-0 flex-1 rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[15px] shadow-none"
          />
          <Button
            type="button"
            onClick={() => void handleSaveCurrent()}
            disabled={saving || !currentDraft || !name.trim()}
            className="h-11 shrink-0 rounded-full bg-[var(--harbor-cta)] px-5 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
          >
            <Save className="size-4" />
            {saving ? pt.templateSaving : pt.templateSaveCurrent}
          </Button>
        </div>

        {templatesQuery.isLoading ? (
          <p className="py-8 text-center text-[15px] text-[var(--harbor-muted-fg)]">
            {pt.operationsLoading}
          </p>
        ) : templates.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] px-6 py-10 text-center">
            <BookOpen className="size-7 text-[var(--harbor-accent-strong)]" />
            <p className="text-[17px] font-medium text-[var(--harbor-ink)]">
              {pt.templateEmptyTitle}
            </p>
            <p className="max-w-md text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
              {pt.templateEmptyHint}
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {templates.map((template) => (
              <article
                key={template.id}
                className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h3 className="text-[16px] leading-6 font-semibold text-[var(--harbor-ink)]">
                      {template.name}
                    </h3>
                    <p className="mt-1 text-[13px] text-[var(--harbor-muted-fg)]">
                      {platformName(template.platform)} · {template.type === "post" ? pt.post : pt.article}
                      {template.tags.length > 0 ? ` · ${template.tags.join(" / ")}` : ""}
                    </p>
                    {template.title ? (
                      <p className="mt-2 text-[14px] leading-6 text-[var(--harbor-text-soft)]">
                        {template.title}
                      </p>
                    ) : null}
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Button
                      type="button"
                      onClick={() => onApply(template)}
                      className="h-10 rounded-full bg-[var(--harbor-cta)] px-4 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
                    >
                      {pt.templateApply}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => void handleDelete(template.id)}
                      disabled={deletingId === template.id}
                      className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] text-destructive shadow-none hover:bg-destructive/5"
                    >
                      <Trash2 className="size-4" />
                      {pt.templateDelete}
                    </Button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}

        <DialogFooter>
          <p className="mr-auto hidden max-w-md text-[13px] leading-5 text-[var(--harbor-muted-fg)] sm:block">
            {pt.templateApplyHint}
          </p>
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
