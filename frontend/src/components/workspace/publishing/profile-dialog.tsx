"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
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
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/core/i18n/hooks";
import {
  fetchPublishingProfile,
  savePublishingProfile,
} from "@/core/publishing/api";

function splitLines(value: string): string[] {
  return value
    .split(/[\n,，]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

const TEXTAREA_CLASS =
  "rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 py-3 text-[15px] leading-6 shadow-none";
const INPUT_CLASS =
  "h-11 rounded-xl border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3.5 text-[15px] shadow-none md:text-[15px]";

export function PublishingProfileDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();
  const profileQuery = useQuery({
    queryKey: ["publishing", "profile"],
    queryFn: fetchPublishingProfile,
    enabled: open,
  });
  const [voice, setVoice] = useState("");
  const [taboosText, setTaboosText] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [extraRules, setExtraRules] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    if (!open) {
      setHydrated(false);
      setError(null);
      return;
    }
    const data = profileQuery.data;
    if (!data || hydrated) return;
    setVoice(data.voice);
    setTaboosText(data.taboos.join("\n"));
    setTagsText(data.signature_tags.join(", "));
    setExtraRules(data.extra_rules);
    setHydrated(true);
  }, [open, profileQuery.data, hydrated]);

  const canSave = hydrated && !saving;

  async function handleSave(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSave) return;
    setSaving(true);
    setError(null);
    try {
      await savePublishingProfile({
        voice: voice.trim(),
        taboos: splitLines(taboosText),
        signature_tags: splitLines(tagsText),
        extra_rules: extraRules.trim(),
      });
      await queryClient.invalidateQueries({
        queryKey: ["publishing", "profile"],
      });
      toast.success(pt.profileSaved);
      onOpenChange(false);
    } catch (err) {
      const message = err instanceof Error ? err.message : pt.publishFailed;
      setError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-[24px] p-6 sm:max-w-2xl">
        <form onSubmit={(event) => void handleSave(event)} className="space-y-5">
          <DialogHeader className="space-y-2">
            <DialogTitle className="font-landing-serif text-[24px] font-medium">
              {pt.contentProfile}
            </DialogTitle>
            <DialogDescription className="text-[14px] leading-6">
              {pt.contentProfileDescription}
            </DialogDescription>
          </DialogHeader>

          {profileQuery.isError ? (
            <Alert variant="destructive" className="rounded-xl p-4">
              <AlertDescription className="text-[14px] leading-6">
                {pt.profileLoadFailed}{" "}
                {profileQuery.error instanceof Error
                  ? profileQuery.error.message
                  : ""}
              </AlertDescription>
            </Alert>
          ) : null}

          {error ? (
            <Alert variant="destructive" className="rounded-xl p-4">
              <AlertDescription className="text-[14px] leading-6 break-words">
                {error}
              </AlertDescription>
            </Alert>
          ) : null}

          <div className="space-y-2">
            <label
              className="text-[15px] font-medium text-[var(--harbor-ink)]"
              htmlFor="publishing-profile-voice"
            >
              {pt.profileVoice}
            </label>
            <Textarea
              id="publishing-profile-voice"
              value={voice}
              onChange={(event) => setVoice(event.target.value)}
              placeholder={pt.profileVoicePlaceholder}
              rows={2}
              disabled={!hydrated || saving}
              className={TEXTAREA_CLASS}
            />
          </div>

          <div className="grid gap-5 md:grid-cols-2">
            <div className="space-y-2">
              <label
                className="text-[15px] font-medium text-[var(--harbor-ink)]"
                htmlFor="publishing-profile-taboos"
              >
                {pt.profileTaboos}
              </label>
              <Textarea
                id="publishing-profile-taboos"
                value={taboosText}
                onChange={(event) => setTaboosText(event.target.value)}
                placeholder={pt.profileTaboosPlaceholder}
                rows={4}
                disabled={!hydrated || saving}
                className={TEXTAREA_CLASS}
              />
            </div>

            <div className="space-y-5">
              <div className="space-y-2">
                <label
                  className="text-[15px] font-medium text-[var(--harbor-ink)]"
                  htmlFor="publishing-profile-tags"
                >
                  {pt.profileSignatureTags}
                </label>
                <Input
                  id="publishing-profile-tags"
                  value={tagsText}
                  onChange={(event) => setTagsText(event.target.value)}
                  placeholder={pt.profileSignatureTagsPlaceholder}
                  disabled={!hydrated || saving}
                  className={INPUT_CLASS}
                />
              </div>

              <div className="space-y-2">
                <label
                  className="text-[15px] font-medium text-[var(--harbor-ink)]"
                  htmlFor="publishing-profile-rules"
                >
                  {pt.profileExtraRules}
                </label>
                <Textarea
                  id="publishing-profile-rules"
                  value={extraRules}
                  onChange={(event) => setExtraRules(event.target.value)}
                  placeholder={pt.profileExtraRulesPlaceholder}
                  rows={3}
                  disabled={!hydrated || saving}
                  className={TEXTAREA_CLASS}
                />
              </div>
            </div>
          </div>

          <p className="rounded-xl bg-[var(--harbor-accent-soft)] px-4 py-3 text-[13px] leading-5 text-[var(--harbor-accent-strong)]">
            {pt.profileCheckHint}
          </p>

          <DialogFooter className="gap-3">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={saving}
              className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[14px] shadow-none"
            >
              {pt.cancel}
            </Button>
            <Button
              type="submit"
              disabled={!canSave}
              className="h-10 rounded-full bg-[var(--harbor-cta)] px-5 text-[14px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              {saving ? pt.profileSaving : pt.profileSave}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
