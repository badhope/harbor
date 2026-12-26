"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Sparkles, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/core/i18n/hooks";
import { assistPublishingDraftStream, fetchPublishingAssistUsage } from "@/core/publishing/api";
import { formatTokenCount } from "@/core/publishing/format";
import type {
  PublishingAssistAction,
  PublishingAssistResult,
} from "@/core/publishing/types";

export interface PublishingAiApplyPatch {
  title?: string;
  summary?: string;
  content_md?: string;
  tags?: string[];
}

const ACTIONS: PublishingAssistAction[] = ["draft", "polish", "metadata"];

export function PublishingAiWritingDialog({
  open,
  onOpenChange,
  platform,
  platformName,
  title,
  summary,
  contentMd,
  tags,
  onApply,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  platform: string;
  platformName: string;
  title: string;
  summary: string;
  contentMd: string;
  tags: string[];
  onApply: (patch: PublishingAiApplyPatch) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();
  const usageQuery = useQuery({
    queryKey: ["publishing", "assist-usage"],
    queryFn: fetchPublishingAssistUsage,
    enabled: open,
    staleTime: 0,
  });
  const usage = usageQuery.data;
  const [action, setAction] = useState<PublishingAssistAction>("draft");
  const [instructions, setInstructions] = useState("");
  const [result, setResult] = useState<PublishingAssistResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [streamText, setStreamText] = useState("");
  const [attemptLabel, setAttemptLabel] = useState("");
  const [editingBrief, setEditingBrief] = useState(true);
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (open) return;
    requestIdRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setAction("draft");
    setInstructions("");
    setResult(null);
    setError(null);
    setLoading(false);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(true);
  }, [open]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const actionLabels: Record<PublishingAssistAction, string> = {
    draft: pt.aiActionDraft,
    polish: pt.aiActionPolish,
    metadata: pt.aiActionMetadata,
  };
  const actionHints: Record<PublishingAssistAction, string> = {
    draft: pt.aiActionDraftHint,
    polish: pt.aiActionPolishHint,
    metadata: pt.aiActionMetadataHint,
  };
  const instructionPlaceholders: Record<PublishingAssistAction, string> = {
    draft: pt.aiInstructionsPlaceholderDraft,
    polish: pt.aiInstructionsPlaceholderPolish,
    metadata: pt.aiInstructionsPlaceholderMetadata,
  };

  function changeAction(next: PublishingAssistAction) {
    if (next === action || loading) return;
    setAction(next);
    setResult(null);
    setError(null);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(true);
  }

  function cancelGeneration() {
    requestIdRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(false);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(true);
  }

  async function generate() {
    const requestId = ++requestIdRef.current;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    setResult(null);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(false);
    try {
      await assistPublishingDraftStream(
        {
          action,
          instructions: instructions.trim(),
          platform,
          title,
          summary,
          content_md: contentMd,
          tags,
        },
        {
          signal: controller.signal,
          onEvent: (event) => {
            if (requestId !== requestIdRef.current) return;
            if (event.type === "attempt") {
              setAttemptLabel(event.model_label);
              setStreamText("");
            } else if (event.type === "delta") {
              setStreamText((previous) => previous + event.text);
            } else if (event.type === "done") {
              setResult(event.result);
              setStreamText("");
              setEditingBrief(false);
            } else if (event.type === "error") {
              setError(event.message);
              setEditingBrief(true);
            }
          },
        },
      );
    } catch (err) {
      if (requestId !== requestIdRef.current || controller.signal.aborted) {
        return;
      }
      setError(err instanceof Error && err.message ? err.message : pt.aiErrorFallback);
      setEditingBrief(true);
    } finally {
      if (requestId === requestIdRef.current) {
        setLoading(false);
      }
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      void queryClient.invalidateQueries({
        queryKey: ["publishing", "assist-usage"],
      });
    }
  }

  function applyResult() {
    if (!result) return;
    const patch: PublishingAiApplyPatch = {};
    if (typeof result.title === "string") patch.title = result.title;
    if (typeof result.summary === "string") patch.summary = result.summary;
    if (typeof result.content_md === "string") patch.content_md = result.content_md;
    if (Array.isArray(result.tags)) patch.tags = result.tags;
    onApply(patch);
    onOpenChange(false);
  }

  const hasContentField = typeof result?.content_md === "string";
  const hasMetadataField =
    typeof result?.title === "string" ||
    typeof result?.summary === "string" ||
    Array.isArray(result?.tags);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-[26px] p-6 sm:max-w-3xl sm:p-7">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5 font-landing-serif text-[24px] font-medium text-[var(--harbor-ink)]">
            <span className="flex size-9 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
              <Sparkles className="size-[18px]" />
            </span>
            {pt.aiWriting}
          </DialogTitle>
          <DialogDescription className="text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
            {pt.aiWritingDescription}
          </DialogDescription>
          {usage ? (
            <div className="flex flex-wrap items-center gap-2 pt-1 text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--harbor-accent)]/25 bg-[var(--harbor-accent-soft)]/60 px-3 py-1 font-medium text-[var(--harbor-accent-strong)]">
                {pt.aiUsageToday(usage.today.requests)}
              </span>
              <span className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-3 py-1">
                {pt.aiUsageTokens(formatTokenCount(usage.today.total_tokens))}
              </span>
              <span className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-3 py-1">
                {pt.aiUsageTotal(usage.totals.requests)}
              </span>
            </div>
          ) : null}
        </DialogHeader>

        <div className="space-y-5 pt-1">
          {(loading || result) && !editingBrief ? (
            <div className="flex flex-col gap-3 rounded-[18px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                  {actionLabels[action]} · {platformName}
                </p>
                <p className="mt-1 line-clamp-2 text-[15px] leading-7 text-[var(--harbor-ink)]">
                  {instructions.trim() || actionHints[action]}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                onClick={() => setEditingBrief(true)}
                disabled={loading}
                className="h-10 shrink-0 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none disabled:opacity-50"
              >
                {pt.aiEditBrief}
              </Button>
            </div>
          ) : (
            <>
          <div>
            <div className="flex flex-wrap gap-2.5">
              {ACTIONS.map((item) => {
                const active = action === item;
                return (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={active}
                    disabled={loading}
                    onClick={() => changeAction(item)}
                    className={
                      active
                        ? "rounded-full border border-[var(--harbor-accent-strong)] bg-[var(--harbor-accent-soft)] px-5 py-2.5 text-[15px] font-medium text-[var(--harbor-accent-strong)] disabled:opacity-60"
                        : "rounded-full border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 py-2.5 text-[15px] text-[var(--harbor-ink)] transition-colors hover:bg-[var(--harbor-accent-soft)] disabled:opacity-60"
                    }
                  >
                    {actionLabels[item]}
                  </button>
                );
              })}
            </div>
            <p className="mt-3 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
              {actionHints[action]} · {platformName}
            </p>
          </div>

          <div className="space-y-2.5">
            <label
              htmlFor="publishing-ai-instructions"
              className="block text-[16px] font-medium text-[var(--harbor-ink)]"
            >
              {pt.aiInstructionsLabel}
            </label>
            <Textarea
              id="publishing-ai-instructions"
              value={instructions}
              onChange={(event) => setInstructions(event.target.value)}
              placeholder={instructionPlaceholders[action]}
              rows={4}
              maxLength={2000}
              disabled={loading}
              className="min-h-[128px] rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 py-3 text-[16px] leading-8 shadow-none"
            />
          </div>
            </>
          )}

          {error ? (
            <Alert variant="destructive" className="rounded-[18px] p-4">
              <AlertDescription className="text-[15px] leading-7 break-words">
                {error}
              </AlertDescription>
            </Alert>
          ) : null}

          {loading ? (
            <div className="space-y-3 rounded-[22px] border border-[var(--harbor-accent)]/25 bg-[var(--harbor-accent-soft)]/45 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-2 text-[15px] font-medium text-[var(--harbor-accent-strong)]">
                  <Loader2 className="size-[18px] animate-spin" />
                  {attemptLabel ? pt.aiStreamingWithModel(attemptLabel) : pt.aiGenerating}
                </span>
                {streamText ? (
                  <span className="text-[13px] text-[var(--harbor-muted-fg)]">
                    {pt.aiStreamChars(streamText.length)}
                  </span>
                ) : null}
              </div>
              {streamText ? (
                <Textarea
                  readOnly
                  value={streamText}
                  rows={8}
                  className="max-h-[300px] min-h-[180px] rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] p-4 font-mono text-[14px] leading-7 shadow-none"
                />
              ) : (
                <p className="text-[14px] leading-7 text-[var(--harbor-muted-fg)]">
                  {action === "metadata" ? pt.aiStreamingMetadataHint : pt.aiStreamingHint}
                </p>
              )}
            </div>
          ) : null}

          {result ? (
            <div className="space-y-4 rounded-[22px] border border-[var(--harbor-accent)]/25 bg-[var(--harbor-accent-soft)]/45 p-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="text-[18px] font-semibold text-[var(--harbor-ink)]">
                  {pt.aiResultTitle}
                </h3>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-3 py-1.5 text-[13px] text-[var(--harbor-muted-fg)]">
                  <Sparkles className="size-3.5" />
                  {pt.aiModelUsed}：{result.model_label}
                </span>
              </div>

              {result.warnings.length > 0 ? (
                <div className="rounded-[16px] border border-[#c7a86a]/35 bg-[#c7a86a]/10 px-4 py-3 text-[14px] leading-7 text-[#765a24]">
                  <p className="font-medium">{pt.aiWarningsLabel}</p>
                  <ul className="mt-1 list-disc space-y-1 pl-5">
                    {result.warnings.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {typeof result.title === "string" ? (
                <div className="space-y-1.5">
                  <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                    {pt.fieldTitle}
                  </p>
                  <p className="rounded-[14px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-3 text-[17px] leading-8 font-medium text-[var(--harbor-ink)]">
                    {result.title || "—"}
                  </p>
                </div>
              ) : null}

              {typeof result.summary === "string" ? (
                <div className="space-y-1.5">
                  <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                    {pt.fieldSummary}
                  </p>
                  <p className="rounded-[14px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-3 text-[15px] leading-7 text-[var(--harbor-text-soft)]">
                    {result.summary || "—"}
                  </p>
                </div>
              ) : null}

              {Array.isArray(result.tags) ? (
                <div className="space-y-2">
                  <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                    {pt.fieldTags}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {result.tags.length > 0 ? (
                      result.tags.map((tag) => (
                        <span
                          key={tag}
                          className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-3 py-1.5 text-[14px] text-[var(--harbor-text-soft)]"
                        >
                          {tag}
                        </span>
                      ))
                    ) : (
                      <span className="text-[14px] text-[var(--harbor-muted-fg)]">—</span>
                    )}
                  </div>
                </div>
              ) : null}

              {hasContentField ? (
                <div className="space-y-1.5">
                  <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                    {pt.fieldContent}
                  </p>
                  <Textarea
                    readOnly
                    value={result.content_md ?? ""}
                    rows={8}
                    className="max-h-[280px] min-h-[180px] rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] p-4 font-mono text-[14px] leading-7 shadow-none"
                  />
                </div>
              ) : null}

              {!hasContentField && !hasMetadataField ? (
                <p className="text-[15px] text-[var(--harbor-muted-fg)]">
                  {pt.aiResultEmpty}
                </p>
              ) : null}

              <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-end">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => void generate()}
                  disabled={loading}
                  className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none"
                >
                  {pt.aiRegenerate}
                </Button>
                <Button
                  type="button"
                  onClick={applyResult}
                  className="h-11 rounded-full bg-[var(--harbor-cta)] px-6 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
                >
                  {pt.aiApply}
                </Button>
              </div>
              <p className="text-right text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
                {pt.aiAppliedHint}
              </p>
            </div>
          ) : null}
        </div>

        <DialogFooter
          className={
            result
              ? "gap-3 pt-2 sm:justify-start"
              : "gap-3 pt-2 sm:justify-between"
          }
        >
          <Button
            type="button"
            variant="outline"
            onClick={loading ? cancelGeneration : () => onOpenChange(false)}
            className="h-12 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-6 text-[15px] shadow-none"
          >
            {loading ? <Square className="size-4" /> : null}
            {loading ? pt.aiStop : result ? pt.close : pt.aiCancel}
          </Button>
          {result || loading ? null : (
            <Button
              type="button"
              onClick={() => void generate()}
              className="h-12 rounded-full bg-[var(--harbor-cta)] px-7 text-[16px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              <Sparkles className="size-[18px]" />
              {pt.aiGenerate}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
