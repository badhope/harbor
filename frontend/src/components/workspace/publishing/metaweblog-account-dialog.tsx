"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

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
import { Input } from "@/components/ui/input";
import { useI18n } from "@/core/i18n/hooks";
import {
  deletePlatformCredentials,
  savePlatformCredentials,
} from "@/core/publishing/api";
import type { PublishingAccount } from "@/core/publishing/types";

const INPUT_CLASS =
  "h-11 rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[15px] shadow-none md:text-[15px]";

export function PublishingMetaweblogDialog({
  open,
  account,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  account?: PublishingAccount;
  onOpenChange: (open: boolean) => void;
  onSaved: (account: PublishingAccount | null) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [endpoint, setEndpoint] = useState(account?.endpoint ?? "");
  const [username, setUsername] = useState(account?.username ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(
    account?.configured && !account.authenticated ? account.error : null,
  );
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  useEffect(() => {
    if (!open) return;
    setEndpoint(account?.endpoint ?? "");
    setUsername(account?.username ?? "");
    setPassword("");
    setError(
      account?.configured && !account.authenticated
        ? (account.error ?? null)
        : null,
    );
    setConfirmingDelete(false);
  }, [
    open,
    account?.endpoint,
    account?.username,
    account?.configured,
    account?.authenticated,
    account?.error,
  ]);

  const busy = saving || deleting;
  const configured = Boolean(account?.configured);
  const canSubmit =
    endpoint.trim().length > 0 &&
    username.trim().length > 0 &&
    password.length > 0 &&
    !busy;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await savePlatformCredentials("metaweblog", {
        endpoint: endpoint.trim(),
        username: username.trim(),
        password,
      });
      setPassword("");
      onSaved(saved);
      if (saved.authenticated) {
        toast.success(pt.metaweblogSaved);
        onOpenChange(false);
      } else {
        const message = saved.error ?? pt.metaweblogCheckFailed;
        setError(message);
        toast.error(message);
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : pt.publishFailed;
      setError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!configured || busy) return;
    if (!confirmingDelete) {
      setConfirmingDelete(true);
      return;
    }
    setDeleting(true);
    setError(null);
    try {
      await deletePlatformCredentials("metaweblog");
      setPassword("");
      setConfirmingDelete(false);
      onSaved(null);
      toast.success(pt.metaweblogCleared);
      onOpenChange(false);
    } catch (err) {
      const message = err instanceof Error ? err.message : pt.publishFailed;
      setError(message);
      toast.error(message);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-[24px] p-6 sm:max-w-xl">
        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-5">
          <DialogHeader className="space-y-2">
            <DialogTitle className="font-landing-serif text-[24px] font-medium">
              {pt.metaweblogDialogTitle}
            </DialogTitle>
            <DialogDescription className="text-[14px] leading-6">
              {pt.metaweblogDialogDescription}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-2">
            <label
              className="text-[15px] font-medium text-[var(--harbor-ink)]"
              htmlFor="metaweblog-endpoint"
            >
              {pt.metaweblogEndpoint}
            </label>
            <Input
              id="metaweblog-endpoint"
              type="url"
              value={endpoint}
              onChange={(event) => setEndpoint(event.target.value)}
              placeholder={pt.metaweblogEndpointPlaceholder}
              autoComplete="off"
              disabled={busy}
              required
              className={INPUT_CLASS}
            />
          </div>

          <div className="space-y-2">
            <label
              className="text-[15px] font-medium text-[var(--harbor-ink)]"
              htmlFor="metaweblog-username"
            >
              {pt.metaweblogUsername}
            </label>
            <Input
              id="metaweblog-username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              disabled={busy}
              required
              className={INPUT_CLASS}
            />
          </div>

          <div className="space-y-2">
            <label
              className="text-[15px] font-medium text-[var(--harbor-ink)]"
              htmlFor="metaweblog-password"
            >
              {pt.metaweblogPassword}
            </label>
            <Input
              id="metaweblog-password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="new-password"
              disabled={busy}
              required
              className={INPUT_CLASS}
            />
            <p className="text-[13px] leading-5 text-[var(--harbor-muted-fg)]">
              {pt.metaweblogPasswordHint}
            </p>
          </div>

          {error ? (
            <Alert variant="destructive" className="rounded-xl p-4">
              <AlertDescription className="text-[14px] leading-6 break-words">
                {error}
              </AlertDescription>
            </Alert>
          ) : null}

          <DialogFooter className="gap-3 pt-1 sm:justify-between">
            <div>
              {configured ? (
                <Button
                  type="button"
                  variant={confirmingDelete ? "destructive" : "outline"}
                  onClick={() => void handleDelete()}
                  disabled={busy}
                  className={
                    confirmingDelete
                      ? "h-10 rounded-full px-4 text-[13px]"
                      : "h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[13px] shadow-none hover:bg-destructive/5 hover:text-destructive"
                  }
                >
                  {deleting
                    ? pt.deleting
                    : confirmingDelete
                      ? pt.metaweblogClearConfirm
                      : pt.metaweblogClear}
                </Button>
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
                disabled={busy}
                className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[14px] shadow-none"
              >
                {pt.cancel}
              </Button>
              <Button
                type="submit"
                disabled={!canSubmit}
                className="h-10 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
              >
                {saving ? pt.metaweblogSaving : pt.metaweblogSave}
              </Button>
            </div>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
