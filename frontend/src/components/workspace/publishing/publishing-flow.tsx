"use client";

import {
  BadgeCheck,
  Check,
  PenLine,
  Send,
  ShieldCheck,
  X,
} from "lucide-react";

import { useI18n } from "@/core/i18n/hooks";
import type {
  Publication,
  PublishingPreflight,
} from "@/core/publishing/types";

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
