"use client";

import {
  BadgeCheck,
  Check,
  FileText,
  Leaf,
  PenLine,
  Plus,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Sprout,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import type {
  Publication,
  PublishingAccount,
  PublishingDraftSummary,
  PublishingPlatform,
  PublishingPreflight,
} from "@/core/publishing/types";

function BotanicalBranch({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 360 260"
      fill="none"
      aria-hidden="true"
      className={className}
    >
      <path
        d="M332 252C292 214 252 166 214 108C188 68 166 34 142 8"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <path
        d="M280 208C302 194 326 180 348 172C334 196 310 212 280 208Z"
        fill="currentColor"
        opacity="0.72"
      />
      <path
        d="M252 168C230 170 208 162 190 144C214 138 240 146 252 168Z"
        fill="currentColor"
        opacity="0.55"
      />
      <path
        d="M226 130C246 110 272 96 296 90C288 114 262 134 226 130Z"
        fill="currentColor"
        opacity="0.68"
      />
      <path
        d="M202 92C180 92 160 80 146 60C168 56 192 68 202 92Z"
        fill="currentColor"
        opacity="0.5"
      />
      <path
        d="M182 64C198 44 220 30 242 24C236 48 214 66 182 64Z"
        fill="currentColor"
        opacity="0.62"
      />
      <path
        d="M164 36C146 32 132 20 124 4C142 4 160 14 164 36Z"
        fill="currentColor"
        opacity="0.45"
      />
      <path
        d="M292 220C312 228 330 242 342 258C320 254 302 240 292 220Z"
        fill="currentColor"
        opacity="0.4"
      />
    </svg>
  );
}

function MiniBars({ values }: { values: number[] }) {
  const max = Math.max(1, ...values);
  return (
    <div className="flex h-11 items-end gap-1.5" aria-hidden="true">
      {values.map((value, index) => (
        <span
          key={index}
          className={
            value > 0
              ? "bg-[var(--harbor-accent)] w-full rounded-full"
              : "bg-[var(--harbor-border)] w-full rounded-full"
          }
          style={{ height: value > 0 ? `${18 + (value / max) * 82}%` : "16%" }}
        />
      ))}
    </div>
  );
}

function VerifiedRing({ rate }: { rate: number }) {
  const radius = 24;
  const circumference = 2 * Math.PI * radius;
  const dash = (Math.max(0, Math.min(100, rate)) / 100) * circumference;
  return (
    <div className="relative flex size-[68px] items-center justify-center">
      <svg viewBox="0 0 60 60" className="size-full -rotate-90">
        <circle
          cx="30"
          cy="30"
          r={radius}
          fill="none"
          stroke="var(--harbor-border)"
          strokeWidth="6"
        />
        <circle
          cx="30"
          cy="30"
          r={radius}
          fill="none"
          stroke="var(--harbor-accent)"
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={`${dash} ${circumference}`}
        />
      </svg>
      <span className="text-[15px] font-semibold text-[var(--harbor-ink)]">
        {rate}%
      </span>
    </div>
  );
}

function KpiCard({
  label,
  value,
  hint,
  icon,
  children,
}: {
  label: string;
  value: string;
  hint: string;
  icon: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex min-h-[178px] flex-col rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] p-5">
      <div className="flex items-center justify-between gap-3">
        <span className="text-[14px] font-medium text-[var(--harbor-muted-fg)]">
          {label}
        </span>
        <span className="flex size-10 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
          {icon}
        </span>
      </div>
      <div className="mt-3 font-landing-serif text-[36px] leading-none font-medium text-[var(--harbor-ink)]">
        {value}
      </div>
      <p className="mt-2 text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
        {hint}
      </p>
      {children ? <div className="mt-auto pt-4">{children}</div> : null}
    </div>
  );
}

export function PublishingOverview({
  drafts,
  publications,
  accounts,
  platforms,
  creating,
  onNewDraft,
  onOpenProfile,
}: {
  drafts: PublishingDraftSummary[];
  publications: Publication[];
  accounts: PublishingAccount[];
  platforms: PublishingPlatform[];
  creating: boolean;
  onNewDraft: () => void;
  onOpenProfile: () => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;

  const publishedCount = publications.length;
  const verifiedCount = publications.filter(
    (item) => item.status === "verified",
  ).length;
  const verifiedRate =
    publishedCount > 0
      ? Math.round((verifiedCount / publishedCount) * 100)
      : 0;
  const articleCount = drafts.filter((item) => item.type !== "post").length;
  const postCount = drafts.length - articleCount;
  const readyPlatforms = accounts.filter((item) => item.authenticated).length;
  const platformTotal = platforms.length || accounts.length;
  const platformStatus = (platforms.length > 0 ? platforms : []).map(
    (platform) => ({
      platform,
      ready: Boolean(
        accounts.find((item) => item.platform === platform.id)?.authenticated,
      ),
    }),
  );

  const dayBins = Array.from({ length: 7 }, (_, index) => {
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    start.setDate(start.getDate() - (6 - index));
    const end = new Date(start);
    end.setDate(start.getDate() + 1);
    const count = publications.filter((item) => {
      const created = new Date(item.created_at);
      return created >= start && created < end;
    }).length;
    return count;
  });

  return (
    <section
      className="relative overflow-hidden rounded-[28px] border border-[var(--harbor-border)] p-6 shadow-[0_28px_70px_-48px_var(--harbor-shadow)] md:p-8"
      style={{
        background:
          "linear-gradient(135deg, var(--harbor-accent-soft) 0%, var(--harbor-panel) 48%, var(--harbor-surface) 100%)",
      }}
    >
      <div className="landing-dot-bg pointer-events-none absolute inset-0 opacity-40" />
      <BotanicalBranch className="pointer-events-none absolute -top-3 right-0 hidden h-[280px] w-[360px] text-[var(--harbor-accent)] opacity-[0.18] md:block" />

      <div className="relative z-10">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="max-w-2xl">
            <p className="inline-flex items-center gap-2 text-[12px] font-semibold tracking-[0.18em] text-[var(--harbor-accent-strong)] uppercase">
              <Leaf className="size-4" />
              {pt.studioEyebrow}
            </p>
            <h1 className="mt-4 font-landing-serif text-[34px] leading-[1.12] font-medium tracking-[-0.01em] text-[var(--harbor-ink)] md:text-[42px]">
              {pt.title}
            </h1>
            <p className="mt-3 text-[15px] leading-7 text-[var(--harbor-text-soft)] md:text-[16px]">
              {pt.description}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              onClick={onNewDraft}
              disabled={creating}
              className="h-11 rounded-full bg-[var(--harbor-cta)] px-6 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              <Plus className="size-4" />
              {pt.newDraft}
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={onOpenProfile}
              className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
            >
              <SlidersHorizontal className="size-4" />
              {pt.contentProfile}
            </Button>
          </div>
        </div>

        <div className="mt-7 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <KpiCard
            label={pt.overviewDrafts}
            value={String(drafts.length)}
            hint={pt.overviewDraftsHint}
            icon={<FileText className="size-[18px]" />}
          >
            <div className="space-y-2">
              <div className="flex h-2.5 overflow-hidden rounded-full bg-[var(--harbor-muted)]">
                {drafts.length > 0 ? (
                  <>
                    <span
                      className="bg-[var(--harbor-accent)]"
                      style={{
                        width: `${(articleCount / drafts.length) * 100}%`,
                      }}
                    />
                    <span
                      className="bg-[#c7a86a]"
                      style={{ width: `${(postCount / drafts.length) * 100}%` }}
                    />
                  </>
                ) : null}
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-[var(--harbor-muted-fg)]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="size-2 rounded-full bg-[var(--harbor-accent)]" />
                  {pt.overviewArticles} {articleCount}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="size-2 rounded-full bg-[#c7a86a]" />
                  {pt.overviewPosts} {postCount}
                </span>
              </div>
            </div>
          </KpiCard>

          <KpiCard
            label={pt.overviewPublished}
            value={String(publishedCount)}
            hint={pt.overviewPublishedHint}
            icon={<Send className="size-[18px]" />}
          >
            <MiniBars values={dayBins} />
          </KpiCard>

          <KpiCard
            label={pt.overviewVerified}
            value={`${verifiedRate}%`}
            hint={pt.overviewVerifiedHint}
            icon={<BadgeCheck className="size-[18px]" />}
          >
            <div className="flex items-center gap-4">
              <VerifiedRing rate={verifiedRate} />
              <div className="text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
                <p className="font-medium text-[var(--harbor-ink)]">
                  {verifiedCount} / {publishedCount}
                </p>
                <p>{pt.statusVerified}</p>
              </div>
            </div>
          </KpiCard>

          <KpiCard
            label={pt.overviewPlatforms}
            value={`${readyPlatforms} / ${platformTotal}`}
            hint={pt.overviewPlatformsHint}
            icon={<Sprout className="size-[18px]" />}
          >
            <div className="flex flex-wrap gap-2">
              {platformStatus.map(({ platform, ready }) => (
                <span
                  key={platform.id}
                  className="inline-flex items-center gap-2 rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] px-3 py-1.5 text-[13px] text-[var(--harbor-text-soft)]"
                >
                  <span
                    className={
                      ready
                        ? "size-2 rounded-full bg-[var(--harbor-accent)]"
                        : "size-2 rounded-full bg-[var(--harbor-border-strong)]"
                    }
                  />
                  {platform.name}
                </span>
              ))}
            </div>
          </KpiCard>
        </div>
      </div>
    </section>
  );
}

type FlowState = "done" | "active" | "failed" | "pending";

function flowCircleClass(state: FlowState): string {
  if (state === "done") {
    return "border-[var(--harbor-accent)] bg-[var(--harbor-accent)] text-white";
  }
  if (state === "active") {
    return "border-[var(--harbor-accent)] bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)] ring-4 ring-[var(--harbor-accent-soft)]";
  }
  if (state === "failed") {
    return "border-destructive/60 bg-destructive/10 text-destructive";
  }
  return "border-[var(--harbor-border)] bg-[var(--harbor-panel)] text-[var(--harbor-muted-fg)]";
}

function flowLineClass(state: FlowState): string {
  return state === "done" || state === "active"
    ? "bg-[var(--harbor-accent)]/55"
    : "bg-[var(--harbor-border)]";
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

  const steps: Array<{
    key: string;
    label: string;
    state: FlowState;
    icon: React.ReactNode;
  }> = [
    {
      key: "draft",
      label: pt.workflowDraft,
      state: hasDraft ? "done" : "active",
      icon: <PenLine className="size-[18px]" />,
    },
    {
      key: "preflight",
      label: pt.workflowPreflight,
      state: preflightState,
      icon: <ShieldCheck className="size-[18px]" />,
    },
    {
      key: "publish",
      label: pt.workflowPublish,
      state: publishState,
      icon: <Send className="size-[18px]" />,
    },
    {
      key: "verify",
      label: pt.workflowVerify,
      state: verifyState,
      icon: <BadgeCheck className="size-[18px]" />,
    },
  ];

  return (
    <div className="rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 px-5 py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[15px] font-semibold text-[var(--harbor-ink)]">
          {pt.workflowTitle}
        </h3>
        <p className="text-[13px] text-[var(--harbor-muted-fg)]">
          {pt.workflowHint}
        </p>
      </div>
      <div className="mt-4 grid grid-cols-4 gap-2">
        {steps.map((step, index) => (
          <div key={step.key} className="relative flex flex-col items-center gap-2">
            {index > 0 ? (
              <span
                aria-hidden="true"
                className={`absolute top-[21px] right-[calc(50%+28px)] h-0.5 w-[calc(100%-56px)] rounded-full ${flowLineClass(steps[index - 1]!.state)}`}
              />
            ) : null}
            <span
              className={`relative z-10 flex size-11 items-center justify-center rounded-full border-2 ${flowCircleClass(step.state)}`}
            >
              {step.state === "done" ? (
                <Check className="size-[18px]" />
              ) : step.state === "failed" ? (
                <X className="size-[18px]" />
              ) : (
                step.icon
              )}
            </span>
            <span
              className={
                step.state === "pending"
                  ? "text-[13px] text-[var(--harbor-muted-fg)]"
                  : "text-[13px] font-medium text-[var(--harbor-ink)]"
              }
            >
              {step.label}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
