"use client";

import { BookOpen, ExternalLink, Globe2, KeyRound, RefreshCw } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import {
  confirmPublishingAccountStructure,
  importPublishingSession,
} from "@/core/publishing/api";
import { formatShortDateTime } from "@/core/publishing/format";
import type {
  PublishingAccount,
  PublishingPlatform,
} from "@/core/publishing/types";

function PlatformIcon({ platformId }: { platformId: string }) {
  if (platformId === "metaweblog") {
    return <Globe2 className="size-5" />;
  }
  return <BookOpen className="size-5" />;
}

export function PublishingAccountCard({
  accounts,
  platforms,
  loading,
  refreshing,
  onRefresh,
  onConfigure,
  onRemoteDrafts,
}: {
  accounts: PublishingAccount[];
  platforms: PublishingPlatform[];
  loading: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  onConfigure?: (platform: PublishingPlatform) => void;
  onRemoteDrafts?: (platform: PublishingPlatform) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [confirming, setConfirming] = useState<string | null>(null);

  async function handleConfirmStructure(platformId: string) {
    setConfirming(platformId);
    try {
      await confirmPublishingAccountStructure(platformId);
      toast.success(pt.structureConfirmed);
      onRefresh();
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : pt.structureConfirmFailed,
      );
    } finally {
      setConfirming(null);
    }
  }

  async function handleImportSession(platformId: string, file: File) {
    try {
      const parsed = JSON.parse(await file.text()) as Record<string, unknown>;
      const result = await importPublishingSession(platformId, parsed);
      toast.success(pt.importSessionDone(result.cookies));
      onRefresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.importSessionFailed);
    }
  }

  return (
    <section className="rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-5 shadow-[0_24px_60px_-48px_var(--harbor-shadow)] md:p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-3xl">
          <h2 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
            {pt.accountSection}
          </h2>
          <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
            {pt.accountHint}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          onClick={onRefresh}
          disabled={refreshing}
          className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
        >
          <RefreshCw
            className={refreshing ? "size-4 animate-spin" : "size-4"}
          />
          {refreshing ? pt.checkingAccounts : pt.refreshAccounts}
        </Button>
      </div>

      <div className="mt-5 grid gap-4 xl:grid-cols-2">
        {platforms.map((platform) => {
          const account = accounts.find(
            (item) => item.platform === platform.id,
          );
          if (!account && loading) {
            return (
              <div
                key={platform.id}
                className="flex min-h-[172px] items-center justify-center rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-5 text-[14px] text-[var(--harbor-muted-fg)]"
              >
                {pt.checkingAccounts}
              </div>
            );
          }
          const ready = Boolean(account?.authenticated);
          const needsLogin = Boolean(account?.configured) && !ready;
          const structureChanged = Boolean(account?.structure_changed);
          const statusLabel = structureChanged
            ? pt.accountStructureChanged
            : ready
              ? pt.accountReady
              : needsLogin
                ? pt.accountNeedsLogin
                : pt.accountNotConfigured;
          const statusClass = structureChanged
            ? "bg-amber-500/15 text-amber-900"
            : ready
              ? "bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]"
              : needsLogin
                ? "bg-destructive/10 text-destructive"
                : "bg-[var(--harbor-muted)] text-[var(--harbor-muted-fg)]";

          return (
            <article
              key={platform.id}
              className="flex min-h-[172px] flex-col rounded-2xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-bg)] p-5"
            >
              <div className="flex items-start gap-4">
                <span className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
                  <PlatformIcon platformId={platform.id} />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <h3 className="text-[17px] font-semibold text-[var(--harbor-ink)]">
                      {platform.name}
                    </h3>
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-medium ${statusClass}`}
                    >
                      <span className="size-1.5 rounded-full bg-current" />
                      {statusLabel}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                    {platform.description}
                  </p>
                </div>
              </div>

              <div className="mt-4 flex flex-1 flex-wrap items-end justify-between gap-3 border-t border-[var(--harbor-border-soft)] pt-4">
                <div className="min-w-0 flex-1 text-[14px] leading-6 text-[var(--harbor-text-soft)]">
                  {ready ? (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      {account?.display_name ? (
                        <span className="font-medium">
                          {account.display_name}
                        </span>
                      ) : null}
                      {account?.username &&
                      account.username !== account.display_name ? (
                        <span className="font-mono text-[13px]">
                          {account.username}
                        </span>
                      ) : null}
                      {account?.alias ? (
                        <span className="font-mono text-[13px] text-[var(--harbor-muted-fg)]">
                          @{account.alias}
                        </span>
                      ) : null}
                      {account?.endpoint ? (
                        <span
                          className="w-full truncate font-mono text-[13px] text-[var(--harbor-muted-fg)]"
                          title={account.endpoint}
                        >
                          {account.endpoint}
                        </span>
                      ) : null}
                    </div>
                  ) : account?.error ? (
                    <p className="rounded-lg bg-destructive/5 px-3 py-2 text-[13px] leading-5 break-words text-destructive">
                      {account.error}
                    </p>
                  ) : (
                    <p className="text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
                      {platform.account_mode === "credentials"
                        ? pt.metaweblogAccountHint
                        : pt.accountHint}
                    </p>
                  )}
                  {account?.structure_changed ? (
                    <div className="mt-2 rounded-lg bg-amber-500/10 px-3 py-2 text-[13px] leading-5 text-amber-900">
                      <p>{account.structure_warning ?? pt.accountStructureWarning}</p>
                      <button
                        type="button"
                        disabled={confirming === platform.id}
                        onClick={() => void handleConfirmStructure(platform.id)}
                        className="mt-1.5 font-medium underline disabled:opacity-50"
                      >
                        {pt.confirmStructure}
                      </button>
                    </div>
                  ) : null}
                  {account?.paused ? (
                    <p className="mt-2 rounded-lg bg-amber-500/10 px-3 py-2 text-[13px] leading-5 text-amber-900">
                      {pt.accountRateLimited(account.paused_until ? formatShortDateTime(account.paused_until) : "")}
                      {account.pause_reason ? ` · ${account.pause_reason}` : ""}
                    </p>
                  ) : null}
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {account?.blog_url ? (
                    <a
                      href={account.blog_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex h-10 items-center gap-1.5 rounded-full px-3 text-[14px] text-[var(--harbor-accent-strong)] transition-colors hover:bg-[var(--harbor-accent-soft)]"
                    >
                      {pt.openBlog}
                      <ExternalLink className="size-4" />
                    </a>
                  ) : null}
                  {platform.account_mode !== "credentials" ? (
                    <label className="inline-flex h-10 cursor-pointer items-center rounded-full border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] text-[var(--harbor-ink)] transition-colors hover:bg-[var(--harbor-accent-soft)]">
                      {pt.importSession}
                      <input
                        type="file"
                        accept="application/json,.json"
                        className="hidden"
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          if (file) void handleImportSession(platform.id, file);
                          event.target.value = "";
                        }}
                      />
                    </label>
                  ) : null}
                  {platform.capability_map?.get_drafts && onRemoteDrafts ? (
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => onRemoteDrafts(platform)}
                      className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                    >
                      {pt.remoteDrafts}
                    </Button>
                  ) : null}
                  {platform.account_mode === "credentials" && onConfigure ? (
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => onConfigure(platform)}
                      className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                    >
                      <KeyRound className="size-4" />
                      {account?.configured
                        ? pt.updateCredentials
                        : pt.configureAccount}
                    </Button>
                  ) : null}
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
