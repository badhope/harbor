"use client";

import { ExternalLink, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import type { Publication, PublicationStatus } from "@/core/publishing/types";

function verificationFailures(record: Publication): string[] {
  const verification = record.verification;
  if (!verification) return [];
  const failures = verification.failures;
  if (Array.isArray(failures)) {
    return failures.map((item) => String(item));
  }
  return [];
}

function statusLabel(
  status: PublicationStatus,
  pt: ReturnType<typeof useI18n>["t"]["publishing"],
): string {
  if (status === "verified") return pt.statusVerified;
  if (status === "verification_failed") return pt.statusVerificationFailed;
  if (status === "published") return pt.statusPublished;
  return pt.statusFailed;
}

export function PublishingHistory({
  publications,
  loading,
  verifyingId,
  onVerify,
}: {
  publications: Publication[];
  loading: boolean;
  verifyingId: string | null;
  onVerify: (publicationId: string) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;

  return (
    <section className="bg-card rounded-lg border">
      <div className="border-b p-4">
        <h2 className="text-sm font-medium">{pt.publicationRecords}</h2>
      </div>
      {loading ? (
        <div className="text-muted-foreground p-6 text-sm">
          {pt.checkingAccounts}
        </div>
      ) : publications.length === 0 ? (
        <div className="p-6 text-center">
          <p className="text-sm font-medium">{pt.noPublicationsTitle}</p>
          <p className="text-muted-foreground mt-1 text-sm">
            {pt.noPublicationsDescription}
          </p>
        </div>
      ) : (
        <div className="divide-y">
          {publications.map((record) => {
            const failures = verificationFailures(record);
            const canRecheck = Boolean(record.post_id);
            return (
              <article key={record.id} className="space-y-2 p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="truncate font-medium">
                        {record.title || pt.untitled}
                      </h3>
                      <Badge
                        variant={
                          record.status === "verified"
                            ? "secondary"
                            : record.status === "failed" ||
                                record.status === "verification_failed"
                              ? "destructive"
                              : "outline"
                        }
                      >
                        {statusLabel(record.status, pt)}
                      </Badge>
                    </div>
                    <p className="text-muted-foreground mt-1 text-xs">
                      {record.platform_name}
                      {record.post_id
                        ? ` · ${pt.postId} ${record.post_id}`
                        : ""}
                      {` · ${new Date(record.created_at).toLocaleString()}`}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {record.url ? (
                      <a
                        href={record.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-primary inline-flex items-center gap-1 text-sm hover:underline"
                      >
                        {pt.viewPublished}
                        <ExternalLink className="size-3.5" />
                      </a>
                    ) : null}
                    {canRecheck ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={verifyingId === record.id}
                        onClick={() => onVerify(record.id)}
                      >
                        <RefreshCw
                          className={
                            verifyingId === record.id
                              ? "size-3.5 animate-spin"
                              : "size-3.5"
                          }
                        />
                        {verifyingId === record.id ? pt.rechecking : pt.recheck}
                      </Button>
                    ) : null}
                  </div>
                </div>
                {record.error ? (
                  <p className="text-destructive text-xs break-words">
                    {record.error}
                  </p>
                ) : null}
                {failures.length > 0 ? (
                  <ul className="text-destructive list-disc space-y-0.5 pl-5 text-xs">
                    {failures.map((failure, index) => (
                      <li
                        key={`${record.id}-failure-${index}`}
                        className="break-words"
                      >
                        {failure}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
