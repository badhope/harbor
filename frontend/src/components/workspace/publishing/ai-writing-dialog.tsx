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
import {
  assistPublishingDraftStream,
  createPublishingAssistBatch,
  fetchLatestPublishingAssistBatch,
  fetchPublishingAssistBatch,
  fetchPublishingAssistUsage,
  fetchPublishingTopics,
} from "@/core/publishing/api";
import { formatTokenCount } from "@/core/publishing/format";
import type {
  PublishingAssistAction,
  PublishingAssistBatchStatus,
  PublishingAssistResult,
} from "@/core/publishing/types";

export interface PublishingAiApplyPatch {
  title?: string;
  summary?: string;
  content_md?: string;
  tags?: string[];
}

type DialogAction = PublishingAssistAction | "batch";

const ACTIONS: DialogAction[] = ["draft", "polish", "metadata", "batch"];

function parseBatchTopics(value: string): string[] {
  const result: string[] = [];
  const seen = new Set<string>();
  for (const raw of value.split(/\n/)) {
    const item = raw.replace(/\s+/g, " ").trim();
    if (!item) continue;
    const key = item.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(item);
  }
  return result;
}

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
  onOpenDraft,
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
  onOpenDraft?: (draftId: string) => void;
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
  const [action, setAction] = useState<DialogAction>("draft");
  const [instructions, setInstructions] = useState("");
  const [batchTopics, setBatchTopics] = useState("");
  const [batchId, setBatchId] = useState<string | null>(null);
  const [result, setResult] = useState<PublishingAssistResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [streamText, setStreamText] = useState("");
  const [attemptLabel, setAttemptLabel] = useState("");
  const [editingBrief, setEditingBrief] = useState(true);
  const topicsQuery = useQuery({
    queryKey: ["publishing", "topics"],
    queryFn: fetchPublishingTopics,
    enabled: open && (action === "draft" || action === "batch"),
    staleTime: 5 * 60_000,
  });
  const topicOptions = Object.entries(topicsQuery.data?.kinds ?? {}).flatMap(
    ([kind, items]) =>
      items.map((topic) => ({ ...topic, key: `${kind}:${topic.id}` })),
  );
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const handledBatchRef = useRef<string | null>(null);
  const latestBatchQuery = useQuery({
    queryKey: ["publishing", "assist-batch-latest"],
    queryFn: fetchLatestPublishingAssistBatch,
    enabled: open,
    staleTime: 0,
  });
  const batchQuery = useQuery({
    queryKey: ["publishing", "assist-batch", batchId],
    queryFn: () => fetchPublishingAssistBatch(batchId!),
    enabled: Boolean(batchId),
    refetchInterval: (query) =>
      query.state.data?.status === "running" ? 1500 : false,
  });
  const batch = batchQuery.data ?? null;

  useEffect(() => {
    if (!open || batchId) return;
    const latest = latestBatchQuery.data;
    if (latest?.status === "running") {
      setAction("batch");
      setBatchId(latest.id);
      setBatchTopics(latest.topics.join("\n"));
      setInstructions(latest.instructions);
      setEditingBrief(false);
      queryClient.setQueryData(["publishing", "assist-batch", latest.id], latest);
    }
  }, [open, batchId, latestBatchQuery.data, queryClient]);

  useEffect(() => {
    if (!batch || batch.status === "running") return;
    if (handledBatchRef.current === batch.id) return;
    handledBatchRef.current = batch.id;
    void queryClient.invalidateQueries({ queryKey: ["publishing", "drafts"] });
    void queryClient.invalidateQueries({ queryKey: ["publishing", "assist-usage"] });
  }, [batch, queryClient]);

  useEffect(() => {
    if (open) return;
    requestIdRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(false);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(true);
    if (!batchId) {
      setAction("draft");
      setInstructions("");
      setResult(null);
      setError(null);
    }
  }, [open, batchId]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const actionLabels: Record<DialogAction, string> = {
    draft: pt.aiActionDraft,
    polish: pt.aiActionPolish,
    metadata: pt.aiActionMetadata,
    batch: pt.aiActionBatch,
  };
  const actionHints: Record<DialogAction, string> = {
    draft: pt.aiActionDraftHint,
    polish: pt.aiActionPolishHint,
    metadata: pt.aiActionMetadataHint,
    batch: pt.aiActionBatchHint,
  };
  const instructionPlaceholders: Record<PublishingAssistAction, string> = {
    draft: pt.aiInstructionsPlaceholderDraft,
    polish: pt.aiInstructionsPlaceholderPolish,
    metadata: pt.aiInstructionsPlaceholderMetadata,
  };
  const parsedBatchTopics = parseBatchTopics(batchTopics);

  function changeAction(next: DialogAction) {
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
    if (action === "batch") return;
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

  async function startBatch() {
    const topics = parseBatchTopics(batchTopics);
    if (topics.length === 0) {
      setError(pt.aiBatchEmptyError);
      setEditingBrief(true);
      return;
    }
    if (topics.length > 4) {
      setError(pt.aiBatchLimitError);
      setEditingBrief(true);
      return;
    }
    const requestId = ++requestIdRef.current;
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(true);
    setError(null);
    setResult(null);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(false);
    try {
      const created = await createPublishingAssistBatch({
        platform,
        instructions: instructions.trim(),
        topics,
      });
      if (requestId !== requestIdRef.current) return;
      handledBatchRef.current = null;
      queryClient.setQueryData(["publishing", "assist-batch", created.id], created);
      setBatchId(created.id);
      setLoading(false);
    } catch (err) {
      if (requestId !== requestIdRef.current) return;
      setError(err instanceof Error && err.message ? err.message : pt.aiErrorFallback);
      setEditingBrief(true);
    } finally {
      if (requestId === requestIdRef.current) {
        setLoading(false);
      }
      void queryClient.invalidateQueries({ queryKey: ["publishing", "assist-batch-latest"] });
    }
  }

  function resetBatch() {
    setBatchId(null);
    setResult(null);
    setError(null);
    setStreamText("");
    setAttemptLabel("");
    setEditingBrief(true);
    handledBatchRef.current = null;
    setAction("batch");
  }

  function handleOpenDraft(draftId: string) {
    if (onOpenDraft) {
      onOpenDraft(draftId);
      onOpenChange(false);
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

  const batchStatusLabels: Record<PublishingAssistBatchStatus, string> = {
    running: pt.aiBatchStatusRunning,
    completed: pt.aiBatchStatusCompleted,
    partial: pt.aiBatchStatusPartial,
    failed: pt.aiBatchStatusFailed,
  };
  const batchDoneCount = batch
    ? batch.items.filter((item) => item.status === "completed" || item.status === "failed").length
    : 0;
  const batchTotal = batch?.items.length ?? 0;
  const batchProgress = batchTotal > 0 ? Math.round((batchDoneCount / batchTotal) * 100) : 0;
  const batchSummaryText =
    action === "batch"
      ? parsedBatchTopics.length > 0
        ? pt.aiBatchSummary(
            parsedBatchTopics.length,
            `${parsedBatchTopics.slice(0, 2).join("；")}${parsedBatchTopics.length > 2 ? "…" : ""}`,
          )
        : pt.aiActionBatchHint
      : instructions.trim() || actionHints[action];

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
          {batchId ? (
            batch ? (
              <div className="space-y-4 rounded-[22px] border border-[var(--harbor-accent)]/25 bg-[var(--harbor-accent-soft)]/45 p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="text-[18px] font-semibold text-[var(--harbor-ink)]">
                      {pt.aiBatchTitle} · {platformName}
                    </h3>
                    <p className="mt-1 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                      {pt.aiBatchProgress(batchDoneCount, batchTotal)}
                    </p>
                  </div>
                  <span
                    className={
                      batch.status === "completed"
                        ? "rounded-full border border-[var(--harbor-accent)]/30 bg-[var(--harbor-accent-soft)] px-3 py-1.5 text-[13px] font-medium text-[var(--harbor-accent-strong)]"
                        : batch.status === "failed"
                          ? "rounded-full border border-destructive/30 bg-destructive/10 px-3 py-1.5 text-[13px] font-medium text-destructive"
                          : "rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-3 py-1.5 text-[13px] font-medium text-[var(--harbor-text-soft)]"
                    }
                  >
                    {batchStatusLabels[batch.status]}
                  </span>
                </div>

                {batch.status === "running" ? (
                  <div className="h-2.5 overflow-hidden rounded-full bg-[var(--harbor-border)]">
                    <span
                      className="block h-full rounded-full bg-[var(--harbor-accent)] transition-all"
                      style={{ width: `${Math.max(4, batchProgress)}%` }}
                    />
                  </div>
                ) : null}

                {batch.error ? (
                  <p className="rounded-[14px] border border-[#c7a86a]/35 bg-[#c7a86a]/10 px-4 py-2.5 text-[14px] leading-6 text-[#765a24]">
                    {batch.error}
                  </p>
                ) : null}

                <div className="space-y-2.5">
                  {batch.items.map((item) => {
                    const statusText =
                      item.status === "completed"
                        ? pt.aiBatchItemCompleted
                        : item.status === "running"
                          ? pt.aiBatchItemRunning
                          : item.status === "failed"
                            ? pt.aiBatchItemFailed
                            : pt.aiBatchItemPending;
                    return (
                      <div
                        key={item.index}
                        className="flex flex-col gap-3 rounded-[16px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div className="min-w-0">
                          <p className="text-[15px] leading-6 font-medium text-[var(--harbor-ink)]">
                            {item.topic}
                          </p>
                          <p className="mt-1 text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
                            {item.status === "completed" && item.title
                              ? `${statusText} · ${item.title}`
                              : statusText}
                          </p>
                          {item.status === "failed" && item.error ? (
                            <p className="mt-1 text-[13px] leading-5 break-words text-destructive">
                              {item.error}
                            </p>
                          ) : null}
                        </div>
                        {item.status === "completed" && item.draft_id ? (
                          <Button
                            type="button"
                            variant="outline"
                            onClick={() => handleOpenDraft(item.draft_id!)}
                            disabled={!onOpenDraft}
                            className="h-10 shrink-0 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                          >
                            {pt.aiBatchOpenDraft}
                          </Button>
                        ) : (
                          <span className="inline-flex shrink-0 items-center gap-2 text-[13px] text-[var(--harbor-muted-fg)]">
                            {item.status === "running" ? (
                              <Loader2 className="size-4 animate-spin text-[var(--harbor-accent-strong)]" />
                            ) : null}
                            {statusText}
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>

                {batch.status === "running" ? (
                  <p className="text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
                    {pt.aiBatchBackgroundHint}
                  </p>
                ) : null}

                {batch.status !== "running" ? (
                  <div className="flex justify-end">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={resetBatch}
                      className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none"
                    >
                      {pt.aiBatchAgain}
                    </Button>
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="flex items-center gap-3 rounded-[22px] border border-[var(--harbor-accent)]/25 bg-[var(--harbor-accent-soft)]/45 p-5 text-[15px] text-[var(--harbor-accent-strong)]">
                <Loader2 className="size-[18px] animate-spin" />
                {pt.aiBatchCreating}
              </div>
            )
          ) : (
            <>
          {(loading || result) && !editingBrief ? (
            <div className="flex flex-col gap-3 rounded-[18px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                  {actionLabels[action]} · {platformName}
                </p>
                <p className="mt-1 line-clamp-2 text-[15px] leading-7 text-[var(--harbor-ink)]">
                  {batchSummaryText}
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

          {action === "batch" ? (
            <>
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label
                    htmlFor="publishing-ai-batch-topics"
                    className="block text-[16px] font-medium text-[var(--harbor-ink)]"
                  >
                    {pt.aiBatchTopicsLabel}
                  </label>
                  <span
                    className={
                      parsedBatchTopics.length > 4
                        ? "text-[13px] font-medium text-destructive"
                        : "text-[13px] text-[var(--harbor-muted-fg)]"
                    }
                  >
                    {pt.aiBatchTopicCount(parsedBatchTopics.length, 4)}
                  </span>
                </div>
                <Textarea
                  id="publishing-ai-batch-topics"
                  value={batchTopics}
                  onChange={(event) => setBatchTopics(event.target.value)}
                  placeholder={pt.aiBatchTopicsPlaceholder}
                  rows={5}
                  maxLength={1000}
                  disabled={loading}
                  className="min-h-[150px] rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 py-3 text-[16px] leading-8 shadow-none"
                />
                <select
                  aria-label={pt.aiTopicLibrary}
                  value=""
                  disabled={loading || topicOptions.length === 0}
                  onChange={(event) => {
                    const chosen = topicOptions.find((item) => item.key === event.target.value);
                    if (!chosen) return;
                    const existing = parseBatchTopics(batchTopics);
                    if (existing.includes(chosen.title_hint)) return;
                    if (existing.length >= 4) {
                      setError(pt.aiBatchLimitError);
                      return;
                    }
                    setError(null);
                    setBatchTopics([...existing, chosen.title_hint].join("\n"));
                  }}
                  className="h-11 w-full rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[15px] text-[var(--harbor-ink)] disabled:opacity-60"
                >
                  <option value="">{pt.aiTopicLibrary}</option>
                  {topicOptions.map((topic) => (
                    <option key={topic.key} value={topic.key}>
                      {topic.title_hint}
                    </option>
                  ))}
                </select>
                <p className="text-[13px] leading-6 text-[var(--harbor-muted-fg)]">
                  {pt.aiTopicLibraryHint}
                </p>
              </div>
              <div className="space-y-2.5">
                <label
                  htmlFor="publishing-ai-instructions"
                  className="block text-[16px] font-medium text-[var(--harbor-ink)]"
                >
                  {pt.aiBatchSharedLabel}
                </label>
                <Textarea
                  id="publishing-ai-instructions"
                  value={instructions}
                  onChange={(event) => setInstructions(event.target.value)}
                  placeholder={pt.aiBatchSharedPlaceholder}
                  rows={3}
                  maxLength={2000}
                  disabled={loading}
                  className="min-h-[110px] rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 py-3 text-[16px] leading-8 shadow-none"
                />
              </div>
            </>
          ) : (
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
              {action === "draft" ? (
                <>
                  <select
                    aria-label={pt.aiTopicLibrary}
                    value=""
                    disabled={loading || topicOptions.length === 0}
                    onChange={(event) => {
                      const chosen = topicOptions.find((item) => item.key === event.target.value);
                      if (!chosen) return;
                      setInstructions(`${chosen.title_hint}\n\n${chosen.brief}`);
                      setError(null);
                    }}
                    className="h-11 w-full rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[15px] text-[var(--harbor-ink)] disabled:opacity-60"
                  >
                    <option value="">{pt.aiTopicLibrary}</option>
                    {topicOptions.map((topic) => (
                      <option key={topic.key} value={topic.key}>
                        {topic.title_hint}
                      </option>
                    ))}
                  </select>
                  <p className="text-[13px] leading-6 text-[var(--harbor-muted-fg)]">
                    {pt.aiTopicLibraryHint}
                  </p>
                </>
              ) : null}
            </div>
          )}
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
                  {action === "batch"
                    ? pt.aiBatchCreating
                    : action === "metadata"
                      ? pt.aiStreamingMetadataHint
                      : pt.aiStreamingHint}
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
            </>
          )}
        </div>

        <DialogFooter
          className={
            result || batchId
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
            {loading ? pt.aiStop : result || batchId ? pt.close : pt.aiCancel}
          </Button>
          {result || loading || batchId ? null : (
            <Button
              type="button"
              onClick={() => void (action === "batch" ? startBatch() : generate())}
              className="h-12 rounded-full bg-[var(--harbor-cta)] px-7 text-[16px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              <Sparkles className="size-[18px]" />
              {action === "batch" ? pt.aiBatchStart : pt.aiGenerate}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
