"use client";

import { ExternalLink, KeyRound, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import type {
  PublishingAccount,
  PublishingPlatform,
} from "@/core/publishing/types";

export function PublishingAccountCard({
  accounts,
  platforms,
  loading,
  refreshing,
  onRefresh,
  onConfigure,
}: {
  accounts: PublishingAccount[];
  platforms: PublishingPlatform[];
  loading: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  onConfigure?: (platform: PublishingPlatform) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;

  return (
    <section className="bg-card rounded-lg border p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-medium">{pt.accountSection}</h2>
          <p className="text-muted-foreground mt-1 text-sm">{pt.accountHint}</p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onRefresh}
          disabled={refreshing}
        >
          <RefreshCw
            className={refreshing ? "size-4 animate-spin" : "size-4"}
          />
          {refreshing ? pt.checkingAccounts : pt.refreshAccounts}
        </Button>
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        {(platforms.length > 0 ? platforms : []).map((platform) => {
          const account = accounts.find(
            (item) => item.platform === platform.id,
          );
          if (!account && loading) {
            return (
              <div
                key={platform.id}
                className="text-muted-foreground rounded-md border p-3 text-sm"
              >
                {pt.checkingAccounts}
              </div>
            );
          }
          const ready = Boolean(account?.authenticated);
          return (
            <div key={platform.id} className="rounded-md border p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{platform.name}</span>
                    <Badge variant={ready ? "secondary" : "destructive"}>
                      {ready
                        ? pt.accountReady
                        : account?.configured
                          ? pt.accountNeedsLogin
                          : pt.accountNotConfigured}
                    </Badge>
                  </div>
                  <p className="text-muted-foreground mt-1 line-clamp-2 text-sm">
                    {platform.description}
                  </p>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {account?.blog_url ? (
                    <a
                      href={account.blog_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-primary inline-flex items-center gap-1 text-sm hover:underline"
                    >
                      {pt.openBlog}
                      <ExternalLink className="size-3.5" />
                    </a>
                  ) : null}
                  {platform.account_mode === "credentials" && onConfigure ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => onConfigure(platform)}
                    >
                      <KeyRound className="size-3.5" />
                      {account?.configured
                        ? pt.updateCredentials
                        : pt.configureAccount}
                    </Button>
                  ) : null}
                </div>
              </div>
              {account?.authenticated ? (
                <div className="text-muted-foreground mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                  {account.display_name ? (
                    <span>{account.display_name}</span>
                  ) : null}
                  {account.username &&
                  account.username !== account.display_name ? (
                    <span className="font-mono">{account.username}</span>
                  ) : null}
                  {account.alias ? (
                    <span className="font-mono">@{account.alias}</span>
                  ) : null}
                  {account.endpoint ? (
                    <span className="max-w-full truncate" title={account.endpoint}>
                      {account.endpoint}
                    </span>
                  ) : null}
                </div>
              ) : account?.error ? (
                <p className="text-destructive mt-2 text-xs break-words">
                  {account.error}
                </p>
              ) : null}
            </div>
          );
        })}
      </div>
    </section>
  );
}
