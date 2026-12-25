"use client";

import {
  Check,
  History,
  Images,
  Save,
  Send,
  ShieldCheck,
  Sprout,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/core/i18n/hooks";
import type {
  DraftAccess,
  DraftType,
  PlatformOptions,
  Publication,
  PublishingDraft,
  PublishingDraftInput,
  PublishingPlatform,
  PublishingPreflight,
} from "@/core/publishing/types";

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
    is_aigc: state.is_aigc,
    access: state.access,
    display_on_home: state.display_on_home,
    allow_comments: state.allow_comments,
    rss: state.rss,
    pinned: state.pinned,
    in_site_candidate: state.in_site_candidate,
    in_site_home: state.in_site_home,
    publish_at: state.publish_at,
  };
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
    <label className="block space-y-2.5">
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
  onStrictChange,
  onLoadOptions,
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
  onStrictChange: (value: boolean) => void;
  onLoadOptions: () => void;
}) {
  const { t } = useI18n();
  const pt = t.publishing;
  const [step, setStep] = useState<EditorStep>("content");

  useEffect(() => {
    setStep("content");
  }, [state?.id]);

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
  const hasAccess = !isJuejin;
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

  const steps: Array<{ id: EditorStep; label: string; hint: string }> = [
    { id: "content", label: pt.editorStepContent, hint: pt.editorStepContentHint },
    { id: "settings", label: pt.editorStepSettings, hint: pt.editorStepSettingsHint },
    { id: "publish", label: pt.editorStepPublish, hint: pt.editorStepPublishHint },
  ];

  return (
    <section className="min-w-0 overflow-hidden rounded-[28px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] shadow-[0_24px_60px_-48px_var(--harbor-shadow)]">
      <div className="border-b border-[var(--harbor-border-soft)] px-5 py-6 md:px-8">
        <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between md:gap-5">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2.5">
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
              ) : null}
              {updatedAt ? (
                <span className="text-[14px] text-[var(--harbor-muted-fg)]">
                  {new Date(updatedAt).toLocaleString()}
                </span>
              ) : null}
            </div>
            <h2 className="mt-3 line-clamp-2 font-landing-serif text-[28px] leading-[1.25] font-medium text-[var(--harbor-ink)] md:text-[34px]">
              {state.title || pt.untitled}
            </h2>
          </div>

          <div className="flex w-full shrink-0 items-center gap-2.5 md:w-auto">
            <Button
              type="button"
              variant="outline"
              onClick={onSave}
              disabled={busy || !dirty}
              className="h-12 flex-1 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none hover:bg-[var(--harbor-accent-soft)] md:flex-none"
            >
              <Save className="size-4" />
              {saving ? pt.saving : pt.save}
            </Button>
            <Button
              type="button"
              onClick={onPublish}
              disabled={busy}
              className="h-12 flex-1 rounded-full bg-[var(--harbor-cta)] px-6 text-[15px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)] md:flex-none"
            >
              <Send className="size-4" />
              {publishing ? pt.publishing : pt.publish}
            </Button>
          </div>
        </div>

        <div className="mt-7 grid grid-cols-3 gap-2 rounded-[22px] bg-[var(--harbor-surface)] p-1.5">
          {steps.map((item, index) => {
            const active = step === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setStep(item.id)}
                className={
                  active
                    ? "flex items-center justify-center gap-2 rounded-[18px] bg-[var(--harbor-panel)] px-2 py-3 text-[14px] font-semibold text-[var(--harbor-ink)] shadow-sm sm:px-3 sm:text-[15px] md:text-[16px]"
                    : "flex items-center justify-center gap-2 rounded-[18px] px-2 py-3 text-[14px] text-[var(--harbor-muted-fg)] transition-colors hover:text-[var(--harbor-ink)] sm:px-3 sm:text-[15px] md:text-[16px]"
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
        <p className="mt-3 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
          {steps.find((item) => item.id === step)?.hint}
        </p>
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
                {hasAccess ? (
                  <Field label={pt.accessLabel}>
                    <select
                      className={SELECT_CLASS}
                      value={state.access}
                      onChange={(event) => onChange({ access: event.target.value as DraftAccess })}
                    >
                      <option value="public">{pt.accessPublic}</option>
                      {!isCSDN ? <option value="login">{pt.accessLogin}</option> : null}
                      <option value="private">{pt.accessPrivate}</option>
                    </select>
                  </Field>
                ) : (
                  <p className="rounded-[14px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] px-4 py-3.5 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                    {pt.juejinAccessNote}
                  </p>
                )}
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
                  onClick={onLoadOptions}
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
                {hasCollections ? (
                  <Field label={pt.fieldCollections}>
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
                  <Input
                    list="publishing-categories"
                    value={state.categoriesText}
                    onChange={(event) => onChange({ categoriesText: event.target.value })}
                    placeholder={categoriesPlaceholder}
                    className={INPUT_CLASS}
                  />
                  {categoryOptions.length ? (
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
                  <Field label={pt.fieldFeaturedImage} hint={coverHint}>
                    <Input
                      value={state.featured_image}
                      onChange={(event) => onChange({ featured_image: event.target.value })}
                      placeholder={coverPlaceholder}
                      className={INPUT_CLASS}
                    />
                  </Field>
                ) : null}
              </div>
            </div>
          </div>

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
        <div className="space-y-6 px-5 py-7 md:px-8">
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

          <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
            <div className="rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-surface)]/70 p-6">
              <h3 className="text-[19px] font-semibold text-[var(--harbor-ink)]">{pt.publishSummary}</h3>
              <div className="mt-5 flex gap-5">
                {state.featured_image ? (
                  <img
                    src={state.featured_image}
                    alt=""
                    onError={(event) => {
                      event.currentTarget.style.display = "none";
                    }}
                    className="hidden h-24 w-40 shrink-0 rounded-[14px] border border-[var(--harbor-border-soft)] object-cover sm:block"
                  />
                ) : null}
                <div className="min-w-0 space-y-2">
                  <p className="text-[17px] leading-7 font-medium text-[var(--harbor-ink)]">
                    {state.title || pt.untitled}
                  </p>
                  <p className="line-clamp-3 text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                    {state.summary || state.content_md.slice(0, 160)}
                  </p>
                  <div className="flex flex-wrap gap-2 pt-1">
                    <span className="rounded-full bg-[var(--harbor-accent-soft)] px-3 py-1 text-[13px] text-[var(--harbor-accent-strong)]">{platformName}</span>
                    <span className="rounded-full bg-[var(--harbor-panel)] px-3 py-1 text-[13px] text-[var(--harbor-muted-fg)]">{splitList(state.tagsText).length} tags</span>
                    <span className="rounded-full bg-[var(--harbor-panel)] px-3 py-1 text-[13px] text-[var(--harbor-muted-fg)]">{splitList(state.categoriesText).length} categories</span>
                  </div>
                </div>
              </div>
            </div>

            <div className="flex flex-col justify-between gap-4 rounded-[22px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] p-6">
              <div>
                <p className="text-[15px] leading-7 text-[var(--harbor-muted-fg)]">
                  {pt.editorStepPublishHint}
                </p>
              </div>
              <div className="space-y-3">
                <Button
                  type="button"
                  variant="outline"
                  onClick={onPreflight}
                  disabled={busy || checkingPreflight}
                  className="h-12 w-full rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] text-[16px] shadow-none hover:bg-[var(--harbor-accent-soft)]"
                >
                  <ShieldCheck className="size-[18px]" />
                  {checkingPreflight ? pt.checkingPreflight : pt.preflight}
                </Button>
                <Button
                  type="button"
                  onClick={onPublish}
                  disabled={busy}
                  className="h-12 w-full rounded-full bg-[var(--harbor-cta)] text-[16px] text-[var(--harbor-cta-fg)] shadow-none hover:bg-[var(--harbor-cta-hover)]"
                >
                  <Send className="size-[18px]" />
                  {publishing ? pt.publishing : pt.publish}
                </Button>
              </div>
            </div>
          </div>

          <div className="flex justify-start border-t border-[var(--harbor-border-soft)] pt-6">
            <Button
              type="button"
              variant="outline"
              onClick={() => setStep("settings")}
              className="h-11 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-5 text-[15px] shadow-none"
            >
              ← {pt.editorStepSettings}
            </Button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
