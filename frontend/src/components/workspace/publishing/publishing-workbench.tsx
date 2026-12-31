"use client";

import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, History, Inbox as InboxIcon, LayoutDashboard, Leaf, ListChecks, Loader2, PenLine, Plug, Plus, SlidersHorizontal } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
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
import { useI18n } from "@/core/i18n/hooks";
import {
  createPublishingDraft,
  deletePublishingDraft,
  fetchPublishingAccounts,
  fetchPublishingAssistUsage,
  fetchPublishingDrafts,
  fetchPublishingDraft,
  fetchPublishingOperations,
  fetchPublishingOptions,
  fetchPublishingPlatforms,
  exportPublishingOperationsReport,
  fetchPublishingPublications,
  generatePublishingCover,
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
  Publication,
  PublishingPlatform,
  PublishingTemplate,
  PublishingMedia,
  PublishingPreflight,
} from "@/core/publishing/types";
import { triggerScheduledTask } from "@/core/scheduled-tasks/api";

import {
  editorStateFromDraft,
  payloadFromEditorState,
  type DraftEditorState,
} from "./draft-editor-model";

function TabPanelLoading() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-center justify-center gap-2 rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] py-14 text-[15px] text-[var(--harbor-muted-fg)]"
    >
      <Loader2 className="size-4 animate-spin" />
      <span>正在加载…</span>
    </div>
  );
}

const dialogLoading = () => null;

const PublishingAccountCard = dynamic(
  () => import("./account-card").then((module) => module.PublishingAccountCard),
  { ssr: false, loading: TabPanelLoading },
);
const PublishingBatchDialog = dynamic(
  () => import("./batch-drafts-dialog").then((module) => module.PublishingBatchDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingCollabDialog = dynamic(
  () => import("./collab-dialog").then((module) => module.PublishingCollabDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingInboxPanel = dynamic(
  () => import("./inbox-panel").then((module) => module.PublishingInboxPanel),
  { ssr: false, loading: TabPanelLoading },
);
const PublishingMediaLibraryDialog = dynamic(
  () => import("./media-library-dialog").then((module) => module.PublishingMediaLibraryDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingMetaweblogDialog = dynamic(
  () => import("./metaweblog-account-dialog").then((module) => module.PublishingMetaweblogDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingOperationsCenter = dynamic(
  () => import("./operations-center").then((module) => module.PublishingOperationsCenter),
  { ssr: false, loading: TabPanelLoading },
);
const PublishingOverview = dynamic(
  () => import("./publishing-overview").then((module) => module.PublishingOverview),
  { ssr: false, loading: TabPanelLoading },
);
const PublishingProfileDialog = dynamic(
  () => import("./profile-dialog").then((module) => module.PublishingProfileDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingRemoteDraftsDialog = dynamic(
  () => import("./remote-drafts-dialog").then((module) => module.PublishingRemoteDraftsDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingTemplateDialog = dynamic(
  () => import("./template-dialog").then((module) => module.PublishingTemplateDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingVersionHistoryDialog = dynamic(
  () => import("./version-history-dialog").then((module) => module.PublishingVersionHistoryDialog),
  { ssr: false, loading: dialogLoading },
);
const PublishingDraftEditor = dynamic(
  () => import("./draft-editor").then((module) => module.PublishingDraftEditor),
  { ssr: false, loading: TabPanelLoading },
);
const PublishingHistory = dynamic(
  () => import("./publication-history").then((module) => module.PublishingHistory),
  { ssr: false, loading: TabPanelLoading },
);

export function PublishingWorkbench() {
  const { t } = useI18n();
  const pt = t.publishing;
  const queryClient = useQueryClient();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draftFilter, setDraftFilter] = useState("");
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
  const [triggeringTaskId, setTriggeringTaskId] = useState<string | null>(null);
  const [exportingReport, setExportingReport] = useState(false);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [collabOpen, setCollabOpen] = useState(false);
  const [retryTarget, setRetryTarget] = useState<Publication | null>(null);
  const [retryingPublication, setRetryingPublication] = useState(false);
  const [options, setOptions] = useState<PlatformOptions | null>(null);
  const [loadingOptions, setLoadingOptions] = useState(false);
  const optionsRequestRef = useRef(0);
  const [preflight, setPreflight] = useState<PublishingPreflight | null>(null);
  const [checkingPreflight, setCheckingPreflight] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [mediaOpen, setMediaOpen] = useState(false);
  const [batchOpen, setBatchOpen] = useState(false);
  const [restoringVersion, setRestoringVersion] = useState(false);
  const [credentialPlatform, setCredentialPlatform] =
    useState<PublishingPlatform | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [remotePlatform, setRemotePlatform] = useState<PublishingPlatform | null>(null);
  type PublishingTab = "studio" | "accounts" | "history" | "inbox" | "operations" | "overview";
  const [activeTab, setActiveTab] = useState<PublishingTab>("studio");

  useEffect(() => {
    const saved = window.sessionStorage.getItem("harbor-publishing-tab");
    if (
      saved === "studio" ||
      saved === "accounts" ||
      saved === "history" ||
      saved === "inbox" ||
      saved === "operations" ||
      saved === "overview"
    ) {
      setActiveTab(saved);
    }
  }, []);

  function switchTab(tab: PublishingTab) {
    setActiveTab(tab);
    window.sessionStorage.setItem("harbor-publishing-tab", tab);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const keys = ["ArrowRight", "ArrowLeft", "Home", "End"];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    const currentIndex = tabs.findIndex((tab) => tab.id === activeTab);
    let nextIndex = currentIndex < 0 ? 0 : currentIndex;
    if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % tabs.length;
    if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
    if (event.key === "Home") nextIndex = 0;
    if (event.key === "End") nextIndex = tabs.length - 1;
    const nextTab = tabs[nextIndex]!;
    switchTab(nextTab.id);
    requestAnimationFrame(() => {
      document.getElementById(`publishing-tab-${nextTab.id}`)?.focus();
    });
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
  const publicationsQuery = useInfiniteQuery({
    queryKey: ["publishing", "publications"],
    queryFn: ({ pageParam }) => fetchPublishingPublications(30, pageParam),
    initialPageParam: 0,
    getNextPageParam: (lastPage) => {
      const nextOffset = lastPage.offset + lastPage.publications.length;
      return nextOffset < lastPage.total ? nextOffset : undefined;
    },
  });
  const assistUsageQuery = useQuery({
    queryKey: ["publishing", "assist-usage"],
    queryFn: fetchPublishingAssistUsage,
    enabled: activeTab === "overview",
    staleTime: 30_000,
  });
  const operationsQuery = useQuery({
    queryKey: ["publishing", "operations"],
    queryFn: fetchPublishingOperations,
    enabled: activeTab === "operations",
    staleTime: 30_000,
  });
  const draftQuery = useQuery({
    queryKey: ["publishing", "draft", selectedId],
    queryFn: () => fetchPublishingDraft(selectedId!),
    enabled: Boolean(selectedId),
  });

  const drafts = draftsQuery.data ?? [];
  const filteredDrafts = draftFilter.trim()
    ? drafts.filter((draft) =>
        `${draft.title} ${draft.summary} ${(draft.tags ?? []).join(" ")}`.toLowerCase().includes(draftFilter.trim().toLowerCase()),
      )
    : drafts;
  const publicationPages = publicationsQuery.data?.pages ?? [];
  const publications = publicationPages.flatMap((page) => page.publications);
  const publicationsTotal = publicationPages[0]?.total ?? publications.length;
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
    optionsRequestRef.current += 1;
    setPublishError(null);
    setPreflight(null);
    setOptions(null);
    setLoadingOptions(false);
    setSelectedId(draft.id);
  }

  async function handleOpenDraftById(draftId: string) {
    if (dirty && form && form.id !== draftId) {
      const saved = await saveCurrent();
      if (!saved) return;
    }
    optionsRequestRef.current += 1;
    setPublishError(null);
    setPreflight(null);
    setOptions(null);
    setLoadingOptions(false);
    setSelectedId(draftId);
    setActiveTab("studio");
    window.sessionStorage.setItem("harbor-publishing-tab", "studio");
    void queryClient.invalidateQueries({ queryKey: ["publishing", "draft", draftId] });
    invalidateDrafts();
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
      optionsRequestRef.current += 1;
      setPublishError(null);
      setPreflight(null);
      setOptions(null);
      setLoadingOptions(false);
      invalidateDrafts();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setCreating(false);
    }
  }

  function handleChange(patch: Partial<DraftEditorState>) {
    if (patch.platform !== undefined && patch.platform !== form?.platform) {
      optionsRequestRef.current += 1;
      setOptions(null);
      setLoadingOptions(false);
    }
    setForm((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...patch };
      if (patch.platform !== undefined && patch.platform !== prev.platform) {
        next.type = "article";
        next.article_type = "original";
        next.source_url = "";
        next.categoriesText = "";
        next.collectionsText = "";
        next.site_category = "";
        next.access = "public";
        next.publish_at = null;
      }
      if (
        patch.article_type !== undefined &&
        patch.article_type !== "original" &&
        next.access === "vip"
      ) {
        next.access = "public";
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

  async function handleLoadOptions(silent = false) {
    if (loadingOptions) return;
    const requestId = optionsRequestRef.current + 1;
    optionsRequestRef.current = requestId;
    const platformId = form?.platform ?? "cnblogs";
    setLoadingOptions(true);
    try {
      const result = await fetchPublishingOptions(platformId);
      if (optionsRequestRef.current !== requestId) return;
      setOptions(result);
      if (!silent) toast.success(pt.optionsLoaded);
    } catch (error) {
      if (optionsRequestRef.current !== requestId) return;
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      if (optionsRequestRef.current === requestId) {
        setLoadingOptions(false);
      }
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

  function handleApplyTemplate(template: PublishingTemplate) {
    if (!form) return;
    handleChange({
      title: template.title,
      summary: template.summary,
      content_md: template.content_md,
      tagsText: template.tags.join(", "),
      type: template.type,
    });
    setTemplateOpen(false);
    toast.success(pt.templateApplied);
  }

  async function handleExportReport() {
    if (exportingReport) return;
    setExportingReport(true);
    try {
      const { blob, filename } = await exportPublishingOperationsReport();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      toast.success(pt.operationsExported);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : pt.operationsExportFailed,
      );
    } finally {
      setExportingReport(false);
    }
  }

  async function handleOpenCollab() {
    if (!form) return;
    if (dirty) {
      const saved = await saveCurrent();
      if (!saved) return;
    }
    setCollabOpen(true);
  }

  async function handleGenerateCover() {
    const current = form;
    if (!current) return;
    const title = current.title.trim();
    if (!title) {
      toast.error(pt.coverTitleRequired);
      return;
    }
    if (
      current.platform !== "cnblogs" &&
      current.platform !== "csdn" &&
      current.platform !== "juejin"
    ) {
      toast.error(pt.coverPlatformUnsupported);
      return;
    }
    try {
      const media = await generatePublishingCover({
        title,
        subtitle: current.summary.trim(),
        platform: current.platform,
      });
      handleChange({ featured_image: media.url });
      void queryClient.invalidateQueries({ queryKey: ["publishing", "media"] });
      toast.success(pt.coverGenerated);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : pt.coverGenerateFailed,
      );
    }
  }

  async function confirmRetryPublication() {
    const target = retryTarget;
    if (!target || retryingPublication) return;
    if (!target.draft_id) {
      toast.error(pt.retryDraftMissing);
      return;
    }
    setRetryingPublication(true);
    try {
      const result = await publishPublishingDraft(target.draft_id, strict);
      invalidatePublications();
      invalidateDrafts();
      setRetryTarget(null);
      if (result.status === "failed" || result.status === "verification_failed") {
        toast.error(result.error ?? pt.publishFailed);
      } else {
        toast.success(pt.publishSuccess);
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : pt.publishFailed);
    } finally {
      setRetryingPublication(false);
    }
  }

  async function handleTriggerTask(taskId: string) {
    if (triggeringTaskId) return;
    setTriggeringTaskId(taskId);
    try {
      await triggerScheduledTask(taskId);
      toast.success(pt.operationsRunTriggered);
      void operationsQuery.refetch();
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : pt.operationsRunFailed,
      );
    } finally {
      setTriggeringTaskId(null);
    }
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
      count: drafts.length,
      icon: <PenLine className="size-5" />,
    },
    {
      id: "accounts" as const,
      label: pt.tabAccounts,
      count: `${(accountsQuery.data ?? []).filter((item) => item.authenticated).length}/${platformsQuery.data?.length ?? 0}`,
      icon: <Plug className="size-5" />,
    },
    {
      id: "history" as const,
      label: pt.tabHistory,
      count: publicationsTotal,
      icon: <History className="size-5" />,
    },
    {
      id: "inbox" as const,
      label: pt.tabInbox,
      count: null,
      icon: <InboxIcon className="size-5" />,
    },
    {
      id: "operations" as const,
      label: pt.tabOperations,
      count: null,
      icon: <BarChart3 className="size-5" />,
    },
    {
      id: "overview" as const,
      label: pt.tabOverview,
      count: null,
      icon: <LayoutDashboard className="size-5" />,
    },
  ];

  return (
    <div className="mx-auto w-full max-w-[1120px] space-y-6 px-4 py-6 md:px-8 md:py-8">
      <header className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="inline-flex items-center gap-2 text-[12px] font-semibold tracking-[0.18em] text-[var(--harbor-accent-strong)] uppercase">
            <Leaf className="size-4" />
            {pt.studioEyebrow}
          </p>
          <h1 className="mt-2 font-landing-serif text-[32px] leading-tight font-medium text-[var(--harbor-ink)] md:text-[40px]">
            {pt.title}
          </h1>
          <p className="mt-2 max-w-2xl text-[16px] leading-7 text-[var(--harbor-muted-fg)]">
            {pt.description}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2.5">
          <Button
            type="button"
            variant="outline"
            onClick={() => setProfileOpen(true)}
            className="h-11 flex-1 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[15px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)] sm:flex-none"
          >
            <SlidersHorizontal className="size-4" />
            {pt.contentProfile}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => setBatchOpen(true)}
            disabled={drafts.length === 0}
            className="h-11 flex-1 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[15px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)] sm:flex-none"
          >
            <ListChecks className="size-4" />
            {pt.batchOperations}
          </Button>
          <Button
            type="button"
            onClick={() => void handleCreate()}
            disabled={creating}
            className="h-11 flex-1 rounded-full bg-[var(--harbor-cta)] px-5 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)] sm:flex-none"
          >
            <Plus className="size-4" />
            {pt.newDraft}
          </Button>
        </div>
      </header>

      <div
        role="tablist"
        aria-label={pt.title}
        onKeyDown={handleTabKeyDown}
        className="grid grid-cols-2 gap-1.5 rounded-[24px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-2 shadow-[0_18px_44px_-42px_var(--harbor-shadow)] sm:grid-cols-3 lg:grid-cols-6"
      >
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              id={`publishing-tab-${tab.id}`}
              type="button"
              role="tab"
              aria-selected={active}
              aria-controls={`publishing-panel-${tab.id}`}
              tabIndex={active ? 0 : -1}
              onClick={() => switchTab(tab.id)}
              className={
                active
                  ? "flex min-w-0 items-center justify-between gap-1 rounded-[18px] bg-[var(--harbor-cta)] px-2.5 py-3.5 text-left text-[var(--harbor-cta-fg)] shadow-sm"
                  : "flex min-w-0 items-center justify-between gap-1 rounded-[18px] px-2.5 py-3.5 text-left text-[var(--harbor-ink)] transition-colors hover:bg-[var(--harbor-accent-soft)]"
              }
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <span
                  className={
                    active
                      ? "hidden size-10 shrink-0 items-center justify-center rounded-2xl bg-white/15 md:flex"
                      : "hidden size-10 shrink-0 items-center justify-center rounded-2xl bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)] md:flex"
                  }
                >
                  {tab.icon}
                </span>
                <span className="truncate text-[14px] font-semibold md:text-[15px]">
                  {tab.label}
                </span>
              </span>
              {tab.count !== null ? (
                <span
                  className={
                    active
                      ? "shrink-0 font-landing-serif text-[17px] leading-none font-medium text-white md:text-[19px]"
                      : "shrink-0 font-landing-serif text-[17px] leading-none font-medium text-[var(--harbor-ink)] md:text-[19px]"
                  }
                >
                  {tab.count}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div
        id={`publishing-panel-${activeTab}`}
        role="tabpanel"
        aria-labelledby={`publishing-tab-${activeTab}`}
        tabIndex={0}
        className="outline-none"
      >
      {activeTab === "studio" ? (
        <div className="mx-auto w-full max-w-[1040px] space-y-5">
          <div className="flex flex-col gap-3 rounded-[22px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-4 shadow-[0_20px_50px_-46px_var(--harbor-shadow)] sm:flex-row sm:items-center">
            <label
              htmlFor="publishing-draft-select"
              className="shrink-0 text-[15px] font-medium text-[var(--harbor-ink)]"
            >
              {pt.currentDraft}
            </label>
            <input
              type="search"
              value={draftFilter}
              onChange={(event) => setDraftFilter(event.target.value)}
              placeholder={pt.draftFilterPlaceholder}
              aria-label={pt.draftFilterPlaceholder}
              className="h-12 min-w-0 rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[15px] text-[var(--harbor-ink)] sm:w-48"
            />
            <select
              id="publishing-draft-select"
              value={selectedId ?? ""}
              onChange={(event) => {
                const next = drafts.find((item) => item.id === event.target.value);
                if (next) void handleSelect(next);
              }}
              disabled={draftsQuery.isLoading || filteredDrafts.length === 0}
              className="h-12 min-w-0 flex-1 rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[16px] text-[var(--harbor-ink)] disabled:opacity-60"
            >
              {draftsQuery.isLoading ? (
                <option value="">{pt.loadingDrafts}</option>
              ) : null}
              {!draftsQuery.isLoading && filteredDrafts.length === 0 ? (
                <option value="">{pt.noDraftsTitle}</option>
              ) : null}
              {filteredDrafts.map((draft) => (
                <option key={draft.id} value={draft.id}>
                  {draft.title || pt.untitled} · {platformLabel(draft.platform)}
                </option>
              ))}
            </select>
          </div>
          {(() => {
            const platform = (platformsQuery.data ?? []).find((item) => item.id === form?.platform);
            const capabilityLabels: Record<string, string> = {
              publish: "发布",
              verify: "回读",
              cover_upload: "封面上传",
              columns: "专栏",
              upload_content_image: "正文图片",
              get_drafts: "远端草稿",
              update_post: "远端更新",
              delete_post: "远端删除",
            };
            const caps = Object.entries(platform?.capability_map ?? {})
              .filter(([, enabled]) => enabled)
              .map(([key]) => capabilityLabels[key] ?? key);
            if (!platform || caps.length === 0) return null;
            return (
              <div className="flex flex-wrap items-center gap-2 rounded-[18px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-2.5 text-[13px] text-[var(--harbor-muted-fg)]">
                <span className="font-medium text-[var(--harbor-ink)]">{platform.name}</span>
                {caps.map((cap) => (
                  <span key={cap} className="rounded-full bg-[var(--harbor-accent-soft)] px-2.5 py-0.5 text-[var(--harbor-accent-strong)]">
                    {cap}
                  </span>
                ))}
              </div>
            );
          })()}
          {draftQuery.isError ? (
            <div className="text-destructive rounded-xl border p-4 text-[15px]">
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
            onOpenTemplates={() => setTemplateOpen(true)}
            onOpenCollab={() => void handleOpenCollab()}
            onGenerateCover={
              form &&
              (form.platform === "cnblogs" ||
                form.platform === "csdn" ||
                form.platform === "juejin")
                ? handleGenerateCover
                : undefined
            }
            onStrictChange={(value) => {
              setStrict(value);
              setPreflight(null);
            }}
            onLoadOptions={(silent) => void handleLoadOptions(silent)}
            onOpenDraft={(draftId) => void handleOpenDraftById(draftId)}
          />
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
          onRemoteDrafts={(platform) => setRemotePlatform(platform)}
        />
      ) : null}

      {activeTab === "history" ? (
        <PublishingHistory
          publications={publications}
          total={publicationsTotal}
          loading={publicationsQuery.isLoading}
          loadingMore={publicationsQuery.isFetchingNextPage}
          hasMore={Boolean(publicationsQuery.hasNextPage)}
          verifyingId={verifyingId}
          onVerify={(id) => void handleVerify(id)}
          onOpenDraft={(draftId) => void handleOpenDraftById(draftId)}
          onRetry={(record) => setRetryTarget(record)}
          onLoadMore={() => void publicationsQuery.fetchNextPage()}
        />
      ) : null}

      {activeTab === "inbox" ? <PublishingInboxPanel /> : null}

      {activeTab === "operations" ? (
        <PublishingOperationsCenter
          operations={operationsQuery.data ?? null}
          accounts={accountsQuery.data ?? []}
          loading={operationsQuery.isLoading}
          refreshing={operationsQuery.isFetching}
          onRefresh={() => {
            void operationsQuery.refetch();
          }}
          onTriggerTask={(taskId) => void handleTriggerTask(taskId)}
          triggeringTaskId={triggeringTaskId}
          onExportReport={() => void handleExportReport()}
          exportingReport={exportingReport}
        />
      ) : null}

      {activeTab === "overview" ? (
        <PublishingOverview
          drafts={drafts}
          publications={publications}
          accounts={accountsQuery.data ?? []}
          platforms={platformsQuery.data ?? []}
          assistUsage={assistUsageQuery.data ?? null}
          assistUsageLoading={assistUsageQuery.isLoading}
        />
      ) : null}

      </div>

      <Dialog open={Boolean(retryTarget)} onOpenChange={(open) => { if (!open && !retryingPublication) setRetryTarget(null); }}>
        <DialogContent className="max-w-md rounded-[24px] p-6">
          <DialogHeader>
            <DialogTitle>{pt.retryConfirmTitle}</DialogTitle>
            <DialogDescription className="text-[14px] leading-6">
              {pt.retryConfirmDescription}
            </DialogDescription>
          </DialogHeader>
          {retryTarget ? (
            <p className="rounded-xl bg-[var(--harbor-bg)] px-3.5 py-3 text-[14px] leading-6 text-[var(--harbor-ink)]">
              {retryTarget.draft_title || retryTarget.title || pt.untitled}
            </p>
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={retryingPublication}
              onClick={() => setRetryTarget(null)}
              className="h-11 rounded-full px-5 text-[15px]"
            >
              {pt.close}
            </Button>
            <Button
              type="button"
              disabled={retryingPublication}
              onClick={() => void confirmRetryPublication()}
              className="h-11 rounded-full bg-[var(--harbor-cta)] px-5 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              {retryingPublication ? pt.retryingPublish : pt.retryConfirmAction}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {collabOpen ? <PublishingCollabDialog
        open={collabOpen}
        onOpenChange={setCollabOpen}
        draftId={form?.id ?? null}
        platforms={platformsQuery.data ?? []}
        onApplyTitle={(title) => {
          handleChange({ title });
          toast.success(pt.collabTitleApplied);
        }}
        onOpenDraft={(draftId) => void handleOpenDraftById(draftId)}
      /> : null}

      {templateOpen ? <PublishingTemplateDialog
        open={templateOpen}
        onOpenChange={setTemplateOpen}
        currentDraft={form ? payloadFromEditorState(form) : null}
        platforms={platformsQuery.data ?? []}
        onApply={handleApplyTemplate}
      /> : null}

      {historyOpen ? <PublishingVersionHistoryDialog
        draftId={form?.id ?? null}
        open={historyOpen}
        currentRevision={form?.revision}
        restoring={restoringVersion}
        onOpenChange={setHistoryOpen}
        onRestore={(revision) => void handleRestoreVersion(revision)}
      /> : null}

      {mediaOpen ? <PublishingMediaLibraryDialog
        open={mediaOpen}
        onOpenChange={setMediaOpen}
        onUseCover={handleUseCover}
        onInsertBody={handleInsertBody}
      /> : null}

      {credentialPlatform ? <PublishingMetaweblogDialog
        open={Boolean(credentialPlatform)}
        account={accountsQuery.data?.find(
          (item) => item.platform === "metaweblog",
        )}
        onOpenChange={(open) => {
          if (!open) setCredentialPlatform(null);
        }}
        onSaved={handleCredentialSaved}
      /> : null}

      {profileOpen ? <PublishingProfileDialog
        open={profileOpen}
        onOpenChange={setProfileOpen}
      /> : null}

      {remotePlatform ? <PublishingRemoteDraftsDialog
        open={Boolean(remotePlatform)}
        platform={remotePlatform}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setRemotePlatform(null);
        }}
      /> : null}

      {batchOpen ? <PublishingBatchDialog
        open={batchOpen}
        drafts={drafts}
        onOpenChange={setBatchOpen}
        onCompleted={() => {
          void queryClient.invalidateQueries({ queryKey: ["publishing", "drafts"] });
          void queryClient.invalidateQueries({ queryKey: ["publishing", "publications"] });
        }}
      /> : null}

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
