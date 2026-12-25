"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { History, PenLine, Plug, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useI18n } from "@/core/i18n/hooks";
import {
  createPublishingDraft,
  deletePublishingDraft,
  fetchPublishingAccounts,
  fetchPublishingDrafts,
  fetchPublishingDraft,
  fetchPublishingOptions,
  fetchPublishingPlatforms,
  fetchPublishingPublications,
  preflightPublishingDraft,
  publishPublishingDraft,
  restorePublishingDraftVersion,
  updatePublishingDraft,
  verifyPublishingPublication,
} from "@/core/publishing/api";
import type {
  PlatformOptions,
  PublishingAccount,
  PublishingDraftSummary,
  PublishingPlatform,
  PublishingMedia,
  PublishingPreflight,
} from "@/core/publishing/types";

import { PublishingAccountCard } from "./account-card";
import {
  editorStateFromDraft,
  payloadFromEditorState,
  PublishingDraftEditor,
  type DraftEditorState,
} from "./draft-editor";
import { PublishingMediaLibraryDialog } from "./media-library-dialog";
import { PublishingMetaweblogDialog } from "./metaweblog-account-dialog";
import { PublishingProfileDialog } from "./profile-dialog";
import { PublishingHistory } from "./publication-history";
import { PublishingOverview } from "./publishing-overview";
import { PublishingVersionHistoryDialog } from "./version-history-dialog";

function updatedLabel(value: string): string {
  if (!value) return "";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}

export function PublishingWorkbench() {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [form, setForm] = useState<DraftEditorState | null>(null);
  const [dirty, setDirty] = useState(false);
  const [strict, setStrict] = useState(true);
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [publishError, setPublishError] = useState<string | null>(null);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [options, setOptions] = useState<PlatformOptions | null>(null);
  const [loadingOptions, setLoadingOptions] = useState(false);
  const [preflight, setPreflight] = useState<PublishingPreflight | null>(null);
  const [checkingPreflight, setCheckingPreflight] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [mediaOpen, setMediaOpen] = useState(false);
  const [restoringVersion, setRestoringVersion] = useState(false);
  const [credentialPlatform, setCredentialPlatform] =
    useState<PublishingPlatform | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<"studio" | "accounts" | "history">(
    "studio",
  );

  useEffect(() => {
    const saved = window.sessionStorage.getItem("harbor-publishing-tab");
    if (saved === "studio" || saved === "accounts" || saved === "history") {
      setActiveTab(saved);
    }
  }, []);

  function switchTab(tab: "studio" | "accounts" | "history") {
    setActiveTab(tab);
    window.sessionStorage.setItem("harbor-publishing-tab", tab);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const platformsQuery = useQuery({
    queryKey: ["publishing", "platforms"],
    queryFn: fetchPublishingPlatforms,
    staleTime: 5 * 60_000,
  });
  const accountsQuery = useQuery({
    queryKey: ["publishing", "accounts"],
    queryFn: fetchPublishingAccounts,
    staleTime: 30_000,
  });
  const draftsQuery = useQuery({
    queryKey: ["publishing", "drafts"],
    queryFn: fetchPublishingDrafts,
  });
  const publicationsQuery = useQuery({
    queryKey: ["publishing", "publications"],
    queryFn: () => fetchPublishingPublications(30),
  });
  const draftQuery = useQuery({
    queryKey: ["publishing", "draft", selectedId],
    queryFn: () => fetchPublishingDraft(selectedId!),
    enabled: Boolean(selectedId),
  });

  const drafts = draftsQuery.data ?? [];
  const publications = publicationsQuery.data ?? [];
  const latestPublication = selectedId
    ? (publications.find((item) => item.draft_id === selectedId) ?? null)
    : null;

  const firstDraftId = draftsQuery.data?.[0]?.id;
  useEffect(() => {
    if (!selectedId && firstDraftId) {
      setSelectedId(firstDraftId);
    }
  }, [firstDraftId, selectedId]);

  useEffect(() => {
    const data = draftQuery.data;
    if (data?.id !== selectedId) return;
    setForm((prev) =>
      prev?.id === data.id && dirty ? prev : editorStateFromDraft(data),
    );
  }, [draftQuery.data, selectedId, dirty]);

  function invalidateDrafts() {
    void queryClient.invalidateQueries({ queryKey: ["publishing", "drafts"] });
  }

  function invalidatePublications() {
    void queryClient.invalidateQueries({
      queryKey: ["publishing", "publications"],
    });
  }

  async function saveCurrent(
    stateOverride?: DraftEditorState,
  ): Promise<DraftEditorState | null> {
    const current = stateOverride ?? form;
    if (!current || saving) return current;
    setSaving(true);
    try {
      const updated = await updatePublishingDraft(
        current.id,
        payloadFromEditorState(current),
        current.revision,
      );
      const nextState = editorStateFromDraft(updated);
      setForm(nextState);
      setDirty(false);
      queryClient.setQueryData(["publishing", "draft", updated.id], updated);
      void queryClient.invalidateQueries({
        queryKey: ["publishing", "versions", updated.id],
      });
      invalidateDrafts();
      toast.success(pt.saved);
      return nextState;
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
      return null;
    } finally {
      setSaving(false);
    }
  }

  async function handleSelect(draft: PublishingDraftSummary) {
    if (draft.id === selectedId) return;
    if (dirty && form) {
      const saved = await saveCurrent();
      if (!saved) return;
    }
    setPublishError(null);
    setPreflight(null);
    setOptions(null);
    setSelectedId(draft.id);
  }

  async function handleCreate() {
    if (creating) return;
    if (dirty && form) {
      const saved = await saveCurrent();
      if (!saved) return;
    }
    setCreating(true);
    try {
      const created = await createPublishingDraft({});
      queryClient.setQueryData(["publishing", "draft", created.id], created);
      setForm(editorStateFromDraft(created));
      setDirty(false);
      setSelectedId(created.id);
      setPublishError(null);
      setPreflight(null);
      setOptions(null);
      invalidateDrafts();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setCreating(false);
    }
  }

  function handleChange(patch: Partial<DraftEditorState>) {
    if (patch.platform !== undefined && patch.platform !== form?.platform) {
      setOptions(null);
    }
    setForm((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...patch };
      if (patch.platform !== undefined && patch.platform !== prev.platform) {
        next.type = "article";
        next.categoriesText = "";
        next.collectionsText = "";
        next.site_category = "";
        if (patch.platform === "juejin") {
          next.access = "public";
        }
      }
      if (patch.type === "article") {
        next.in_site_candidate = false;
        next.in_site_home = false;
      }
      return next;
    });
    setPreflight(null);
    setDirty(true);
  }

  async function handlePublish() {
    if (!form || publishing) return;
    setPublishing(true);
    setPublishError(null);
    try {
      let current = form;
      if (dirty) {
        const saved = await saveCurrent();
        if (!saved) return;
        current = saved;
      }
      const result = await publishPublishingDraft(current.id, strict);
      invalidatePublications();
      if (result.status === "verified") {
        toast.success(pt.publishSuccess);
      } else if (result.status === "verification_failed") {
        setPublishError(result.error ?? pt.publishVerificationFailed);
        toast.error(pt.publishVerificationFailed);
      } else {
        setPublishError(result.error ?? pt.publishFailed);
        toast.error(pt.publishFailed);
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : pt.publishFailed;
      setPublishError(message);
      toast.error(message);
    } finally {
      setPublishing(false);
    }
  }

  async function handlePreflight() {
    if (!form || checkingPreflight) return;
    setCheckingPreflight(true);
    setPublishError(null);
    try {
      let current = form;
      if (dirty) {
        const saved = await saveCurrent();
        if (!saved) return;
        current = saved;
      }
      const result = await preflightPublishingDraft(current.id, strict);
      setPreflight(result);
      if (result.ok) {
        toast.success(pt.preflightPassed);
      } else {
        toast.error(pt.preflightFailedTitle);
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setCheckingPreflight(false);
    }
  }

  async function handleRestoreVersion(revision: number) {
    if (!form || restoringVersion) return;
    setRestoringVersion(true);
    try {
      let current = form;
      if (dirty) {
        const saved = await saveCurrent();
        if (!saved) return;
        current = saved;
      }
      const restored = await restorePublishingDraftVersion(
        current.id,
        revision,
        current.revision,
      );
      const nextState = editorStateFromDraft(restored);
      setForm(nextState);
      setDirty(false);
      setPublishError(null);
      setPreflight(null);
      setHistoryOpen(false);
      queryClient.setQueryData(["publishing", "draft", restored.id], restored);
      void queryClient.invalidateQueries({
        queryKey: ["publishing", "versions", restored.id],
      });
      invalidateDrafts();
      toast.success(pt.versionRestored);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setRestoringVersion(false);
    }
  }

  function handleUseCover(url: string) {
    setForm((prev) => (prev ? { ...prev, featured_image: url } : prev));
    setPreflight(null);
    setDirty(true);
    setMediaOpen(false);
    toast.success(pt.mediaCoverSet);
  }

  function handleInsertBody(media: PublishingMedia) {
    const alt = (media.name || "image").replaceAll("[", "").replaceAll("]", "");
    setForm((prev) => {
      if (!prev) return prev;
      const base = prev.content_md.trimEnd();
      const markdown = `![${alt}](${media.url})`;
      return {
        ...prev,
        content_md: base ? `${base}\n\n${markdown}` : markdown,
      };
    });
    setPreflight(null);
    setDirty(true);
    setMediaOpen(false);
    toast.success(pt.mediaInserted);
  }

  async function handleDelete() {
    if (!form || deleting) return;
    setDeleting(true);
    try {
      await deletePublishingDraft(form.id);
      queryClient.removeQueries({
        queryKey: ["publishing", "draft", form.id],
      });
      queryClient.setQueryData<PublishingDraftSummary[]>(
        ["publishing", "drafts"],
        (old) => (old ?? []).filter((item) => item.id !== form.id),
      );
      setDeleteOpen(false);
      setSelectedId(null);
      setForm(null);
      setDirty(false);
      setPublishError(null);
      setPreflight(null);
      setOptions(null);
      setHistoryOpen(false);
      setMediaOpen(false);
      invalidateDrafts();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setDeleting(false);
    }
  }

  async function handleLoadOptions() {
    if (loadingOptions) return;
    setLoadingOptions(true);
    try {
      const platformId = form?.platform ?? "cnblogs";
      const result = await fetchPublishingOptions(platformId);
      setOptions(result);
      toast.success(pt.optionsLoaded);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setLoadingOptions(false);
    }
  }

  function handleCredentialSaved(saved: PublishingAccount | null) {
    if (saved) {
      queryClient.setQueryData<PublishingAccount[]>(
        ["publishing", "accounts"],
        (old) =>
          (old ?? []).map((item) =>
            item.platform === saved.platform ? saved : item,
          ),
      );
    }
    void queryClient.invalidateQueries({
      queryKey: ["publishing", "accounts"],
    });
  }

  function platformLabel(platformId: string): string {
    return (
      (platformsQuery.data ?? []).find((item) => item.id === platformId)
        ?.name ?? platformId
    );
  }

  async function handleVerify(publicationId: string) {
    if (verifyingId) return;
    setVerifyingId(publicationId);
    try {
      const result = await verifyPublishingPublication(publicationId);
      invalidatePublications();
      if (result.status === "verified") {
        toast.success(pt.publishSuccess);
      } else {
        toast.error(result.error ?? pt.publishVerificationFailed);
      }
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : pt.publishVerificationFailed,
      );
    } finally {
      setVerifyingId(null);
    }
  }

  const tabs = [
    {
      id: "studio" as const,
      label: pt.tabStudio,
      hint: pt.workflowDraft,
      count: drafts.length,
      icon: <PenLine className="size-5" />,
    },
    {
      id: "accounts" as const,
      label: pt.tabAccounts,
      hint: pt.overviewPlatforms,
      count: `${(accountsQuery.data ?? []).filter((item) => item.authenticated).length}/${platformsQuery.data?.length ?? 0}`,
      icon: <Plug className="size-5" />,
    },
    {
      id: "history" as const,
      label: pt.tabHistory,
      hint: pt.overviewPublished,
      count: publications.length,
      icon: <History className="size-5" />,
    },
  ];

  return (
    <div className="mx-auto w-full max-w-[1320px] space-y-7 px-4 py-6 md:px-8 md:py-9">
      <PublishingOverview
        drafts={drafts}
        publications={publications}
        accounts={accountsQuery.data ?? []}
        platforms={platformsQuery.data ?? []}
        creating={creating}
        onNewDraft={() => void handleCreate()}
        onOpenProfile={() => setProfileOpen(true)}
      />

      <div
        role="tablist"
        aria-label={pt.title}
        className="grid grid-cols-3 gap-2 rounded-[26px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-2 shadow-[0_18px_44px_-40px_var(--harbor-shadow)] md:gap-3 md:p-3"
      >
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => switchTab(tab.id)}
              className={
                active
                  ? "flex min-w-0 items-center gap-1.5 rounded-[18px] bg-[var(--harbor-cta)] px-2 py-3.5 sm:gap-2 sm:px-3 text-left text-[var(--harbor-cta-fg)] shadow-sm md:gap-4 md:rounded-[20px] md:px-5 md:py-4"
                  : "flex min-w-0 items-center gap-1.5 rounded-[18px] px-2 py-3.5 sm:gap-2 sm:px-3 text-left text-[var(--harbor-ink)] transition-colors hover:bg-[var(--harbor-accent-soft)] md:gap-4 md:rounded-[20px] md:px-5 md:py-4"
              }
            >
              <span
                className={
                  active
                    ? "hidden size-10 shrink-0 items-center justify-center rounded-2xl bg-white/15 sm:flex md:size-12"
                    : "hidden size-10 shrink-0 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)] sm:flex md:size-12"
                }
              >
                {tab.icon}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13px] font-semibold sm:text-[15px] md:text-[18px]">
                  {tab.label}
                </span>
                <span
                  className={
                    active
                      ? "mt-0.5 hidden truncate text-[13px] text-white/70 md:block"
                      : "mt-0.5 hidden truncate text-[13px] text-[var(--harbor-muted-fg)] md:block"
                  }
                >
                  {tab.hint}
                </span>
              </span>
              <span
                className={
                  active
                    ? "shrink-0 font-landing-serif text-[18px] leading-none font-medium text-white md:text-[28px]"
                    : "shrink-0 font-landing-serif text-[18px] leading-none font-medium text-[var(--harbor-ink)] md:text-[28px]"
                }
              >
                {tab.count}
              </span>
            </button>
          );
        })}
      </div>

      {activeTab === "studio" ? (
        <div className="grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
          <aside className="hidden h-fit min-w-0 rounded-[28px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] shadow-[0_24px_60px_-48px_var(--harbor-shadow)] lg:sticky lg:top-4 lg:block">
            <div className="flex items-start justify-between gap-3 border-b border-[var(--harbor-border-soft)] px-5 py-5">
              <div className="min-w-0">
                <h2 className="font-landing-serif text-[24px] leading-tight font-medium text-[var(--harbor-ink)]">
                  {pt.drafts}
                </h2>
                <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                  {pt.draftLibraryHint}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                onClick={() => void handleCreate()}
                disabled={creating}
                className="h-11 shrink-0 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
              >
                <Plus className="size-4" />
                {pt.newDraft}
              </Button>
            </div>
            <div className="max-h-[720px] space-y-2.5 overflow-y-auto p-3.5">
              {draftsQuery.isLoading ? (
                <div className="space-y-2.5 p-1">
                  {[0, 1, 2].map((item) => (
                    <Skeleton key={item} className="h-28 w-full rounded-2xl" />
                  ))}
                </div>
              ) : drafts.length === 0 ? (
                <div className="px-3 py-10 text-center">
                  <p className="text-[17px] font-medium text-[var(--harbor-ink)]">
                    {pt.noDraftsTitle}
                  </p>
                  <p className="mt-2 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                    {pt.noDraftsDescription}
                  </p>
                </div>
              ) : (
                drafts.map((draft) => {
                  const active = draft.id === selectedId;
                  return (
                    <button
                      key={draft.id}
                      type="button"
                      onClick={() => void handleSelect(draft)}
                      className={
                        active
                          ? "w-full rounded-[20px] border border-[var(--harbor-accent)]/35 bg-[var(--harbor-accent-soft)]/70 px-4 py-4 text-left shadow-sm"
                          : "w-full rounded-[20px] border border-transparent px-4 py-4 text-left transition-colors hover:border-[var(--harbor-border-soft)] hover:bg-[var(--harbor-bg)]"
                      }
                    >
                      <p className="line-clamp-2 text-[16px] leading-7 font-medium text-[var(--harbor-ink)]">
                        {draft.title || pt.untitled}
                      </p>
                      <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px] text-[var(--harbor-muted-fg)]">
                        <span className="rounded-full bg-[var(--harbor-panel)] px-2.5 py-1 font-medium text-[var(--harbor-text-soft)]">
                          {platformLabel(draft.platform)}
                        </span>
                        {draft.platform === "cnblogs" ? (
                          <span>{draft.type === "post" ? pt.post : pt.article}</span>
                        ) : null}
                        <span className="ml-auto">{updatedLabel(draft.updated_at)}</span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </aside>

          <div className="min-w-0">
            <div className="mb-4 rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-4 shadow-[0_20px_50px_-44px_var(--harbor-shadow)] lg:hidden">
              <label
                htmlFor="publishing-mobile-draft"
                className="block text-[15px] font-medium text-[var(--harbor-ink)]"
              >
                {pt.drafts}
              </label>
              <select
                id="publishing-mobile-draft"
                value={selectedId ?? ""}
                onChange={(event) => {
                  const next = drafts.find((item) => item.id === event.target.value);
                  if (next) void handleSelect(next);
                }}
                className="mt-2.5 h-12 w-full rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[16px] text-[var(--harbor-ink)]"
              >
                {drafts.length === 0 ? (
                  <option value="">{pt.noDraftsTitle}</option>
                ) : null}
                {drafts.map((draft) => (
                  <option key={draft.id} value={draft.id}>
                    {draft.title || pt.untitled} · {platformLabel(draft.platform)}
                  </option>
                ))}
              </select>
            </div>
            {draftQuery.isError ? (
              <div className="text-destructive mb-3 rounded-xl border p-4 text-[15px]">
                {pt.loadDraftError}
              </div>
            ) : null}
            <PublishingDraftEditor
              state={form}
              revision={form?.revision}
              updatedAt={form?.updated_at}
              dirty={dirty}
              saving={saving}
              publishing={publishing}
              deleting={deleting}
              strict={strict}
              publishError={publishError}
              preflight={preflight}
              checkingPreflight={checkingPreflight}
              platforms={platformsQuery.data ?? []}
              options={options}
              loadingOptions={loadingOptions}
              latestPublication={latestPublication}
              onChange={handleChange}
              onSave={() => void saveCurrent()}
              onPublish={() => void handlePublish()}
              onDelete={() => setDeleteOpen(true)}
              onPreflight={() => void handlePreflight()}
              onOpenHistory={() => setHistoryOpen(true)}
              onOpenMedia={() => setMediaOpen(true)}
              onStrictChange={(value) => {
                setStrict(value);
                setPreflight(null);
              }}
              onLoadOptions={() => void handleLoadOptions()}
            />
          </div>
        </div>
      ) : null}

      {activeTab === "accounts" ? (
        <PublishingAccountCard
          accounts={accountsQuery.data ?? []}
          platforms={platformsQuery.data ?? []}
          loading={accountsQuery.isLoading || platformsQuery.isLoading}
          refreshing={accountsQuery.isFetching}
          onRefresh={() => {
            void accountsQuery.refetch();
          }}
          onConfigure={(platform) => setCredentialPlatform(platform)}
        />
      ) : null}

      {activeTab === "history" ? (
        <PublishingHistory
          publications={publications}
          loading={publicationsQuery.isLoading}
          verifyingId={verifyingId}
          onVerify={(id) => void handleVerify(id)}
        />
      ) : null}

      <PublishingVersionHistoryDialog
        draftId={form?.id ?? null}
        open={historyOpen}
        currentRevision={form?.revision}
        restoring={restoringVersion}
        onOpenChange={setHistoryOpen}
        onRestore={(revision) => void handleRestoreVersion(revision)}
      />

      <PublishingMediaLibraryDialog
        open={mediaOpen}
        onOpenChange={setMediaOpen}
        onUseCover={handleUseCover}
        onInsertBody={handleInsertBody}
      />

      <PublishingMetaweblogDialog
        open={Boolean(credentialPlatform)}
        account={accountsQuery.data?.find(
          (item) => item.platform === "metaweblog",
        )}
        onOpenChange={(open) => {
          if (!open) setCredentialPlatform(null);
        }}
        onSaved={handleCredentialSaved}
      />

      <PublishingProfileDialog
        open={profileOpen}
        onOpenChange={setProfileOpen}
      />

      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent className="rounded-[24px] p-6">
          <DialogHeader>
            <DialogTitle className="font-landing-serif text-[24px] font-medium">
              {pt.deleteConfirmTitle}
            </DialogTitle>
            <DialogDescription className="text-[14px] leading-6">
              {pt.deleteConfirmDescription}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="gap-3">
            <Button
              type="button"
              variant="outline"
              onClick={() => setDeleteOpen(false)}
              disabled={deleting}
              className="h-10 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[14px] shadow-none"
            >
              {pt.cancel}
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={() => void handleDelete()}
              disabled={deleting}
              className="h-10 rounded-full px-5 text-[14px] shadow-none"
            >
              {deleting ? pt.deleting : pt.confirmDelete}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
