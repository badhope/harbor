"use client";

import {
  BadgeCheck,
  Check,
  PenLine,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";

import { useI18n } from "@/core/i18n/hooks";
import { formatTokenCount } from "@/core/publishing/format";
import type {
  Publication,
  PublishingAssistUsage,
  PublishingAccount,
  PublishingDraftSummary,
  PublishingPlatform,
  PublishingPreflight,
} from "@/core/publishing/types";

function BotanicalBranch({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 360 260" fill="none" aria-hidden="true" className={className}>
      <path d="M332 252C292 214 252 166 214 108C188 68 166 34 142 8" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
      <path d="M280 208C302 194 326 180 348 172C334 196 310 212 280 208Z" fill="currentColor" opacity="0.72" />
      <path d="M252 168C230 170 208 162 190 144C214 138 240 146 252 168Z" fill="currentColor" opacity="0.55" />
      <path d="M226 130C246 110 272 96 296 90C288 114 262 134 226 130Z" fill="currentColor" opacity="0.68" />
      <path d="M202 92C180 92 160 80 146 60C168 56 192 68 202 92Z" fill="currentColor" opacity="0.5" />
      <path d="M182 64C198 44 220 30 242 24C236 48 214 66 182 64Z" fill="currentColor" opacity="0.62" />
      <path d="M164 36C146 32 132 20 124 4C142 4 160 14 164 36Z" fill="currentColor" opacity="0.45" />
      <path d="M292 220C312 228 330 242 342 258C320 254 302 240 292 220Z" fill="currentColor" opacity="0.4" />
    </svg>
  );
}

function WeeklyPaceChart({ values }: { values: number[] }) {
  const max = Math.max(1, ...values);
  const labels = ["一", "二", "三", "四", "五", "六", "日"];
  const today = new Date().getDay();
  const todayIndex = today === 0 ? 6 : today - 1;
  return (
    <div className="flex h-[132px] items-end gap-3" aria-hidden="true">
      {values.map((value, index) => (
        <div key={index} className="flex h-full flex-1 flex-col items-center justify-end gap-2">
          <span className="text-[13px] font-medium text-[var(--harbor-muted-fg)]">
            {value > 0 ? value : ""}
          </span>
          <span
            className={
              index === todayIndex
                ? "w-full rounded-t-[10px] bg-[var(--harbor-accent)]"
                : value > 0
                  ? "w-full rounded-t-[10px] bg-[var(--harbor-accent)]/45"
                  : "w-full rounded-t-[10px] bg-[var(--harbor-border)]"
            }
            style={{ height: value > 0 ? `${22 + (value / max) * 66}%` : "12%" }}
          />
          <span className="text-[12px] text-[var(--harbor-muted-fg)]">
            {labels[index]}
          </span>
        </div>
      ))}
    </div>
  );
}

function VerifiedRing({ rate }: { rate: number }) {
  const radius = 42;
  const circumference = 2 * Math.PI * radius;
  const dash = (Math.max(0, Math.min(100, rate)) / 100) * circumference;
  return (
    <div className="relative flex size-[118px] shrink-0 items-center justify-center">
      <svg viewBox="0 0 110 110" className="size-full -rotate-90">
        <circle cx="55" cy="55" r={radius} fill="none" stroke="var(--harbor-border)" strokeWidth="10" />
        <circle
          cx="55"
          cy="55"
          r={radius}
          fill="none"
          stroke="var(--harbor-accent)"
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={`${dash} ${circumference}`}
        />
      </svg>
      <span className="absolute font-landing-serif text-[28px] font-medium text-[var(--harbor-ink)]">
        {rate}%
      </span>
    </div>
  );
}

function AssistUsageCard({
  usage,
  loading,
}: {
  usage: PublishingAssistUsage | null;
  loading: boolean;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const todayRequests = usage?.today.requests ?? 0;
  const totalRequests = usage?.totals.requests ?? 0;
  const totalTokens = usage?.totals.total_tokens ?? 0;
  const successRate =
    usage && totalRequests > 0
      ? Math.round((usage.totals.succeeded / totalRequests) * 100)
      : 0;
  const daily = usage?.daily ?? [];
  const maxDaily = Math.max(1, ...daily.map((day) => day.requests));
  const models = (usage?.models ?? []).slice(0, 3);
  const maxModel = Math.max(1, ...models.map((item) => item.requests));

  return (
    <div className="rounded-[26px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)]/92 p-7 backdrop-blur lg:col-span-12">
      <div className="grid gap-7 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <div>
          <div className="flex items-center gap-3">
            <span className="flex size-12 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
              <Sparkles className="size-5" />
            </span>
            <p className="text-[16px] font-medium text-[var(--harbor-muted-fg)]">
              {pt.aiUsageTitle}
            </p>
          </div>
          <div className="mt-5 flex items-end gap-2.5">
            <span className="font-landing-serif text-[46px] leading-none font-medium text-[var(--harbor-ink)]">
              {todayRequests}
            </span>
            <span className="pb-1.5 text-[15px] text-[var(--harbor-muted-fg)]">
              {pt.aiUsageTodayUnit}
            </span>
          </div>
          <p className="mt-3 max-w-lg text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
            {pt.aiUsageDescription}
          </p>
          <div className="mt-4 flex flex-wrap gap-2.5 text-[14px] text-[var(--harbor-text-soft)]">
            <span className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-3.5 py-1.5">
              {pt.aiUsageTotal(totalRequests)}
            </span>
            <span className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-3.5 py-1.5">
              {pt.aiUsageTokens(formatTokenCount(totalTokens))}
            </span>
            <span className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-3.5 py-1.5">
              {pt.aiUsageSuccessRate(successRate)}
            </span>
          </div>
        </div>

        <div className="min-h-[150px]">
          {loading && !usage ? (
            <p className="flex h-full items-center text-[15px] text-[var(--harbor-muted-fg)]">
              {pt.aiUsageLoading}
            </p>
          ) : !usage || totalRequests === 0 ? (
            <div className="flex h-full flex-col justify-center rounded-[20px] border border-dashed border-[var(--harbor-border-strong)] bg-[var(--harbor-surface)]/50 px-6 py-7">
              <p className="text-[17px] font-medium text-[var(--harbor-ink)]">
                {pt.aiUsageEmptyTitle}
              </p>
              <p className="mt-2 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                {pt.aiUsageEmptyHint}
              </p>
            </div>
          ) : (
            <div className="grid gap-7 sm:grid-cols-2">
              <div>
                <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                  {pt.aiUsageWeekTitle}
                </p>
                <div className="mt-4 flex h-[112px] items-end gap-1.5 sm:gap-2.5">
                  {daily.map((day) => (
                    <div
                      key={day.date}
                      className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1.5"
                    >
                      <span className="text-[12px] font-medium text-[var(--harbor-muted-fg)]">
                        {day.requests > 0 ? day.requests : ""}
                      </span>
                      <span
                        className={
                          day.requests > 0
                            ? "w-full rounded-t-[8px] bg-[var(--harbor-accent)]/70"
                            : "w-full rounded-t-[8px] bg-[var(--harbor-border)]"
                        }
                        style={{
                          height:
                            day.requests > 0
                              ? `${20 + (day.requests / maxDaily) * 64}%`
                              : "10%",
                        }}
                      />
                      <span
                        className="text-[11px] text-[var(--harbor-muted-fg)] sm:text-[12px]"
                        title={day.date}
                      >
                        {day.date.slice(8)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
                  {pt.aiUsageModelsTitle}
                </p>
                <div className="mt-4 space-y-4">
                  {models.map((item) => (
                    <div key={item.model}>
                      <p className="text-[14px] leading-6 font-medium text-[var(--harbor-ink)]">
                        {item.model_label}
                      </p>
                      <div className="mt-1 flex items-center justify-between gap-3 text-[13px] text-[var(--harbor-muted-fg)]">
                        <span>{pt.aiUsageCount(item.requests)}</span>
                        <span>{formatTokenCount(item.total_tokens)} tokens</span>
                      </div>
                      <div className="mt-2 h-2 overflow-hidden rounded-full bg-[var(--harbor-border)]">
                        <span
                          className="block h-full rounded-full bg-[var(--harbor-accent)]/65"
                          style={{ width: `${Math.max(4, (item.requests / maxModel) * 100)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function PublishingOverview({
  drafts,
  publications,
  accounts,
  platforms,
  assistUsage,
  assistUsageLoading = false,
}: {
  drafts: PublishingDraftSummary[];
  publications: Publication[];
  accounts: PublishingAccount[];
  platforms: PublishingPlatform[];
  assistUsage?: PublishingAssistUsage | null;
  assistUsageLoading?: boolean;
}) {
  const { t } = useI18n();
  const pt = t.publishing;

  const publishedCount = publications.length;
  const verifiedCount = publications.filter((item) => item.status === "verified").length;
  const verifiedRate = publishedCount > 0 ? Math.round((verifiedCount / publishedCount) * 100) : 0;
  const articleCount = drafts.filter((item) => item.type !== "post").length;
  const postCount = drafts.length - articleCount;
  const readyPlatforms = accounts.filter((item) => item.authenticated).length;
  const platformTotal = platforms.length || accounts.length;
  const platformStatus = platforms.map((platform) => ({
    platform,
    ready: Boolean(accounts.find((item) => item.platform === platform.id)?.authenticated),
  }));

  const dayBins = Array.from({ length: 7 }, (_, index) => {
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    start.setDate(start.getDate() - (6 - index));
    const end = new Date(start);
    end.setDate(start.getDate() + 1);
    return publications.filter((item) => {
      const created = new Date(item.created_at);
      return created >= start && created < end;
    }).length;
  });

  return (
    <section
      className="relative overflow-hidden rounded-[32px] border border-[var(--harbor-border)] p-6 shadow-[0_28px_70px_-48px_var(--harbor-shadow)] md:p-10"
      style={{
        background:
          "linear-gradient(135deg, var(--harbor-accent-soft) 0%, var(--harbor-panel) 46%, var(--harbor-surface) 100%)",
      }}
    >
      <div className="landing-dot-bg pointer-events-none absolute inset-0 opacity-40" />
      <BotanicalBranch className="pointer-events-none absolute -top-4 right-0 hidden h-[320px] w-[420px] text-[var(--harbor-accent)] opacity-[0.16] md:block" />

      <div className="relative z-10">
        <div className="max-w-2xl">
          <h2 className="font-landing-serif text-[30px] leading-[1.15] font-medium text-[var(--harbor-ink)] md:text-[36px]">
            {pt.overviewTitle}
          </h2>
          <p className="mt-2 text-[16px] leading-7 text-[var(--harbor-text-soft)]">
            {pt.overviewDescription}
          </p>
        </div>

        <div className="mt-10 grid gap-6 lg:grid-cols-12">
          <div className="rounded-[26px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)]/92 p-7 backdrop-blur lg:col-span-4">
            <div className="flex items-end justify-between gap-4">
              <div>
                <p className="text-[16px] font-medium text-[var(--harbor-muted-fg)]">{pt.weeklyPace}</p>
                <p className="mt-2 font-landing-serif text-[46px] leading-none font-medium text-[var(--harbor-ink)]">
                  {publishedCount}
                </p>
                <p className="mt-2 text-[15px] text-[var(--harbor-muted-fg)]">{pt.overviewPublishedHint}</p>
              </div>
              <span className="flex size-12 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
                <Send className="size-5" />
              </span>
            </div>
            <div className="mt-6">
              <WeeklyPaceChart values={dayBins} />
            </div>
          </div>

          <div className="rounded-[26px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)]/92 p-7 backdrop-blur lg:col-span-4">
            <div className="flex items-center justify-between gap-3">
              <p className="text-[16px] font-medium text-[var(--harbor-muted-fg)]">{pt.overviewVerified}</p>
              <span className="flex size-12 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
                <BadgeCheck className="size-5" />
              </span>
            </div>
            <div className="mt-7 flex items-center gap-5">
              <VerifiedRing rate={verifiedRate} />
              <div className="min-w-0">
                <p className="font-landing-serif text-[32px] leading-none font-medium text-[var(--harbor-ink)]">
                  {verifiedCount} / {publishedCount}
                </p>
                <p className="mt-2 text-[15px] leading-6 text-[var(--harbor-muted-fg)]">{pt.overviewVerifiedHint}</p>
              </div>
            </div>
          </div>

          <div className="rounded-[26px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)]/92 p-7 backdrop-blur lg:col-span-4">
            <div className="flex items-center justify-between gap-3">
              <p className="text-[16px] font-medium text-[var(--harbor-muted-fg)]">{pt.platformReadiness}</p>
              <span className="font-landing-serif text-[30px] leading-none font-medium text-[var(--harbor-ink)]">
                {readyPlatforms} / {platformTotal}
              </span>
            </div>
            <div className="mt-5 space-y-3">
              {platformStatus.map(({ platform, ready }) => (
                <div key={platform.id} className="flex items-center justify-between gap-3 text-[16px] text-[var(--harbor-text-soft)]">
                  <span className="flex items-center gap-2.5">
                    <span className={ready ? "size-2.5 rounded-full bg-[var(--harbor-accent)]" : "size-2.5 rounded-full bg-destructive/70"} />
                    {platform.name}
                  </span>
                  <span className="text-[14px] text-[var(--harbor-muted-fg)]">
                    {ready ? pt.accountReady : pt.accountNeedsLogin}
                  </span>
                </div>
              ))}
            </div>
            <div className="mt-6 border-t border-[var(--harbor-border-soft)] pt-5">
              <div className="flex items-center justify-between text-[15px] text-[var(--harbor-muted-fg)]">
                <span>{pt.overviewDrafts}</span>
                <span className="font-medium text-[var(--harbor-ink)]">{drafts.length}</span>
              </div>
              <div className="mt-2.5 flex h-2.5 overflow-hidden rounded-full bg-[var(--harbor-border)]">
                {drafts.length > 0 ? (
                  <>
                    <span className="bg-[var(--harbor-accent)]" style={{ width: `${(articleCount / drafts.length) * 100}%` }} />
                    <span className="bg-[#c7a86a]" style={{ width: `${(postCount / drafts.length) * 100}%` }} />
                  </>
                ) : null}
              </div>
              <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-[14px] text-[var(--harbor-muted-fg)]">
                <span className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full bg-[var(--harbor-accent)]" />{pt.overviewArticles} {articleCount}</span>
                <span className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full bg-[#c7a86a]" />{pt.overviewPosts} {postCount}</span>
              </div>
            </div>
          </div>

          <AssistUsageCard usage={assistUsage ?? null} loading={assistUsageLoading} />
        </div>
      </div>
    </section>
  );
}

type FlowState = "done" | "active" | "failed" | "pending";

function flowCircleClass(state: FlowState): string {
  if (state === "done") return "border-[var(--harbor-accent)] bg-[var(--harbor-accent)] text-white";
  if (state === "active") return "border-[var(--harbor-accent)] bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)] ring-4 ring-[var(--harbor-accent-soft)]";
  if (state === "failed") return "border-destructive/60 bg-destructive/10 text-destructive";
  return "border-[var(--harbor-border)] bg-[var(--harbor-panel)] text-[var(--harbor-muted-fg)]";
}

function flowLineClass(state: FlowState): string {
  return state === "done" || state === "active" ? "bg-[var(--harbor-accent)]/55" : "bg-[var(--harbor-border)]";
}

export function PublishingFlow({
  hasDraft,
  preflight,
  latestPublication,
}: {
  hasDraft: boolean;
  preflight: PublishingPreflight | null;
  latestPublication: Publication | null;
}) {
  const { t } = useI18n();
  const pt = t.publishing;

  const preflightState: FlowState = preflight
    ? preflight.ok
      ? "done"
      : "failed"
    : hasDraft && !latestPublication
      ? "active"
      : "pending";
  const publishState: FlowState = latestPublication
    ? latestPublication.status === "failed"
      ? "failed"
      : "done"
    : hasDraft && preflight?.ok
      ? "active"
      : "pending";
  const verifyState: FlowState =
    latestPublication?.status === "verified"
      ? "done"
      : latestPublication?.status === "verification_failed"
        ? "failed"
        : latestPublication?.status === "published"
          ? "active"
          : "pending";

  const steps: Array<{ key: string; label: string; state: FlowState; icon: React.ReactNode }> = [
    { key: "draft", label: pt.workflowDraft, state: hasDraft ? "done" : "active", icon: <PenLine className="size-5" /> },
    { key: "preflight", label: pt.workflowPreflight, state: preflightState, icon: <ShieldCheck className="size-5" /> },
    { key: "publish", label: pt.workflowPublish, state: publishState, icon: <Send className="size-5" /> },
    { key: "verify", label: pt.workflowVerify, state: verifyState, icon: <BadgeCheck className="size-5" /> },
  ];

  return (
    <div className="rounded-[24px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-6 py-6">
      <h3 className="text-[20px] font-semibold text-[var(--harbor-ink)]">{pt.workflowTitle}</h3>
      <p className="mt-1.5 text-[15px] text-[var(--harbor-muted-fg)]">{pt.workflowHint}</p>
      <div className="mt-6 grid grid-cols-4 gap-2">
        {steps.map((step, index) => (
          <div key={step.key} className="relative flex flex-col items-center gap-3">
            {index > 0 ? (
              <span aria-hidden="true" className={`absolute top-[25px] right-[calc(50%+34px)] h-0.5 w-[calc(100%-68px)] rounded-full ${flowLineClass(steps[index - 1]!.state)}`} />
            ) : null}
            <span className={`relative z-10 flex size-[52px] items-center justify-center rounded-full border-2 ${flowCircleClass(step.state)}`}>
              {step.state === "done" ? <Check className="size-5" /> : step.state === "failed" ? <X className="size-5" /> : step.icon}
            </span>
            <span className={step.state === "pending" ? "text-[15px] text-[var(--harbor-muted-fg)]" : "text-[15px] font-medium text-[var(--harbor-ink)]"}>
              {step.label}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
