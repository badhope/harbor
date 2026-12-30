"use client";

import {
  BookOpen,
  Check,
  GitBranch,
  History,
  Images,
  Save,
  Send,
  ShieldCheck,
  Sparkles,
  Sprout,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/core/i18n/hooks";
import type {
  DraftAccess,
  DraftArticleType,
  DraftType,
  PlatformOptions,
  Publication,
  PublishingDraft,
  PublishingDraftInput,
  PublishingPlatform,
  PublishingPlatformSettings,
  PublishingPreflight,
} from "@/core/publishing/types";

import { PublishingAiWritingDialog } from "./ai-writing-dialog";
import { PublishingFlow } from "./publishing-overview";

export type DraftEditorState = Omit<
  PublishingDraft,
  "tags" | "collections" | "categories"
> & {
  tagsText: string;
  collectionsText: string;
  categoriesText: string;
};

function splitList(value: string): string[] {
  return value
    .split(/[,，\n]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function editorStateFromDraft(draft: PublishingDraft): DraftEditorState {
  return {
    ...draft,
    tagsText: draft.tags.join(", "),
    collectionsText: draft.collections.join(", "),
    categoriesText: draft.categories.join(", "),
  };
}

export function payloadFromEditorState(
  state: DraftEditorState,
): PublishingDraftInput {
  return {
    platform: state.platform,
    title: state.title,
    content_md: state.content_md,
    summary: state.summary,
    slug: state.slug,
    tags: splitList(state.tagsText),
    collections: splitList(state.collectionsText),
    categories: splitList(state.categoriesText),
    site_category: state.site_category,
    featured_image: state.featured_image,
    type: state.type,
    article_type: state.article_type,
    source_url: state.source_url,
    password: state.password,
    is_aigc: state.is_aigc,
    access: state.access,
    display_on_home: state.display_on_home,
    allow_comments: state.allow_comments,
    rss: state.rss,
    pinned: state.pinned,
    in_site_candidate: state.in_site_candidate,
    in_site_home: state.in_site_home,
    publish_at: state.publish_at,
    platform_settings: state.platform_settings ?? {},
  };
}

function toLocalDateTimeInput(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 16);
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function fromLocalDateTimeInput(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toISOString();
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block min-w-0 space-y-2.5">
      <span className="block text-[16px] font-medium text-[var(--harbor-ink)]">
        {label}
      </span>
      {children}
      {hint ? (
        <span className="block text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
          {hint}
        </span>
      ) : null}
    </label>
  );
}

function ToggleRow({
  label,
  checked,
  onCheckedChange,
  disabled,
}: {
  label: string;
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex min-h-[52px] items-center justify-between gap-4 py-2">
      <span className="text-[16px] leading-7 text-[var(--harbor-text-soft)]">
        {label}
      </span>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-label={label}
      />
    </div>
  );
}

function ToggleOption({
  label,
  hint,
  checked,
  onCheckedChange,
  disabled,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4 rounded-[18px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] p-4">
      <div className="min-w-0">
        <p className="text-[16px] font-medium leading-7 text-[var(--harbor-ink)]">
          {label}
        </p>
        {hint ? (
          <p className="mt-1 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
            {hint}
          </p>
        ) : null}
      </div>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-label={label}
        className="mt-1 shrink-0"
      />
    </div>
  );
}

const INPUT_CLASS =
  "h-12 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[16px] shadow-none md:text-[16px]";

const SELECT_CLASS =
  "h-12 w-full rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[16px] text-[var(--harbor-ink)]";

type EditorStep = "content" | "settings" | "publish";

export function PublishingDraftEditor({
  state,
  revision,
  updatedAt,
  dirty,
  saving,
  publishing,
  deleting,
  strict,
  publishError,
  preflight,
  checkingPreflight,
  platforms,
  options,
  loadingOptions,
  latestPublication,
  onChange,
  onSave,
  onPublish,
  onDelete,
  onPreflight,
  onOpenHistory,
  onOpenMedia,
  onOpenTemplates,
  onOpenCollab,
  onGenerateCover,
  onStrictChange,
  onLoadOptions,
  onOpenDraft,
}: {
  state: DraftEditorState | null;
  revision?: number;
  updatedAt?: string;
  dirty: boolean;
  saving: boolean;
  publishing: boolean;
  deleting: boolean;
  strict: boolean;
  publishError: string | null;
  preflight: PublishingPreflight | null;
  checkingPreflight: boolean;
  platforms: PublishingPlatform[];
  options: PlatformOptions | null;
  loadingOptions: boolean;
  latestPublication: Publication | null;
  onChange: (patch: Partial<DraftEditorState>) => void;
  onSave: () => void;
  onPublish: () => void;
  onDelete: () => void;
  onPreflight: () => void;
  onOpenHistory: () => void;
  onOpenMedia: () => void;
  onOpenTemplates?: () => void;
  onOpenCollab?: () => void;
  onGenerateCover?: () => Promise<void>;
  onStrictChange: (value: boolean) => void;
  onLoadOptions: (silent?: boolean) => void;
  onOpenDraft?: (draftId: string) => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [step, setStep] = useState<EditorStep>("content");
  const [aiOpen, setAiOpen] = useState(false);
  const [generatingCover, setGeneratingCover] = useState(false);
  const [coverPreviewFailedUrl, setCoverPreviewFailedUrl] = useState("");
  const loadAttemptedRef = useRef("");
  const needsPlatformOptions =
    state?.platform === "cnblogs" ||
    state?.platform === "csdn" ||
    state?.platform === "juejin";
  const optionsKey = state
    ? `${state.id}:${state.platform}:${state.type}`
    : "";

  useEffect(() => {
    setStep("content");
  }, [state?.id]);

  useEffect(() => {
    if (step !== "settings" || !state || !needsPlatformOptions) return;
    if (options || loadingOptions) return;
    if (loadAttemptedRef.current === optionsKey) return;
    loadAttemptedRef.current = optionsKey;
    onLoadOptions(true);
  }, [
    step,
    state,
    needsPlatformOptions,
    optionsKey,
    options,
    loadingOptions,
    onLoadOptions,
  ]);

  if (!state) {
    return (
      <div className="flex min-h-[560px] flex-col items-center justify-center gap-4 rounded-[28px] border border-dashed border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] p-10 text-center">
        <span className="flex size-16 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
          <Sprout className="size-7" />
        </span>
        <h2 className="font-landing-serif text-[28px] font-medium text-[var(--harbor-ink)]">
          {pt.editorNew}
        </h2>
        <p className="max-w-md text-[16px] leading-8 text-[var(--harbor-muted-fg)]">
          {pt.editorEmpty}
        </p>
      </div>
    );
  }

  const busy = saving || publishing || deleting;
  const isCNBlogs = state.platform === "cnblogs";
  const isCSDN = state.platform === "csdn";
  const isJuejin = state.platform === "juejin";
  const isMetaweblog = state.platform === "metaweblog";
  const isPost = isCNBlogs && state.type === "post";
  const hasCover = isCNBlogs || isCSDN || isJuejin;
  const hasCollections = isCNBlogs || isJuejin;
  const hasSlug = isCNBlogs || isMetaweblog;
  const hasPlatformVisibility = isCNBlogs || isCSDN;
  const settings = state.platform_settings ?? {};
  const updateSetting = (
    key: keyof PublishingPlatformSettings,
    value: string | boolean,
  ) => {
    onChange({
      platform_settings: { ...settings, [key]: value },
    });
  };
  const csdnDeclaration =
    typeof settings.csdn_declaration === "string" && settings.csdn_declaration
      ? settings.csdn_declaration
      : "none";
  const csdnTemplate =
    typeof settings.csdn_template === "string" && settings.csdn_template
      ? settings.csdn_template
      : "simple";
  const csdnActivity =
    typeof settings.csdn_activity === "string" ? settings.csdn_activity : "";
  const csdnTopic =
    typeof settings.csdn_topic === "string" ? settings.csdn_topic : "";
  const csdnPublishMode =
    typeof settings.csdn_publish_mode === "string" &&
    settings.csdn_publish_mode
      ? settings.csdn_publish_mode
      : "publish";
  const csdnCreativeAvailable =
    isCSDN && state.article_type === "original" && state.access === "public";
  const csdnActivityOptions = options?.extras?.csdn_activities ?? [];
  const csdnTopicOptions = options?.extras?.csdn_topics ?? [];
  const availableTemplateIds = new Set(
    (options?.extras?.csdn_templates ?? []).map((item) => String(item.id)),
  );
  const juejinTopic =
    typeof settings.juejin_topic === "string" ? settings.juejin_topic : "";
  const metaweblogStatus =
    typeof settings.metaweblog_post_status === "string" &&
    settings.metaweblog_post_status
      ? settings.metaweblog_post_status
      : state.access === "private"
        ? "draft"
        : "publish";
  const publishAtValue = toLocalDateTimeInput(state.publish_at);
  const settingsSummary: string[] = [];
  if (isCSDN) {
    const declarationLabels: Record<string, string> = {
      none: pt.csdnDeclarationNone,
      ai_assisted: pt.csdnDeclarationAi,
      network_curated: pt.csdnDeclarationNetwork,
      personal_opinion: pt.csdnDeclarationOpinion,
    };
    const templateLabels: Record<string, string> = {
      default: pt.csdnTemplateDefault,
      simple: pt.csdnTemplateSimple,
      mogrow: pt.csdnTemplateMogrow,
    };
    const publishModeLabels: Record<string, string> = {
      publish: pt.csdnPublishModePublish,
      draft: pt.csdnPublishModeDraft,
      scheduled: pt.csdnPublishModeScheduled,
    };
    settingsSummary.push(
      `${pt.csdnPublishModeLabel}：${publishModeLabels[csdnPublishMode] ?? pt.csdnPublishModePublish}`,
      `${pt.csdnDeclarationLabel}：${declarationLabels[csdnDeclaration] ?? pt.csdnDeclarationNone}`,
      `${pt.csdnTemplateLabel}：${templateLabels[csdnTemplate] ?? pt.csdnTemplateSimple}`,
    );
    if (csdnPublishMode === "scheduled" && state.publish_at) {
      settingsSummary.push(
        `${pt.csdnScheduledAtLabel}：${toLocalDateTimeInput(state.publish_at).replace("T", " ")}`,
      );
    }
    if (state.article_type !== "original") {
      settingsSummary.push(
        `${pt.csdnSourceAuthorizedLabel}：${settings.csdn_source_authorized ? "✓" : "—"}`,
      );
    }
    if (csdnCreativeAvailable && csdnActivity) {
      settingsSummary.push(`${pt.csdnActivityLabel}：${csdnActivity}`);
    }
    if (csdnCreativeAvailable && csdnTopic) {
      settingsSummary.push(`${pt.csdnTopicLabel}：${csdnTopic}`);
    }
    settingsSummary.push(
      `${pt.csdnMultiPlatformLabel}：${settings.csdn_multi_platform ? "✓" : "—"}`,
      `${pt.csdnGitcodeBackupLabel}：${settings.csdn_gitcode_backup ? "✓" : "—"}`,
    );
  } else if (isCNBlogs) {
    settingsSummary.push(
      `${pt.cnblogsPasswordLabel}：${state.password ? "✓" : "—"}`,
      `${pt.cnblogsDraftLabel}：${settings.cnblogs_draft ? "✓" : "—"}`,
    );
    if (state.publish_at) {
      settingsSummary.push(`${pt.publishAtLabel}：${toLocalDateTimeInput(state.publish_at).replace("T", " ")}`);
    }
  } else if (isJuejin) {
    if (juejinTopic) settingsSummary.push(`${pt.juejinTopicLabel}：${juejinTopic}`);
  } else if (isMetaweblog) {
    settingsSummary.push(
      `${pt.metaweblogStatusLabel}：${metaweblogStatus === "draft" ? pt.metaweblogStatusDraft : pt.metaweblogStatusPublish}`,
    );
    if (state.publish_at) {
      settingsSummary.push(`${pt.publishAtLabel}：${toLocalDateTimeInput(state.publish_at).replace("T", " ")}`);
    }
  }
  const summaryPlaceholder = isCSDN
    ? pt.summaryPlaceholderCSDN
    : isJuejin
      ? pt.summaryPlaceholderJuejin
      : pt.summaryPlaceholder;
  const summaryMaxLength = isCSDN ? 256 : isJuejin ? 100 : 2000;
  const tagsPlaceholder = isCSDN
    ? pt.tagsPlaceholderCSDN
    : isJuejin
      ? pt.tagsPlaceholderJuejin
      : pt.tagsPlaceholder;
  const categoriesPlaceholder = isCSDN
    ? pt.categoriesPlaceholderCSDN
    : isJuejin
      ? pt.categoriesPlaceholderJuejin
      : pt.categoriesPlaceholder;
  const categoriesHint = isCSDN
    ? pt.categoriesHintCSDN
    : isJuejin
      ? pt.categoriesHintJuejin
      : undefined;
  const coverPlaceholder = isCSDN
    ? pt.coverPlaceholderCSDN
    : isJuejin
      ? pt.coverPlaceholderJuejin
      : pt.coverPlaceholderCNBlogs;
  const coverHint = isCSDN
    ? pt.coverHintCSDN
    : isJuejin
      ? pt.coverHintJuejin
      : undefined;
  const platformName =
    platforms.find((item) => item.id === state.platform)?.name ??
    state.platform;
  const categoryOptions = options
    ? isPost
      ? options.post_categories
      : options.article_categories
    : [];
  const selectedCategory = splitList(state.categoriesText)[0] ?? "";
  const selectedCollections = splitList(state.collectionsText);
  const useCategorySelect =
    (isCSDN || isJuejin) && categoryOptions.length > 0;
  async function handleGenerateCover() {
    if (!onGenerateCover || generatingCover) return;
    setGeneratingCover(true);
    try {
      await onGenerateCover();
    } finally {
      setGeneratingCover(false);
    }
  }

  const coverPreview = state.featured_image.trim();
  const showCoverPreview =
    /^https?:\/\//.test(coverPreview) && coverPreviewFailedUrl !== coverPreview;

  const currentCollectionsText = state.collectionsText;

  function toggleJuejinCollection(title: string) {
    const current = splitList(currentCollectionsText);
    const active = current.includes(title);
    if (active) {
      onChange({
        collectionsText: current.filter((item) => item !== title).join(", "),
      });
      return;
    }
    if (current.length >= 3) return;
    onChange({ collectionsText: [...current, title].join(", ") });
  }

  const steps: Array<{ id: EditorStep; label: string; hint: string }> = [
    { id: "content", label: pt.editorStepContent, hint: pt.editorStepContentHint },
    { id: "settings", label: pt.editorStepSettings, hint: pt.editorStepSettingsHint },
    { id: "publish", label: pt.editorStepPublish, hint: pt.editorStepPublishHint },
  ];

  return (
    <section className="min-w-0 overflow-hidden rounded-[28px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] shadow-[0_24px_60px_-48px_var(--harbor-shadow)]">
      <div className="border-b border-[var(--harbor-border-soft)] px-5 py-5 md:px-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--harbor-accent-soft)] px-3.5 py-1.5 text-[13px] font-medium text-[var(--harbor-accent-strong)]">
              <Sprout className="size-4" />
              {platformName}
              {isCNBlogs ? ` · ${state.type === "post" ? pt.post : pt.article}` : ""}
            </span>
            {revision ? (
              <span className="text-[14px] text-[var(--harbor-muted-fg)]">v{revision}</span>
            ) : null}
            {dirty ? (
              <span className="rounded-full bg-[#c7a86a]/18 px-3 py-1 text-[13px] font-medium text-[#8a6a2c]">
                {pt.unsavedChanges}
              </span>
            ) : updatedAt ? (
              <span className="text-[14px] text-[var(--harbor-muted-fg)]">
                {new Date(updatedAt).toLocaleDateString()}
              </span>
            ) : null}
          </div>

          <div className="flex w-full shrink-0 items-center gap-2.5 sm:w-auto">
            <Button
              type="button"
              variant="outline"
              onClick={onSave}
              disabled={busy || !dirty}
              className="h-12 flex-1 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)] sm:flex-none"
            >
              <Save className="size-4" />
              {saving ? pt.saving : pt.save}
            </Button>
            <Button
              type="button"
              onClick={onPublish}
              disabled={busy}
              className="h-12 flex-1 rounded-full bg-[var(--harbor-cta)] px-6 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)] sm:flex-none"
            >
              <Send className="size-4" />
              {publishing ? pt.publishing : pt.publish}
            </Button>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-3 gap-2 rounded-[20px] bg-[var(--harbor-surface)] p-1.5">
          {steps.map((item, index) => {
            const active = step === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setStep(item.id)}
                className={
                  active
                    ? "flex items-center justify-center gap-2 rounded-[16px] bg-[var(--harbor-panel)] px-2 py-3 text-[14px] font-semibold text-[var(--harbor-ink)] shadow-sm sm:text-[15px] md:text-[16px]"
                    : "flex items-center justify-center gap-2 rounded-[16px] px-2 py-3 text-[14px] text-[var(--harbor-muted-fg)] transition-colors hover:text-[var(--harbor-ink)] sm:text-[15px] md:text-[16px]"
                }
              >
                <span
                  className={
                    active
                      ? "hidden size-7 items-center justify-center rounded-full bg-[var(--harbor-cta)] text-[13px] font-semibold text-[var(--harbor-cta-fg)] sm:flex"
                      : "hidden size-7 items-center justify-center rounded-full border border-[var(--harbor-border-strong)] text-[13px] sm:flex"
                  }
                >
                  {active && item.id === "publish" ? <Check className="size-3.5" /> : index + 1}
                </span>
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {step === "content" ? (
        <div className="space-y-7 px-5 py-7 md:px-8">
          <Field label={pt.fieldTitle}>
            <Input
              value={state.title}
              onChange={(event) => onChange({ title: event.target.value })}
              placeholder={pt.titlePlaceholder}
              maxLength={200}
              className="h-14 rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[18px] font-medium shadow-none md:text-[18px]"
            />
          </Field>
          <Field label={pt.fieldSummary}>
            <Textarea
              value={state.summary}
              onChange={(event) => onChange({ summary: event.target.value })}
              placeholder={summaryPlaceholder}
              rows={3}
              maxLength={summaryMaxLength}
              className="min-h-[118px] rounded-[16px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 py-3 text-[16px] leading-8 shadow-none"
            />
          </Field>
          <Field label={pt.fieldContent} hint={pt.contentHint}>
            <Textarea
              value={state.content_md}
              onChange={(event) => onChange({ content_md: event.target.value })}
              placeholder={pt.contentPlaceholder}
              className="min-h-[540px] rounded-[18px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] p-5 font-mono text-[15px] leading-8 shadow-none"
              spellCheck={false}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-3 border-t border-[var(--harbor-border-soft)] pt-6">
            <Button
              type="button"
              variant="outline"
              onClick={() => setAiOpen(true)}
              disabled={busy}
              className="h-11 rounded-full border-[var(--harbor-accent)]/40 bg-[var(--harbor-accent-soft)] px-5 text-[15px] font-medium text-[var(--harbor-accent-strong)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
            >
              <Sparkles className="size-4" />
              {pt.aiWriting}
            </Button>
            {onOpenTemplates ? (
              <Button
                type="button"
                variant="outline"
                onClick={onOpenTemplates}
                disabled={busy}
                className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
              >
                <BookOpen className="size-4" />
                {pt.templates}
              </Button>
            ) : null}
            {onOpenCollab ? (
              <Button
                type="button"
                variant="outline"
                onClick={onOpenCollab}
                disabled={busy}
                className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
              >
                <GitBranch className="size-4" />
                {pt.collabButton}
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              onClick={onOpenMedia}
              disabled={busy}
              className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
            >
              <Images className="size-4" />
              {pt.mediaLibrary}
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={onOpenHistory}
              disabled={busy}
              className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
            >
              <History className="size-4" />
              {pt.versionHistory}
            </Button>
            <Button
              type="button"
              onClick={() => setStep("settings")}
              className="ml-auto h-11 rounded-full bg-[var(--harbor-cta)] px-6 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
            >
              {pt.editorStepSettings} →
            </Button>
          </div>
        </div>
      ) : null}

      {step === "settings" ? (
        <div className="space-y-6 px-5 py-7 md:px-8">
          <div className="grid gap-6 xl:grid-cols-2">
            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <h3 className="mb-5 text-[19px] font-semibold text-[var(--harbor-ink)]">
                {pt.publishingOptions}
              </h3>
              <div className="space-y-5">
                <Field label={pt.platformLabel}>
                  <select
                    className={SELECT_CLASS}
                    value={state.platform}
                    onChange={(event) => onChange({ platform: event.target.value })}
                    disabled={busy || platforms.length <= 1}
                  >
                    {platforms.map((platform) => (
                      <option key={platform.id} value={platform.id}>
                        {platform.name}
                      </option>
                    ))}
                  </select>
                </Field>
                {isCNBlogs ? (
                  <Field label={pt.typeLabel}>
                    <select
                      className={SELECT_CLASS}
                      value={state.type}
                      onChange={(event) => onChange({ type: event.target.value as DraftType })}
                    >
                      <option value="article">{pt.article}</option>
                      <option value="post">{pt.post}</option>
                    </select>
                  </Field>
                ) : null}
                {isCSDN ? (
                  <>
                    <Field label={pt.articleTypeLabel} hint={pt.articleTypeHint}>
                      <select
                        className={SELECT_CLASS}
                        value={state.article_type}
                        onChange={(event) =>
                          onChange({
                            article_type: event.target.value as DraftArticleType,
                          })
                        }
                      >
                        <option value="original">{pt.articleTypeOriginal}</option>
                        <option value="repost">{pt.articleTypeRepost}</option>
                        <option value="translated">{pt.articleTypeTranslated}</option>
                      </select>
                    </Field>
                    {state.article_type !== "original" ? (
                      <Field
                        label={pt.sourceUrlLabel}
                        hint={
                          state.article_type === "repost"
                            ? pt.sourceUrlRepostHint
                            : pt.sourceUrlTranslatedHint
                        }
                      >
                        <Input
                          value={state.source_url}
                          onChange={(event) =>
                            onChange({ source_url: event.target.value })
                          }
                          placeholder={pt.sourceUrlPlaceholder}
                          maxLength={1000}
                          className={INPUT_CLASS}
                        />
                      </Field>
                    ) : null}
                  </>
                ) : null}
                {hasPlatformVisibility ? (
                  <Field label={pt.accessLabel}>
                    <select
                      className={SELECT_CLASS}
                      value={state.access}
                      onChange={(event) => onChange({ access: event.target.value as DraftAccess })}
                    >
                      <option value="public">{pt.accessPublic}</option>
                      {isCSDN ? (
                        <>
                          <option value="login">{pt.accessLoginCSDN}</option>
                          <option value="vip" disabled={state.article_type !== "original"}>
                            {pt.accessVipCSDN}
                          </option>
                        </>
                      ) : (
                        <option value="login">{pt.accessLogin}</option>
                      )}
                      <option value="private">{pt.accessPrivate}</option>
                    </select>
                  </Field>
                ) : isJuejin ? (
                  <p className="rounded-[14px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-3.5 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                    {pt.juejinAccessNote}
                  </p>
                ) : null}
                {hasSlug ? (
                  <Field label={pt.fieldSlug}>
                    <Input
                      value={state.slug}
                      onChange={(event) => onChange({ slug: event.target.value })}
                      placeholder={pt.slugPlaceholder}
                      maxLength={150}
                      className={INPUT_CLASS}
                    />
                  </Field>
                ) : null}
              </div>
              {isCNBlogs ? (
                <div className="mt-6 divide-y divide-[var(--harbor-border-soft)] border-t border-[var(--harbor-border-soft)] pt-2">
                  <ToggleRow label={pt.aigc} checked={state.is_aigc} onCheckedChange={(value) => onChange({ is_aigc: value })} />
                  <ToggleRow label={pt.displayOnHome} checked={state.display_on_home} onCheckedChange={(value) => onChange({ display_on_home: value })} />
                  <ToggleRow label={pt.allowComments} checked={state.allow_comments} onCheckedChange={(value) => onChange({ allow_comments: value })} />
                  <ToggleRow label={pt.rss} checked={state.rss} onCheckedChange={(value) => onChange({ rss: value })} />
                  <ToggleRow label={pt.pinned} checked={state.pinned} onCheckedChange={(value) => onChange({ pinned: value })} />
                  <ToggleRow label={pt.inSiteCandidate} checked={state.in_site_candidate} onCheckedChange={(value) => onChange({ in_site_candidate: value })} disabled={!isPost} />
                  <ToggleRow label={pt.inSiteHome} checked={state.in_site_home} onCheckedChange={(value) => onChange({ in_site_home: value })} disabled={!isPost} />
                </div>
              ) : null}
            </div>

            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <div className="mb-5 flex items-center justify-between gap-3">
                <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">{pt.metadata}</h3>
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => onLoadOptions()}
                  disabled={loadingOptions}
                  className="h-10 rounded-full px-4 text-[14px] text-[var(--harbor-accent-strong)] hover:bg-[var(--harbor-accent-soft)]"
                >
                  {loadingOptions ? pt.loadingOptions : pt.loadOptions}
                </Button>
              </div>
              <div className="space-y-5">
                <Field label={pt.fieldTags}>
                  <Input value={state.tagsText} onChange={(event) => onChange({ tagsText: event.target.value })} placeholder={tagsPlaceholder} className={INPUT_CLASS} />
                </Field>
                {isJuejin && options?.collections.length ? (
                  <div className="space-y-2.5">
                    <span className="block text-[16px] font-medium text-[var(--harbor-ink)]">
                      {pt.fieldCollections}
                    </span>
                    <div className="flex flex-wrap gap-2.5">
                      {options.collections.map((item) => {
                        const active = selectedCollections.includes(item.title);
                        const limitReached =
                          !active && selectedCollections.length >= 3;
                        return (
                          <button
                            key={`collection-${item.id ?? item.title}`}
                            type="button"
                            aria-pressed={active}
                            disabled={limitReached}
                            onClick={() => toggleJuejinCollection(item.title)}
                            className={
                              active
                                ? "rounded-full border border-[var(--harbor-accent-strong)] bg-[var(--harbor-accent-soft)] px-4 py-2.5 text-[15px] font-medium text-[var(--harbor-accent-strong)]"
                                : "rounded-full border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 py-2.5 text-[15px] text-[var(--harbor-ink)] disabled:cursor-not-allowed disabled:opacity-40"
                            }
                          >
                            {active ? "✓ " : ""}
                            {item.title}
                          </button>
                        );
                      })}
                    </div>
                    <span className="block text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                      {pt.collectionsHintJuejin}
                    </span>
                  </div>
                ) : isJuejin && options?.collections.length === 0 ? (
                  <Field label={pt.fieldCollections} hint={pt.noCollectionsJuejin}>
                    <p className="rounded-[14px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-3.5 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                      {pt.noCollectionsJuejin}
                    </p>
                  </Field>
                ) : hasCollections ? (
                  <Field label={pt.fieldCollections} hint={isJuejin ? pt.collectionsHintJuejin : undefined}>
                    <Input
                      list={isCNBlogs ? "publishing-collections" : undefined}
                      value={state.collectionsText}
                      onChange={(event) => onChange({ collectionsText: event.target.value })}
                      placeholder={isJuejin ? pt.collectionsPlaceholderJuejin : pt.collectionsPlaceholder}
                      className={INPUT_CLASS}
                    />
                    {options?.collections.length ? (
                      <datalist id="publishing-collections">
                        {options.collections.map((item) => (
                          <option key={`collection-${item.id ?? item.title}`} value={item.title} />
                        ))}
                      </datalist>
                    ) : null}
                  </Field>
                ) : null}
                <Field label={pt.fieldCategories} hint={categoriesHint}>
                  {useCategorySelect ? (
                    <select
                      className={SELECT_CLASS}
                      value={selectedCategory}
                      onChange={(event) =>
                        onChange({ categoriesText: event.target.value })
                      }
                    >
                      <option value="">{categoriesPlaceholder}</option>
                      {selectedCategory &&
                      !categoryOptions.some((item) => item.title === selectedCategory) ? (
                        <option value={selectedCategory}>{selectedCategory}</option>
                      ) : null}
                      {categoryOptions.map((item) => (
                        <option
                          key={`category-${item.id ?? item.title}`}
                          value={item.title}
                        >
                          {item.title}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <Input
                      list={
                        isCNBlogs && categoryOptions.length
                          ? "publishing-categories"
                          : undefined
                      }
                      value={state.categoriesText}
                      onChange={(event) => onChange({ categoriesText: event.target.value })}
                      placeholder={categoriesPlaceholder}
                      className={INPUT_CLASS}
                    />
                  )}
                  {isCNBlogs && categoryOptions.length ? (
                    <datalist id="publishing-categories">
                      {categoryOptions.map((item) => (
                        <option key={`category-${item.id ?? item.title}`} value={item.title} />
                      ))}
                    </datalist>
                  ) : null}
                </Field>
                {isCNBlogs ? (
                  <Field label={pt.fieldSiteCategory}>
                    <Input
                      list="publishing-site-categories"
                      value={state.site_category}
                      onChange={(event) => onChange({ site_category: event.target.value })}
                      placeholder={pt.siteCategoryPlaceholder}
                      disabled={!isPost}
                      className={INPUT_CLASS}
                    />
                    {options?.site_categories.length ? (
                      <datalist id="publishing-site-categories">
                        {options.site_categories.map((item) => (
                          <option key={`site-${item.id ?? item.title}`} value={item.title} />
                        ))}
                      </datalist>
                    ) : null}
                  </Field>
                ) : null}
                {hasCover ? (
                  <div className="space-y-2.5">
                    <span className="block text-[16px] font-medium text-[var(--harbor-ink)]">
                      {pt.fieldFeaturedImage}
                    </span>
                    <div className="flex flex-col gap-2.5 sm:flex-row">
                      <Input
                        value={state.featured_image}
                        onChange={(event) =>
                          onChange({ featured_image: event.target.value })
                        }
                        placeholder={coverPlaceholder}
                        className={`${INPUT_CLASS} min-w-0 flex-1`}
                      />
                      <Button
                        type="button"
                        variant="outline"
                        onClick={onOpenMedia}
                        disabled={busy}
                        className="h-12 shrink-0 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                      >
                        <Images className="size-4" />
                        {pt.chooseCover}
                      </Button>
                      {onGenerateCover ? (
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() => void handleGenerateCover()}
                          disabled={busy || generatingCover || !state.title.trim()}
                          className="h-12 shrink-0 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                        >
                          <Sparkles className={generatingCover ? "size-4 animate-spin" : "size-4"} />
                          {generatingCover ? pt.generatingCover : pt.generateCover}
                        </Button>
                      ) : null}
                    </div>
                    {coverHint ? (
                      <span className="block text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                        {coverHint}
                      </span>
                    ) : null}
                    {showCoverPreview ? (
                      <div className="h-28 w-48 overflow-hidden rounded-xl border border-[var(--harbor-border-soft)] bg-[var(--harbor-muted)]">
                        <img
                          src={coverPreview}
                          alt={pt.fieldFeaturedImage}
                          className="h-full w-full object-cover"
                          referrerPolicy="no-referrer"
                          onError={() => setCoverPreviewFailedUrl(coverPreview)}
                        />
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </div>
          </div>

          {isCNBlogs ? (
            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">
                {pt.cnblogsOptions}
              </h3>
              <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                {pt.cnblogsOptionsHint}
              </p>
              <div className="mt-5 grid gap-5 md:grid-cols-2">
                <Field label={pt.cnblogsPasswordLabel} hint={pt.cnblogsPasswordHint}>
                  <Input
                    type="password"
                    value={state.password}
                    onChange={(event) => onChange({ password: event.target.value })}
                    placeholder={pt.cnblogsPasswordPlaceholder}
                    maxLength={100}
                    autoComplete="new-password"
                    className={INPUT_CLASS}
                  />
                </Field>
                <Field label={pt.publishAtLabel} hint={pt.publishAtHint}>
                  <div className="flex min-w-0 flex-col gap-2.5 sm:flex-row">
                    <Input
                      type="datetime-local"
                      value={publishAtValue}
                      onChange={(event) =>
                        onChange({ publish_at: fromLocalDateTimeInput(event.target.value) })
                      }
                      className={`${INPUT_CLASS} w-full min-w-0 flex-1`}
                    />
                    {state.publish_at ? (
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => onChange({ publish_at: null })}
                        className="h-12 w-full shrink-0 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none sm:w-auto"
                      >
                        {pt.publishAtClear}
                      </Button>
                    ) : null}
                  </div>
                </Field>
                <div className="md:col-span-2">
                  <ToggleOption
                    label={pt.cnblogsDraftLabel}
                    hint={pt.cnblogsDraftHint}
                    checked={Boolean(settings.cnblogs_draft)}
                    onCheckedChange={(value) => updateSetting("cnblogs_draft", value)}
                  />
                </div>
              </div>
            </div>
          ) : null}

          {isCSDN ? (
            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">
                {pt.csdnOptions}
              </h3>
              <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                {pt.csdnOptionsHint}
              </p>
              <div className="mt-5 grid gap-5 md:grid-cols-2">
                <Field label={pt.csdnPublishModeLabel} hint={pt.csdnPublishModeHint}>
                  <select
                    className={SELECT_CLASS}
                    value={csdnPublishMode}
                    onChange={(event) =>
                      updateSetting("csdn_publish_mode", event.target.value)
                    }
                  >
                    <option value="publish">{pt.csdnPublishModePublish}</option>
                    <option value="draft">{pt.csdnPublishModeDraft}</option>
                    <option value="scheduled">{pt.csdnPublishModeScheduled}</option>
                  </select>
                </Field>
                {csdnPublishMode === "scheduled" ? (
                  <Field label={pt.csdnScheduledAtLabel} hint={pt.csdnScheduledAtHint}>
                    <div className="flex min-w-0 flex-col gap-2.5 sm:flex-row">
                      <Input
                        type="datetime-local"
                        step={900}
                        value={publishAtValue}
                        onChange={(event) =>
                          onChange({
                            publish_at: fromLocalDateTimeInput(event.target.value),
                          })
                        }
                        className={`${INPUT_CLASS} w-full min-w-0 flex-1`}
                      />
                      {state.publish_at ? (
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() => onChange({ publish_at: null })}
                          className="h-12 w-full shrink-0 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none sm:w-auto"
                        >
                          {pt.publishAtClear}
                        </Button>
                      ) : null}
                    </div>
                  </Field>
                ) : null}
                <Field label={pt.csdnDeclarationLabel}>
                  <select
                    className={SELECT_CLASS}
                    value={csdnDeclaration}
                    onChange={(event) => updateSetting("csdn_declaration", event.target.value)}
                  >
                    <option value="none">{pt.csdnDeclarationNone}</option>
                    <option value="ai_assisted">{pt.csdnDeclarationAi}</option>
                    <option value="network_curated">{pt.csdnDeclarationNetwork}</option>
                    <option value="personal_opinion">{pt.csdnDeclarationOpinion}</option>
                  </select>
                </Field>
                <Field label={pt.csdnTemplateLabel} hint={pt.csdnTemplateHint}>
                  <select
                    className={SELECT_CLASS}
                    value={csdnTemplate}
                    onChange={(event) => updateSetting("csdn_template", event.target.value)}
                  >
                    <option
                      value="default"
                      disabled={availableTemplateIds.size > 0 && !availableTemplateIds.has("default")}
                    >
                      {pt.csdnTemplateDefault}
                    </option>
                    <option
                      value="simple"
                      disabled={availableTemplateIds.size > 0 && !availableTemplateIds.has("simple")}
                    >
                      {pt.csdnTemplateSimple}
                    </option>
                    <option
                      value="mogrow"
                      disabled={availableTemplateIds.size > 0 && !availableTemplateIds.has("mogrow")}
                    >
                      {pt.csdnTemplateMogrow}
                    </option>
                  </select>
                </Field>
                <Field
                  label={pt.csdnActivityLabel}
                  hint={csdnCreativeAvailable ? pt.csdnActivityHint : pt.csdnCreativeUnavailableHint}
                >
                  <Input
                    list="csdn-activity-options"
                    value={csdnActivity}
                    disabled={!csdnCreativeAvailable}
                    onChange={(event) => {
                      const value = event.target.value;
                      onChange({
                        platform_settings: {
                          ...settings,
                          csdn_activity: value,
                          ...(value.trim() ? { csdn_topic: "" } : {}),
                        },
                      });
                    }}
                    placeholder={pt.csdnActivityPlaceholder}
                    maxLength={100}
                    className={INPUT_CLASS}
                  />
                  {csdnActivityOptions.length ? (
                    <datalist id="csdn-activity-options">
                      {csdnActivityOptions.map((item) => (
                        <option key={`csdn-activity-${item.id ?? item.title}`} value={item.title} />
                      ))}
                    </datalist>
                  ) : null}
                </Field>
                <Field
                  label={pt.csdnTopicLabel}
                  hint={csdnCreativeAvailable ? pt.csdnTopicHint : pt.csdnCreativeUnavailableHint}
                >
                  <Input
                    list="csdn-topic-options"
                    value={csdnTopic}
                    disabled={!csdnCreativeAvailable}
                    onChange={(event) => {
                      const value = event.target.value;
                      onChange({
                        platform_settings: {
                          ...settings,
                          csdn_topic: value,
                          ...(value.trim() ? { csdn_activity: "" } : {}),
                        },
                      });
                    }}
                    placeholder={pt.csdnTopicPlaceholder}
                    maxLength={100}
                    className={INPUT_CLASS}
                  />
                  {csdnTopicOptions.length ? (
                    <datalist id="csdn-topic-options">
                      {csdnTopicOptions.map((item) => (
                        <option key={`csdn-topic-${item.id ?? item.title}`} value={item.title} />
                      ))}
                    </datalist>
                  ) : null}
                </Field>
                {state.article_type !== "original" ? (
                  <div className="md:col-span-2">
                    <ToggleOption
                      label={pt.csdnSourceAuthorizedLabel}
                      hint={pt.csdnSourceAuthorizedHint}
                      checked={Boolean(settings.csdn_source_authorized)}
                      onCheckedChange={(value) =>
                        updateSetting("csdn_source_authorized", value)
                      }
                    />
                  </div>
                ) : null}
                <div className="grid gap-4 md:col-span-2 md:grid-cols-2">
                  <ToggleOption
                    label={pt.csdnMultiPlatformLabel}
                    hint={pt.csdnMultiPlatformHint}
                    checked={Boolean(settings.csdn_multi_platform)}
                    onCheckedChange={(value) =>
                      updateSetting("csdn_multi_platform", value)
                    }
                  />
                  <ToggleOption
                    label={pt.csdnGitcodeBackupLabel}
                    hint={pt.csdnGitcodeBackupHint}
                    checked={Boolean(settings.csdn_gitcode_backup)}
                    onCheckedChange={(value) =>
                      updateSetting("csdn_gitcode_backup", value)
                    }
                  />
                  <ToggleOption
                    label={pt.csdnFastDraftLabel}
                    hint={pt.csdnFastDraftHint}
                    checked={Boolean(settings.csdn_fast_draft)}
                    onCheckedChange={(value) =>
                      updateSetting("csdn_fast_draft", value)
                    }
                  />
                </div>
                <div className="md:col-span-2">
                  <Field label={pt.accountAliasLabel} hint={pt.accountAliasHint}>
                    <Input
                      value={String(settings.account_alias ?? "")}
                      placeholder="work"
                      maxLength={40}
                      onChange={(event) => updateSetting("account_alias", event.target.value)}
                    />
                  </Field>
                </div>
              </div>
            </div>
          ) : null}

          {isJuejin ? (
            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">
                {pt.juejinOptions}
              </h3>
              <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                {pt.juejinOptionsHint}
              </p>
              <div className="mt-5 grid max-w-2xl gap-4">
                <Field label={pt.juejinTopicLabel} hint={pt.juejinTopicHint}>
                  <Input
                    value={juejinTopic}
                    onChange={(event) => updateSetting("juejin_topic", event.target.value)}
                    placeholder={pt.juejinTopicPlaceholder}
                    maxLength={60}
                    className={INPUT_CLASS}
                  />
                </Field>
                <Field label={pt.accountAliasLabel} hint={pt.accountAliasHint}>
                  <Input
                    value={String(settings.account_alias ?? "")}
                    placeholder="work"
                    maxLength={40}
                    onChange={(event) => updateSetting("account_alias", event.target.value)}
                  />
                </Field>
              </div>
            </div>
          ) : null}

          {isMetaweblog ? (
            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">
                {pt.metaweblogOptions}
              </h3>
              <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
                {pt.metaweblogOptionsHint}
              </p>
              <div className="mt-5 grid gap-5 md:grid-cols-2">
                <Field label={pt.metaweblogStatusLabel} hint={pt.metaweblogStatusHint}>
                  <select
                    className={SELECT_CLASS}
                    value={metaweblogStatus}
                    onChange={(event) => {
                      const value = event.target.value;
                      onChange({
                        platform_settings: {
                          ...settings,
                          metaweblog_post_status: value,
                        },
                        access: value === "draft" ? "private" : "public",
                      });
                    }}
                  >
                    <option value="publish">{pt.metaweblogStatusPublish}</option>
                    <option value="draft">{pt.metaweblogStatusDraft}</option>
                  </select>
                </Field>
                <Field label={pt.publishAtLabel} hint={pt.publishAtHint}>
                  <div className="flex min-w-0 flex-col gap-2.5 sm:flex-row">
                    <Input
                      type="datetime-local"
                      value={publishAtValue}
                      onChange={(event) =>
                        onChange({ publish_at: fromLocalDateTimeInput(event.target.value) })
                      }
                      className={`${INPUT_CLASS} w-full min-w-0 flex-1`}
                    />
                    {state.publish_at ? (
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => onChange({ publish_at: null })}
                        className="h-12 w-full shrink-0 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[14px] shadow-none sm:w-auto"
                      >
                        {pt.publishAtClear}
                      </Button>
                    ) : null}
                  </div>
                </Field>
              </div>
            </div>
          ) : null}

          <div className="flex items-start justify-between gap-5 rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] p-6">
            <div>
              <p className="text-[17px] font-semibold text-[var(--harbor-ink)]">{pt.strictLabel}</p>
              <p className="mt-1.5 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">{pt.strictHint}</p>
            </div>
            <Switch checked={strict} onCheckedChange={onStrictChange} aria-label={pt.strictLabel} />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--harbor-border-soft)] pt-6">
            <Button
              type="button"
              variant="ghost"
              onClick={onDelete}
              disabled={busy}
              className="h-11 rounded-full px-4 text-[15px] text-destructive hover:bg-destructive/5 hover:text-destructive"
            >
              <Trash2 className="size-4" />
              {deleting ? pt.deleting : pt.delete}
            </Button>
            <div className="flex items-center gap-3">
              <Button
                type="button"
                variant="outline"
                onClick={() => setStep("content")}
                className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none"
              >
                ← {pt.editorStepContent}
              </Button>
              <Button
                type="button"
                onClick={() => setStep("publish")}
                className="h-11 rounded-full bg-[var(--harbor-cta)] px-6 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
              >
                {pt.editorStepPublish} →
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {step === "publish" ? (
        <div className="space-y-5 px-5 py-7 md:px-8">
          <PublishingFlow hasDraft preflight={preflight} latestPublication={latestPublication} />

          {publishError ? (
            <Alert variant="destructive" className="rounded-[18px] p-5">
              <AlertDescription className="text-[15px] leading-7 break-words">{publishError}</AlertDescription>
            </Alert>
          ) : null}

          {preflight ? (
            preflight.ok ? (
              <Alert className="rounded-[18px] border-[var(--harbor-accent)]/30 bg-[var(--harbor-accent-soft)] p-5">
                <AlertDescription className="space-y-2 text-[15px] leading-7 text-[var(--harbor-accent-strong)]">
                  <p className="text-[17px] font-medium">{pt.preflightPassed}</p>
                  {preflight.warnings.length > 0 ? (
                    <div>
                      <p className="font-medium">{pt.preflightWarnings}</p>
                      <ul className="list-disc space-y-1 pl-5">
                        {preflight.warnings.map((item) => <li key={item}>{item}</li>)}
                      </ul>
                    </div>
                  ) : null}
                </AlertDescription>
              </Alert>
            ) : (
              <Alert variant="destructive" className="rounded-[18px] p-5">
                <AlertDescription className="space-y-2 text-[15px] leading-7">
                  <p className="text-[17px] font-medium">{pt.preflightFailedTitle}</p>
                  <ul className="list-disc space-y-1 pl-5">
                    {preflight.errors.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                  {preflight.warnings.length > 0 ? (
                    <div className="pt-1">
                      <p className="font-medium">{pt.preflightWarnings}</p>
                      <ul className="list-disc space-y-1 pl-5">
                        {preflight.warnings.map((item) => <li key={item}>{item}</li>)}
                      </ul>
                    </div>
                  ) : null}
                </AlertDescription>
              </Alert>
            )
          ) : null}

          <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
            <p className="text-[15px] text-[var(--harbor-muted-fg)]">
              {pt.publishSummary}
            </p>
            <p className="mt-2 line-clamp-2 text-[19px] leading-8 font-medium text-[var(--harbor-ink)]">
              {state.title || pt.untitled}
            </p>
            <p className="mt-1 text-[15px] text-[var(--harbor-muted-fg)]">
              {platformName} · {splitList(state.tagsText).length} tags · {splitList(state.categoriesText).length} categories
            </p>
            {settingsSummary.length > 0 ? (
              <div className="mt-4 flex flex-wrap gap-2">
                {settingsSummary.map((item) => (
                  <span
                    key={item}
                    className="rounded-full border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-3 py-1.5 text-[13px] leading-5 text-[var(--harbor-text-soft)]"
                  >
                    {item}
                  </span>
                ))}
              </div>
            ) : null}
            <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
              <Button
                type="button"
                variant="outline"
                onClick={() => setStep("settings")}
                className="h-12 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none"
              >
                ← {pt.editorStepSettings}
              </Button>
              <div className="flex flex-col gap-3 sm:flex-row">
                <Button
                  type="button"
                  variant="outline"
                  onClick={onPreflight}
                  disabled={busy || checkingPreflight}
                  className="h-12 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-6 text-[16px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                >
                  <ShieldCheck className="size-[18px]" />
                  {checkingPreflight ? pt.checkingPreflight : pt.preflight}
                </Button>
                <Button
                  type="button"
                  onClick={onPublish}
                  disabled={busy}
                  className="h-12 rounded-full bg-[var(--harbor-cta)] px-8 text-[16px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
                >
                  <Send className="size-[18px]" />
                  {publishing ? pt.publishing : pt.publish}
                </Button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      <PublishingAiWritingDialog
        open={aiOpen}
        onOpenChange={setAiOpen}
        platform={state.platform}
        platformName={platformName}
        title={state.title}
        summary={state.summary}
        contentMd={state.content_md}
        tags={splitList(state.tagsText)}
        onOpenDraft={onOpenDraft}
        onApply={(patch) => {
          const next: Partial<DraftEditorState> = {};
          if (patch.title !== undefined) next.title = patch.title;
          if (patch.summary !== undefined) next.summary = patch.summary;
          if (patch.content_md !== undefined) next.content_md = patch.content_md;
          if (patch.tags !== undefined) next.tagsText = patch.tags.join(", ");
          if (Object.keys(next).length > 0) onChange(next);
        }}
      />
    </section>
  );
}
