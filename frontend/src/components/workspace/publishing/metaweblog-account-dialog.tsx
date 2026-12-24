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
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-4">
          <DialogHeader>
            <DialogTitle>{pt.metaweblogDialogTitle}</DialogTitle>
            <DialogDescription>
              {pt.metaweblogDialogDescription}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-1.5">
            <label className="text-sm font-medium" htmlFor="metaweblog-endpoint">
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
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-sm font-medium" htmlFor="metaweblog-username">
              {pt.metaweblogUsername}
            </label>
            <Input
              id="metaweblog-username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              disabled={busy}
              required
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-sm font-medium" htmlFor="metaweblog-password">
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
            />
            <p className="text-muted-foreground text-xs">
              {pt.metaweblogPasswordHint}
            </p>
          </div>

          {error ? (
            <Alert variant="destructive">
              <AlertDescription className="break-words">{error}</AlertDescription>
            </Alert>
          ) : null}

          <DialogFooter className="sm:justify-between">
            <div>
              {configured ? (
                <Button
                  type="button"
                  variant={confirmingDelete ? "destructive" : "outline"}
                  size="sm"
                  onClick={() => void handleDelete()}
                  disabled={busy}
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
              >
                {pt.cancel}
              </Button>
              <Button type="submit" disabled={!canSubmit}>
                {saving ? pt.metaweblogSaving : pt.metaweblogSave}
              </Button>
            </div>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
