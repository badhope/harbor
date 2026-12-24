"use client";

import { ExternalLink, RefreshCw } from "lucide-react";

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
}: {
  accounts: PublishingAccount[];
  platforms: PublishingPlatform[];
  loading: boolean;
  refreshing: boolean;
  onRefresh: () => void;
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
                {account?.blog_url ? (
                  <a
                    href={account.blog_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-primary inline-flex shrink-0 items-center gap-1 text-sm hover:underline"
                  >
                    {pt.openBlog}
                    <ExternalLink className="size-3.5" />
                  </a>
                ) : null}
              </div>
              {account?.authenticated ? (
                <div className="text-muted-foreground mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                  {account.display_name ? (
                    <span>{account.display_name}</span>
                  ) : null}
                  {account.alias ? (
                    <span className="font-mono">@{account.alias}</span>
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
