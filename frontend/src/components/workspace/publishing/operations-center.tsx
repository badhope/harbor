"use client";

import {
  Activity,
  BarChart3,
  CalendarClock,
  CircleAlert,
  Download,
  ExternalLink,
  Loader2,
  MessageCircle,
  Package,
  Play,
  RefreshCw,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import { formatShortDateTime } from "@/core/publishing/format";
import type {
  PublishingAccount,
  PublishingOperations,
  PublishingOperationsAction,
  PublishingOperationsArticle,
  PublishingOperationsPlatform,
  PublishingOperationsRun,
  PublishingOperationsScheduledTask,
} from "@/core/publishing/types";

import { PublishingCalendarPanel } from "./calendar-panel";

type StatusKind =
  | "verified"
  | "published"
  | "unverified"
  | "failed"
  | "skipped"
  | "running"
  | "scheduled"
  | "done"
  | "partial"
  | "neutral";

function statusKind(status: string): StatusKind {
  const value = status.toLowerCase();
  if (value.includes("fail") || value.includes("error")) return "failed";
  if (value.includes("skipped") || value.includes("no_question") || value.includes("no_available")) {
    return "skipped";
  }
  if (value.includes("unverified")) return "unverified";
  if (value === "verified") return "verified";
  if (value === "published") return "published";
  if (value === "enabled") return "scheduled";
  if (value === "paused" || value === "disabled") return "skipped";
  if (value.includes("scheduled")) return "scheduled";
  if (value.includes("running")) return "running";
  if (value.includes("partial")) return "partial";
  if (["completed", "done", "read", "already_signed", "submitted", "packed", "already_replied", "idempotent"].includes(value)) {
    return "done";
  }
  return "neutral";
}

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat().format(Math.round(value));
}

function StatusPill({
  status,
  label,
}: {
  status: string;
  label: string;
}) {
  const kind = statusKind(status);
  const tone: Record<StatusKind, string> = {
    verified: "bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]",
    published: "bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]",
    done: "bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]",
    unverified: "bg-amber-500/12 text-amber-800",
    skipped: "bg-[var(--harbor-surface)] text-[var(--harbor-muted-fg)]",
    scheduled: "bg-amber-500/12 text-amber-800",
    partial: "bg-amber-500/12 text-amber-800",
    running: "bg-sky-500/12 text-sky-700",
    failed: "bg-destructive/10 text-destructive",
    neutral: "bg-[var(--harbor-surface)] text-[var(--harbor-text-soft)]",
  };
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-1 text-[12px] font-medium ${tone[kind]}`}
    >
      {label}
    </span>
  );
}

function actionLabel(action: PublishingOperationsAction, pt: ReturnType<typeof useI18n>["t"]["publishing"]): string {
  switch (action.name) {
    case "signin":
      return pt.operationsActionSignin;
    case "follow_back":
      return pt.operationsActionFollowBack;
    case "feed_likes":
      return pt.operationsActionFeedLikes;
    case "publish_pin":
      return pt.operationsActionPublishPin;
    case "notifications":
      return pt.operationsActionNotifications;
    case "dm_reply":
      return pt.operationsActionDmReply;
    case "comments":
      return pt.operationsActionComments;
    case "messages":
      return pt.operationsActionMessages;
    case "comment_reply":
      return pt.operationsActionCommentReply;
    case "traffic_coupon":
      return pt.operationsActionTrafficCoupon;
    case "comment_inbox":
      return pt.operationsActionCommentInbox;
    case "proactive_comment":
      return pt.operationsActionProactiveComment;
    default:
      return action.name || "action";
  }
}

function statusLabel(status: string, pt: ReturnType<typeof useI18n>["t"]["publishing"]): string {
  switch (statusKind(status)) {
    case "verified":
      return pt.operationsStatusVerified;
    case "published":
      return pt.operationsSystemPublished;
    case "unverified":
      return pt.operationsStatusUnverified;
    case "failed":
      return pt.operationsSystemFailed;
    case "skipped":
      return pt.operationsStatusSkipped;
    case "running":
      return pt.operationsStatusRunning;
    case "scheduled":
      return pt.operationsStatusScheduled;
    case "done":
      return pt.operationsStatusDone;
    case "partial":
      return pt.operationsStatusPartial;
    default:
      return pt.operationsStatusNeutral;
  }
}

function roleLabel(
  task: PublishingOperationsScheduledTask,
  pt: ReturnType<typeof useI18n>["t"]["publishing"],
): string {
  switch (task.role) {
    case "daily":
      return pt.operationsRoleDaily;
    case "engage":
      return pt.operationsRoleEngage;
    case "weekly":
      return pt.operationsRoleWeekly;
    case "resource":
      return pt.operationsRoleResource;
    default:
      return pt.operationsRoleOther;
  }
}

function ArticleLink({ article }: { article: PublishingOperationsArticle }) {
  if (!article.url) {
    return <span className="line-clamp-2 text-[14px] leading-6 text-[var(--harbor-ink)]">{article.title}</span>;
  }
  return (
    <a
      href={article.url}
      target="_blank"
      rel="noopener noreferrer"
      className="group flex min-w-0 items-start justify-between gap-2 text-[14px] leading-6 text-[var(--harbor-ink)] transition-colors hover:text-[var(--harbor-accent-strong)]"
    >
      <span className="line-clamp-2">{article.title}</span>
      <ExternalLink className="mt-1 size-3.5 shrink-0 opacity-50 group-hover:opacity-100" />
    </a>
  );
}

function TrafficCard({ platform }: { platform: PublishingOperationsPlatform }) {
  const { t } = useI18n();
  const pt = t.publishing;
  const views = platform.last_7d?.views ?? 0;
  const median = platform.last_7d?.mature_median_views ?? platform.last_7d?.median_views ?? platform.last_30d_mature_median;
  const pct = platform.recent_vs_baseline_pct;
  const positive = pct !== null && pct >= 0;
  return (
    <article className="flex h-full flex-col rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6 shadow-[0_22px_54px_-48px_var(--harbor-shadow)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">{platform.label}</h3>
          <p className="mt-1 text-[13px] text-[var(--harbor-muted-fg)]">
            {pt.operationsTrafficCount(platform.total_articles)}
          </p>
        </div>
        {platform.suggested_daily !== null ? (
          <span className="shrink-0 rounded-full bg-[var(--harbor-accent-soft)] px-3 py-1.5 text-[13px] font-medium text-[var(--harbor-accent-strong)]">
            {pt.operationsDailyPlan(platform.suggested_daily)}
          </span>
        ) : null}
      </div>

      {platform.error ? (
        <p className="mt-4 rounded-xl bg-destructive/5 px-3.5 py-3 text-[14px] leading-6 text-destructive">
          {platform.error}
        </p>
      ) : null}

      <div className="mt-5 flex items-end justify-between gap-3">
        <div>
          <p className="font-landing-serif text-[40px] leading-none font-medium text-[var(--harbor-ink)]">
            {formatNumber(views)}
          </p>
          <p className="mt-2 text-[14px] text-[var(--harbor-muted-fg)]">
            {pt.operationsLast7dViews(platform.last_7d?.count ?? 0)}
          </p>
        </div>
        {pct !== null ? (
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[13px] font-medium ${
              positive
                ? "bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]"
                : "bg-destructive/10 text-destructive"
            }`}
            title={pt.operationsVsBaselineTitle}
          >
            {positive ? <TrendingUp className="size-4" /> : <TrendingDown className="size-4" />}
            {pct >= 0 ? "+" : ""}
            {pct.toFixed(1)}%
          </span>
        ) : null}
      </div>

      <p className="mt-3 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
        {pt.operationsMedianViews(formatNumber(median))}
      </p>
      {platform.frequency_reason ? (
        <p className="mt-1.5 text-[13px] leading-6 text-[var(--harbor-text-soft)]">
          {platform.frequency_reason}
        </p>
      ) : null}

      <div className="mt-5 space-y-3 border-t border-[var(--harbor-border-soft)] pt-4">
        <div>
          <p className="text-[12px] font-semibold tracking-wide text-[var(--harbor-muted-fg)]">
            {pt.operationsTopConcepts}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {platform.top_concepts.length > 0 ? (
              platform.top_concepts.slice(0, 4).map((item) => (
                <span key={item.keyword} className="rounded-full bg-[var(--harbor-accent-soft)] px-3 py-1 text-[13px] text-[var(--harbor-accent-strong)]">
                  {item.keyword}
                </span>
              ))
            ) : (
              <span className="text-[13px] text-[var(--harbor-muted-fg)]">—</span>
            )}
          </div>
        </div>
        {platform.bottom_concepts.length > 0 ? (
          <div>
            <p className="text-[12px] font-semibold tracking-wide text-[var(--harbor-muted-fg)]">
              {pt.operationsLowConcepts}
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              {platform.bottom_concepts.slice(0, 3).map((item) => (
                <span key={item.keyword} className="rounded-full bg-[var(--harbor-surface)] px-3 py-1 text-[13px] text-[var(--harbor-text-soft)]">
                  {item.keyword}
                </span>
              ))}
            </div>
          </div>
        ) : null}
      </div>

      {platform.low_articles.length > 0 ? (
        <div className="mt-5 border-t border-[var(--harbor-border-soft)] pt-4">
          <p className="text-[12px] font-semibold tracking-wide text-[var(--harbor-muted-fg)]">
            {pt.operationsLowArticles}
          </p>
          <div className="mt-2 space-y-2">
            {platform.low_articles.slice(0, 2).map((article) => (
              <div key={article.id || article.title} className="rounded-xl bg-[var(--harbor-surface)]/70 px-3 py-2.5">
                <ArticleLink article={article} />
                <p className="mt-1 text-[12px] text-[var(--harbor-muted-fg)]">
                  {pt.operationsViewsUnit(article.views)}
                </p>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </article>
  );
}

function EngagementBlock({ operations }: { operations: PublishingOperations }) {
  const { t } = useI18n();
  const pt = t.publishing;
  const data = operations.engagement;
  return (
    <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6 shadow-[0_22px_54px_-48px_var(--harbor-shadow)]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
            <MessageCircle className="size-5" />
          </span>
          <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
            {pt.operationsEngagementTitle}
          </h2>
        </div>
        {data?.date ? (
          <span className="text-[13px] text-[var(--harbor-muted-fg)]">
            {pt.operationsEngagementDate(data.date)}
          </span>
        ) : null}
      </div>
      {!data || data.platforms.length === 0 ? (
        <p className="mt-5 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] px-4 py-6 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
          {pt.operationsEngagementEmpty}
        </p>
      ) : (
        <div className="mt-5 space-y-4">
          {data.platforms.map((platform) => (
            <div key={platform.platform} className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[16px] font-semibold text-[var(--harbor-ink)]">{platform.label}</h3>
                <StatusPill status={platform.status} label={statusLabel(platform.status, pt)} />
              </div>
              {platform.actions.length > 0 ? (
                <div className="mt-3 flex flex-wrap gap-2">
                  {platform.actions.map((action) => (
                    <span
                      key={action.name}
                      className="inline-flex items-center gap-2 rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-3 py-1.5 text-[13px] text-[var(--harbor-text-soft)]"
                    >
                      <span>{actionLabel(action, pt)}</span>
                      {action.count !== null ? (
                        <span className="font-medium text-[var(--harbor-ink)]">{action.count}</span>
                      ) : null}
                      <span
                        className={`size-1.5 rounded-full ${
                          statusKind(action.status) === "failed"
                            ? "bg-destructive"
                            : statusKind(action.status) === "skipped"
                              ? "bg-[var(--harbor-border-strong)]"
                              : "bg-[var(--harbor-accent)]"
                        }`}
                      />
                      <span className="text-[var(--harbor-muted-fg)]">{statusLabel(action.status, pt)}</span>
                    </span>
                  ))}
                </div>
              ) : null}
              {platform.errors.length > 0 ? (
                <p className="mt-3 text-[13px] leading-6 text-destructive">
                  {platform.errors.join(" · ")}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function AutomationBlock({ operations }: { operations: PublishingOperations }) {
  const { t } = useI18n();
  const pt = t.publishing;
  const runs = operations.automation.recent_runs;
  return (
    <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6 shadow-[0_22px_54px_-48px_var(--harbor-shadow)]">
      <div className="flex items-center gap-3">
        <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
          <Activity className="size-5" />
        </span>
        <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
          {pt.operationsAutomationTitle}
        </h2>
      </div>
      {runs.length === 0 ? (
        <p className="mt-5 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] px-4 py-6 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
          {pt.operationsAutomationEmpty}
        </p>
      ) : (
        <div className="mt-5 space-y-3">
          {runs.slice(0, 8).map((run: PublishingOperationsRun) => (
            <div key={`${run.date}-${run.platform}-${run.kind}`} className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-[13px] text-[var(--harbor-muted-fg)]">
                  <span className="font-semibold text-[var(--harbor-ink)]">{run.platform_label}</span>
                  <span>{run.kind_label}</span>
                  <span>{formatShortDateTime(run.updated_at ?? run.date)}</span>
                </div>
                <StatusPill status={run.status} label={statusLabel(run.status, pt)} />
              </div>
              <div className="mt-2">
                {run.url ? (
                  <a
                    href={run.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-start gap-1.5 text-[15px] leading-6 font-medium text-[var(--harbor-ink)] transition-colors hover:text-[var(--harbor-accent-strong)]"
                  >
                    <span className="line-clamp-2">{run.title || pt.untitled}</span>
                    <ExternalLink className="mt-1.5 size-3.5 shrink-0 opacity-50" />
                  </a>
                ) : (
                  <p className="text-[15px] leading-6 font-medium text-[var(--harbor-ink)]">
                    {run.title || pt.untitled}
                  </p>
                )}
              </div>
              {run.error ? (
                <p className="mt-2 text-[13px] leading-6 text-destructive">{run.error}</p>
              ) : null}
              {run.warnings.length > 0 ? (
                <p className="mt-1 text-[13px] leading-6 text-[var(--harbor-muted-fg)]">
                  {run.warnings.join(" · ")}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function PublishingOperationsCenter({
  operations,
  accounts,
  loading,
  refreshing,
  onRefresh,
  onTriggerTask,
  triggeringTaskId,
  onExportReport,
  exportingReport,
}: {
  operations: PublishingOperations | null;
  accounts: PublishingAccount[];
  loading: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  onTriggerTask: (taskId: string) => void;
  triggeringTaskId: string | null;
  onExportReport: () => void;
  exportingReport: boolean;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const analytics = operations?.analytics ?? null;
  const disconnectedAccounts = accounts.filter(
    (account) => !account.authenticated && account.configured,
  );
  const failedTasks = (operations?.scheduled_tasks ?? []).filter(
    (task) => Boolean(task.last_error),
  );
  const hasAny =
    Boolean(analytics?.platforms.length) ||
    Boolean(operations?.engagement?.platforms.length) ||
    Boolean(operations?.automation.recent_runs.length) ||
    Boolean(operations?.resources) ||
    Boolean(operations?.upcoming.length);

  return (
    <div className="space-y-5">
      <section className="flex flex-col gap-4 rounded-[26px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6 shadow-[0_22px_54px_-48px_var(--harbor-shadow)] sm:flex-row sm:items-end sm:justify-between md:p-7">
        <div className="min-w-0">
          <div className="flex items-center gap-3">
            <span className="flex size-12 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
              <BarChart3 className="size-5" />
            </span>
            <h2 className="font-landing-serif text-[26px] leading-tight font-medium text-[var(--harbor-ink)] md:text-[30px]">
              {pt.operationsTitle}
            </h2>
          </div>
          <p className="mt-3 max-w-2xl text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
            {pt.operationsDescription}
          </p>
          {operations?.generated_at ? (
            <p className="mt-2 text-[13px] text-[var(--harbor-muted-fg)]">
              {pt.operationsUpdatedAt(formatShortDateTime(operations.generated_at))}
            </p>
          ) : null}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={onExportReport}
            disabled={exportingReport}
            className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
          >
            {exportingReport ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}
            {exportingReport ? pt.operationsExporting : pt.operationsExport}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={onRefresh}
            disabled={refreshing}
            className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
          >
            <RefreshCw className={refreshing ? "size-4 animate-spin" : "size-4"} />
            {pt.operationsRefresh}
          </Button>
        </div>
      </section>

      {disconnectedAccounts.length > 0 || failedTasks.length > 0 ? (
        <section className="space-y-3">
          {disconnectedAccounts.length > 0 ? (
            <p className="flex items-start gap-2.5 rounded-2xl border border-destructive/20 bg-destructive/5 px-4 py-3.5 text-[14px] leading-6 text-destructive">
              <CircleAlert className="mt-0.5 size-4 shrink-0" />
              {pt.operationsAccountAlert(disconnectedAccounts.length)}
            </p>
          ) : null}
          {failedTasks.length > 0 ? (
            <p className="flex items-start gap-2.5 rounded-2xl border border-amber-500/25 bg-amber-500/8 px-4 py-3.5 text-[14px] leading-6 text-amber-900">
              <CircleAlert className="mt-0.5 size-4 shrink-0" />
              {pt.operationsTaskAlert(failedTasks.length)}
            </p>
          ) : null}
        </section>
      ) : null}

      <PublishingCalendarPanel />

      {operations?.system_status ? (
        <section className="rounded-[26px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-5 shadow-[0_22px_54px_-48px_var(--harbor-shadow)] md:p-6">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
              <Activity className="size-4" />
            </span>
            <h3 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
              {pt.operationsHealthTitle}
            </h3>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-2xl bg-[var(--harbor-bg-soft)]/55 px-4 py-3">
              <p className="text-[13px] text-[var(--harbor-muted-fg)]">{pt.operationsHealthPublished}</p>
              <p className="mt-1 text-[22px] font-medium text-[var(--harbor-ink)]">
                {formatNumber(operations.system_status.published_verified)}
              </p>
            </div>
            <div className="rounded-2xl bg-[var(--harbor-bg-soft)]/55 px-4 py-3">
              <p className="text-[13px] text-[var(--harbor-muted-fg)]">{pt.operationsHealthPendingReview}</p>
              <p className="mt-1 text-[22px] font-medium text-[var(--harbor-ink)]">
                {formatNumber(operations.system_status.pending_review)}
              </p>
            </div>
            <div className="rounded-2xl bg-[var(--harbor-bg-soft)]/55 px-4 py-3">
              <p className="text-[13px] text-[var(--harbor-muted-fg)]">{pt.operationsHealthFailed}</p>
              <p className="mt-1 text-[22px] font-medium text-[var(--harbor-ink)]">
                {formatNumber(operations.system_status.failed_publications)}
              </p>
            </div>
            <div className="rounded-2xl bg-[var(--harbor-bg-soft)]/55 px-4 py-3">
              <p className="text-[13px] text-[var(--harbor-muted-fg)]">{pt.operationsHealthFailedTasks}</p>
              <p className="mt-1 text-[22px] font-medium text-[var(--harbor-ink)]">
                {formatNumber(operations.system_status.failed_tasks)}
              </p>
            </div>
          </div>
          {operations.system_status.last_run_at ? (
            <p className="mt-3 text-[13px] text-[var(--harbor-muted-fg)]">
              {pt.operationsHealthLastRun}：{formatShortDateTime(operations.system_status.last_run_at)}
            </p>
          ) : null}
        </section>
      ) : null}

      {operations?.error_stats ? (
        <section className="rounded-[26px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-5 shadow-[0_22px_54px_-48px_var(--harbor-shadow)] md:p-6">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
              <CircleAlert className="size-4" />
            </span>
            <h3 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
              {pt.operationsErrorStatsTitle}
            </h3>
            <span className="text-[14px] text-[var(--harbor-muted-fg)]">{operations.error_stats.total}</span>
          </div>
          {operations.error_stats.by_kind.length === 0 ? (
            <p className="mt-3 text-[14px] text-[var(--harbor-muted-fg)]">{pt.operationsErrorStatsEmpty}</p>
          ) : (
            <div className="mt-4 flex flex-wrap gap-2">
              {operations.error_stats.by_kind.map((item) => (
                <span
                  key={item.code}
                  title={item.hint}
                  className="rounded-full border border-[var(--harbor-border)] bg-[var(--harbor-bg-soft)]/55 px-3 py-1.5 text-[13px] text-[var(--harbor-ink)]"
                >
                  {item.label} · {item.count}
                </span>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {loading && !operations ? (
        <p className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] px-6 py-12 text-center text-[15px] text-[var(--harbor-muted-fg)]">
          {pt.operationsLoading}
        </p>
      ) : !hasAny ? (
        <section className="flex flex-col items-center justify-center gap-3 rounded-[24px] border border-dashed border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-6 py-14 text-center">
          <span className="flex size-14 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
            <Sparkles className="size-6" />
          </span>
          <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">
            {pt.operationsEmptyTitle}
          </h3>
          <p className="max-w-lg text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
            {pt.operationsEmptyHint}
          </p>
        </section>
      ) : (
        <>
          {analytics?.guidance ? (
            <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-accent-soft)]/60 p-6">
              <div className="flex items-center gap-2.5 text-[var(--harbor-accent-strong)]">
                <Sparkles className="size-4" />
                <h3 className="text-[15px] font-semibold">{pt.operationsGuidanceTitle}</h3>
              </div>
              <p className="mt-3 text-[15px] leading-7 whitespace-pre-wrap text-[var(--harbor-ink)]">
                {analytics.guidance}
              </p>
            </section>
          ) : null}

          {analytics && analytics.platforms.length > 0 ? (
            <section>
              <div className="mb-4 flex items-center justify-between gap-3">
                <h2 className="font-landing-serif text-[24px] font-medium text-[var(--harbor-ink)]">
                  {pt.operationsTrafficTitle}
                </h2>
                {analytics.date ? (
                  <span className="text-[13px] text-[var(--harbor-muted-fg)]">{analytics.date}</span>
                ) : null}
              </div>
              <div className="grid gap-5 lg:grid-cols-3">
                {analytics.platforms.map((platform) => (
                  <TrafficCard key={platform.platform} platform={platform} />
                ))}
              </div>
            </section>
          ) : null}

          {analytics && analytics.rewrites.length > 0 ? (
            <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6">
              <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
                {pt.operationsRewritesTitle}
              </h2>
              <div className="mt-4 space-y-3">
                {analytics.rewrites.slice(0, 4).map((item) => (
                  <div key={`${item.platform}-${item.id}-${item.new_title}`} className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4">
                    <div className="flex flex-wrap items-center gap-2 text-[13px] text-[var(--harbor-muted-fg)]">
                      <span className="font-medium text-[var(--harbor-ink)]">{item.platform_label}</span>
                      <StatusPill
                        status={item.verified ? "verified" : "pending"}
                        label={item.verified ? pt.operationsRewriteVerified : pt.operationsRewritePending}
                      />
                    </div>
                    <p className="mt-2 text-[14px] leading-6 text-[var(--harbor-muted-fg)] line-through">
                      {item.old_title}
                    </p>
                    <p className="mt-1 text-[15px] leading-7 font-medium text-[var(--harbor-ink)]">
                      {item.new_title}
                    </p>
                  </div>
                ))}
              </div>
            </section>
          ) : null}

          <div className="grid gap-5 lg:grid-cols-2">
            <EngagementBlock operations={operations!} />
            <AutomationBlock operations={operations!} />
          </div>

          <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6">
            <div className="flex items-center gap-3">
              <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
                <CalendarClock className="size-5" />
              </span>
              <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
                {pt.operationsScheduleTitle}
              </h2>
            </div>
            {!operations?.scheduled_tasks?.length ? (
              <p className="mt-5 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] px-4 py-6 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                {pt.operationsScheduleEmpty}
              </p>
            ) : (
              <div className="mt-5 grid gap-3 md:grid-cols-2">
                {operations.scheduled_tasks.slice(0, 8).map((task) => (
                  <div key={task.id} className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-[15px] leading-6 font-semibold text-[var(--harbor-ink)]">
                          {task.title}
                        </p>
                        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-[var(--harbor-muted-fg)]">
                          <span>{roleLabel(task, pt)}</span>
                          {task.platform_label ? <span>{task.platform_label}</span> : null}
                          {task.cron ? <span className="font-mono text-[12px]">{task.cron}</span> : null}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
                        <StatusPill status={task.status} label={statusLabel(task.status, pt)} />
                        <Button
                          type="button"
                          variant="outline"
                          disabled={triggeringTaskId === task.id || task.status !== "enabled"}
                          onClick={() => onTriggerTask(task.id)}
                          className="h-8 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[13px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                        >
                          {triggeringTaskId === task.id ? (
                            <Loader2 className="size-3.5 animate-spin" />
                          ) : (
                            <Play className="size-3.5" />
                          )}
                          {pt.operationsRunNow}
                        </Button>
                      </div>
                    </div>
                    <p className="mt-2 text-[13px] leading-6 text-[var(--harbor-muted-fg)]">
                      {task.next_run_at
                        ? pt.operationsNextRun(formatShortDateTime(task.next_run_at))
                        : task.last_run_at
                          ? pt.operationsLastRun(formatShortDateTime(task.last_run_at))
                          : pt.operationsNoNextRun}
                    </p>
                    {task.last_error ? (
                      <p className="mt-1 text-[13px] leading-6 break-words text-destructive">
                        {pt.operationsLastError(task.last_error.slice(0, 160))}
                      </p>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </section>

          <div className="grid gap-5 lg:grid-cols-2">
            <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6">
              <div className="flex items-center gap-3">
                <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
                  <Package className="size-5" />
                </span>
                <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
                  {pt.operationsResourcesTitle}
                </h2>
              </div>
              {!operations?.resources ? (
                <p className="mt-5 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] px-4 py-6 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                  {pt.operationsResourcesEmpty}
                </p>
              ) : (
                <div className="mt-5 rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-[17px] leading-7 font-semibold text-[var(--harbor-ink)]">
                      {operations.resources.title || pt.untitled}
                    </p>
                    <StatusPill
                      status={operations.resources.status}
                      label={statusLabel(operations.resources.status, pt)}
                    />
                  </div>
                  {operations.resources.description ? (
                    <p className="mt-2 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                      {operations.resources.description}
                    </p>
                  ) : null}
                  <div className="mt-3 flex flex-wrap gap-2">
                    {operations.resources.tags.map((tag) => (
                      <span key={tag} className="rounded-full bg-[var(--harbor-accent-soft)] px-3 py-1 text-[13px] text-[var(--harbor-accent-strong)]">
                        {tag}
                      </span>
                    ))}
                  </div>
                  {operations.resources.verified ? (
                    <p className="mt-3 text-[13px] leading-6 text-[var(--harbor-muted-fg)]">
                      {operations.resources.verified}
                    </p>
                  ) : null}
                  {operations.resources.manage_url ? (
                    <a
                      href={operations.resources.manage_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-3 inline-flex items-center gap-1.5 text-[14px] font-medium text-[var(--harbor-accent-strong)]"
                    >
                      {pt.operationsOpenResource}
                      <ExternalLink className="size-3.5" />
                    </a>
                  ) : null}
                </div>
              )}
            </section>

            <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-6">
              <div className="flex items-center gap-3">
                <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
                  <CalendarClock className="size-5" />
                </span>
                <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
                  {pt.operationsUpcomingTitle}
                </h2>
              </div>
              {!operations?.upcoming.length ? (
                <p className="mt-5 rounded-2xl border border-dashed border-[var(--harbor-border-strong)] px-4 py-6 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                  {pt.operationsUpcomingEmpty}
                </p>
              ) : (
                <div className="mt-5 space-y-3">
                  {operations.upcoming.slice(0, 5).map((item) => (
                    <div key={`${item.kind}-${item.id}`} className="flex items-start justify-between gap-3 rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-4">
                      <div className="min-w-0">
                        <p className="text-[15px] leading-6 font-medium text-[var(--harbor-ink)]">
                          {item.title}
                        </p>
                        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-[var(--harbor-muted-fg)]">
                          <span>{item.platform_label}</span>
                          <span>{formatShortDateTime(item.publish_at)}</span>
                        </p>
                      </div>
                      <StatusPill status={item.status} label={statusLabel(item.status, pt)} />
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
      {operations?.automation.recent_runs.length === 0 && operations?.engagement?.platforms.length === 0 ? (
        <p className="flex items-center justify-center gap-2 text-[13px] text-[var(--harbor-muted-fg)]">
          <CircleAlert className="size-3.5" />
          {pt.operationsEmptyHint}
        </p>
      ) : null}
    </div>
  );
}
