"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Send, SlidersHorizontal } from "lucide-react";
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

  return (
    <div className="mx-auto w-full max-w-[1400px] space-y-5 px-4 py-6 md:px-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Send className="size-5" />
            <h1 className="text-xl font-semibold">{pt.title}</h1>
          </div>
          <p className="text-muted-foreground max-w-3xl text-sm">
            {pt.description}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setProfileOpen(true)}
        >
          <SlidersHorizontal className="size-4" />
          {pt.contentProfile}
        </Button>
      </header>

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

      <div className="grid gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="bg-card min-w-0 rounded-lg border">
          <div className="flex items-center justify-between border-b p-3">
            <h2 className="text-sm font-medium">{pt.drafts}</h2>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => void handleCreate()}
              disabled={creating}
            >
              <Plus className="size-3.5" />
              {pt.newDraft}
            </Button>
          </div>
          <div className="max-h-[640px] overflow-y-auto p-2">
            {draftsQuery.isLoading ? (
              <div className="space-y-2 p-1">
                {[0, 1, 2].map((item) => (
                  <Skeleton key={item} className="h-20 w-full" />
                ))}
              </div>
            ) : drafts.length === 0 ? (
              <div className="p-3 text-center">
                <p className="text-sm font-medium">{pt.noDraftsTitle}</p>
                <p className="text-muted-foreground mt-1 text-xs">
                  {pt.noDraftsDescription}
                </p>
              </div>
            ) : (
              <div className="space-y-1">
                {drafts.map((draft) => {
                  const active = draft.id === selectedId;
                  return (
                    <button
                      key={draft.id}
                      type="button"
                      onClick={() => void handleSelect(draft)}
                      className={
                        active
                          ? "bg-accent w-full rounded-md border px-3 py-2 text-left"
                          : "hover:bg-accent/60 w-full rounded-md border border-transparent px-3 py-2 text-left"
                      }
                    >
                      <p className="truncate text-sm font-medium">
                        {draft.title || pt.untitled}
                      </p>
                      {draft.summary ? (
                        <p className="text-muted-foreground mt-1 line-clamp-2 text-xs">
                          {draft.summary}
                        </p>
                      ) : null}
                      <div className="text-muted-foreground mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]">
                        <span>{platformLabel(draft.platform)}</span>
                        {draft.platform === "cnblogs" ? (
                          <span>
                            {draft.type === "post" ? pt.post : pt.article}
                          </span>
                        ) : null}
                        <span>{updatedLabel(draft.updated_at)}</span>
                      </div>
                      {draft.tags.length > 0 ? (
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {draft.tags.slice(0, 3).map((tag) => (
                            <span
                              key={tag}
                              className="bg-muted text-muted-foreground rounded px-1.5 py-0.5 text-[10px]"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        <div className="min-w-0">
          {draftQuery.isError ? (
            <div className="text-destructive mb-3 rounded-md border p-3 text-sm">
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

      <PublishingHistory
        publications={publications}
        loading={publicationsQuery.isLoading}
        verifyingId={verifyingId}
        onVerify={(id) => void handleVerify(id)}
      />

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
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{pt.deleteConfirmTitle}</DialogTitle>
            <DialogDescription>{pt.deleteConfirmDescription}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setDeleteOpen(false)}
              disabled={deleting}
            >
              {pt.cancel}
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={() => void handleDelete()}
              disabled={deleting}
            >
              {deleting ? pt.deleting : pt.confirmDelete}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
