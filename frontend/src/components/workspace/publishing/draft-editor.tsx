"use client";

import { History, Images, Save, Send, ShieldCheck, Trash2 } from "lucide-react";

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
  PublishingDraft,
  PublishingDraftInput,
  PublishingPlatform,
  PublishingPreflight,
} from "@/core/publishing/types";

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
    <label className="block space-y-1.5">
      <span className="text-sm font-medium">{label}</span>
      {children}
      {hint ? (
        <span className="text-muted-foreground block text-xs">{hint}</span>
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
    <div className="flex items-center justify-between gap-3 py-1.5">
      <span className="text-sm">{label}</span>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-label={label}
      />
    </div>
  );
}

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

  if (!state) {
    return (
      <div className="bg-card flex min-h-[420px] flex-col items-center justify-center rounded-lg border border-dashed p-8 text-center">
        <p className="text-muted-foreground text-sm">{pt.editorEmpty}</p>
      </div>
    );
  }

  const busy = saving || publishing || deleting;
  const isPost = state.type === "post";
  const isCNBlogs = state.platform === "cnblogs";
  const platformName =
    platforms.find((item) => item.id === state.platform)?.name ??
    state.platform;

  return (
    <section className="bg-card min-w-0 rounded-lg border">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b p-4">
        <div className="min-w-0">
          <p className="text-muted-foreground text-xs">
            {platformName}
            {isCNBlogs
              ? ` · ${state.type === "post" ? pt.post : pt.article}`
              : ""}
            {revision ? ` · v${revision}` : ""}
            {updatedAt ? ` · ${new Date(updatedAt).toLocaleString()}` : ""}
          </p>
          <h2 className="mt-1 truncate text-lg font-semibold">
            {state.title || pt.untitled}
          </h2>
          {dirty ? (
            <p className="text-muted-foreground mt-1 text-xs">
              {pt.unsavedChanges}
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onDelete}
            disabled={busy}
          >
            <Trash2 className="size-4" />
            {deleting ? pt.deleting : pt.delete}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenHistory}
            disabled={busy}
          >
            <History className="size-4" />
            {pt.versionHistory}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenMedia}
            disabled={busy}
          >
            <Images className="size-4" />
            {pt.mediaLibrary}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onPreflight}
            disabled={busy || checkingPreflight}
          >
            <ShieldCheck className="size-4" />
            {checkingPreflight ? pt.checkingPreflight : pt.preflight}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onSave}
            disabled={busy || !dirty}
          >
            <Save className="size-4" />
            {saving ? pt.saving : pt.save}
          </Button>
          <Button type="button" size="sm" onClick={onPublish} disabled={busy}>
            <Send className="size-4" />
            {publishing ? pt.publishing : pt.publish}
          </Button>
        </div>
      </div>

      {publishError ? (
        <div className="px-4 pt-4">
          <Alert variant="destructive">
            <AlertDescription className="break-words">
              {publishError}
            </AlertDescription>
          </Alert>
        </div>
      ) : null}

      {preflight ? (
        <div className="px-4 pt-4">
          {preflight.ok ? (
            <Alert>
              <AlertDescription className="space-y-1">
                <p>{pt.preflightPassed}</p>
                {preflight.warnings.length > 0 ? (
                  <div>
                    <p className="font-medium">{pt.preflightWarnings}</p>
                    <ul className="list-disc pl-5 text-sm">
                      {preflight.warnings.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </AlertDescription>
            </Alert>
          ) : (
            <Alert variant="destructive">
              <AlertDescription className="space-y-1">
                <p className="font-medium">{pt.preflightFailedTitle}</p>
                <ul className="list-disc space-y-0.5 pl-5 text-sm">
                  {preflight.errors.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
                {preflight.warnings.length > 0 ? (
                  <div className="pt-1">
                    <p className="font-medium">{pt.preflightWarnings}</p>
                    <ul className="list-disc pl-5 text-sm">
                      {preflight.warnings.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </AlertDescription>
            </Alert>
          )}
        </div>
      ) : null}

      <div className="grid gap-5 p-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-4">
          <Field label={pt.fieldTitle}>
            <Input
              value={state.title}
              onChange={(event) => onChange({ title: event.target.value })}
              placeholder={pt.titlePlaceholder}
              maxLength={200}
            />
          </Field>
          <Field label={pt.fieldSummary}>
            <Textarea
              value={state.summary}
              onChange={(event) => onChange({ summary: event.target.value })}
              placeholder={pt.summaryPlaceholder}
              rows={2}
              maxLength={2000}
            />
          </Field>
          <Field label={pt.fieldSlug}>
            <Input
              value={state.slug}
              onChange={(event) => onChange({ slug: event.target.value })}
              placeholder={pt.slugPlaceholder}
              maxLength={150}
            />
          </Field>
          <Field label={pt.fieldContent} hint={pt.contentHint}>
            <Textarea
              value={state.content_md}
              onChange={(event) => onChange({ content_md: event.target.value })}
              placeholder={pt.contentPlaceholder}
              className="min-h-[360px] font-mono text-sm leading-6"
              spellCheck={false}
            />
          </Field>
        </div>

        <div className="space-y-5">
          <div>
            <h3 className="mb-2 text-sm font-medium">{pt.publishingOptions}</h3>
            <div className="space-y-3">
              <Field label={pt.platformLabel}>
                <select
                  className="bg-background h-9 w-full rounded-md border px-3 text-sm"
                  value={state.platform}
                  onChange={(event) =>
                    onChange({ platform: event.target.value })
                  }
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
                    className="bg-background h-9 w-full rounded-md border px-3 text-sm"
                    value={state.type}
                    onChange={(event) =>
                      onChange({ type: event.target.value as DraftType })
                    }
                  >
                    <option value="article">{pt.article}</option>
                    <option value="post">{pt.post}</option>
                  </select>
                </Field>
              ) : null}
              <Field label={pt.accessLabel}>
                <select
                  className="bg-background h-9 w-full rounded-md border px-3 text-sm"
                  value={state.access}
                  onChange={(event) =>
                    onChange({ access: event.target.value as DraftAccess })
                  }
                >
                  <option value="public">{pt.accessPublic}</option>
                  <option value="login">{pt.accessLogin}</option>
                  <option value="private">{pt.accessPrivate}</option>
                </select>
              </Field>
              {isCNBlogs ? (
                <>
                    <ToggleRow
                      label={pt.aigc}
                      checked={state.is_aigc}
                      onCheckedChange={(value) => onChange({ is_aigc: value })}
                    />
                    <ToggleRow
                      label={pt.displayOnHome}
                      checked={state.display_on_home}
                      onCheckedChange={(value) =>
                        onChange({ display_on_home: value })
                      }
                    />
                    <ToggleRow
                      label={pt.allowComments}
                      checked={state.allow_comments}
                      onCheckedChange={(value) => onChange({ allow_comments: value })}
                    />
                    <ToggleRow
                      label={pt.rss}
                      checked={state.rss}
                      onCheckedChange={(value) => onChange({ rss: value })}
                    />
                    <ToggleRow
                      label={pt.pinned}
                      checked={state.pinned}
                      onCheckedChange={(value) => onChange({ pinned: value })}
                    />
                    <ToggleRow
                      label={pt.inSiteCandidate}
                      checked={state.in_site_candidate}
                      onCheckedChange={(value) =>
                        onChange({ in_site_candidate: value })
                      }
                      disabled={!isPost}
                    />
                    <ToggleRow
                      label={pt.inSiteHome}
                      checked={state.in_site_home}
                      onCheckedChange={(value) => onChange({ in_site_home: value })}
                      disabled={!isPost}
                    />
                </>
              ) : null}
            </div>
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-sm font-medium">{pt.metadata}</h3>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onLoadOptions}
                disabled={loadingOptions}
              >
                {loadingOptions ? pt.loadingOptions : pt.loadOptions}
              </Button>
            </div>
            <div className="space-y-3">
              <Field label={pt.fieldTags}>
                <Input
                  value={state.tagsText}
                  onChange={(event) =>
                    onChange({ tagsText: event.target.value })
                  }
                  placeholder={pt.tagsPlaceholder}
                />
              </Field>
              {isCNBlogs ? (
                  <Field label={pt.fieldCollections}>
                    <Input
                      list="publishing-collections"
                      value={state.collectionsText}
                      onChange={(event) =>
                        onChange({ collectionsText: event.target.value })
                      }
                      placeholder={pt.collectionsPlaceholder}
                    />
                    {options?.collections.length ? (
                      <datalist id="publishing-collections">
                        {options.collections.map((item) => (
                          <option
                            key={`collection-${item.id ?? item.title}`}
                            value={item.title}
                          />
                        ))}
                      </datalist>
                    ) : null}
                  </Field>
              ) : null}
              <Field label={pt.fieldCategories}>
                <Input
                  list="publishing-categories"
                  value={state.categoriesText}
                  onChange={(event) =>
                    onChange({ categoriesText: event.target.value })
                  }
                  placeholder={pt.categoriesPlaceholder}
                />
                {options &&
                (isPost ? options.post_categories : options.article_categories)
                  .length ? (
                  <datalist id="publishing-categories">
                    {(isPost
                      ? options.post_categories
                      : options.article_categories
                    ).map((item) => (
                      <option
                        key={`category-${item.id ?? item.title}`}
                        value={item.title}
                      />
                    ))}
                  </datalist>
                ) : null}
              </Field>
              {isCNBlogs ? (
                <>
                    <Field label={pt.fieldSiteCategory}>
                      <Input
                        list="publishing-site-categories"
                        value={state.site_category}
                        onChange={(event) =>
                          onChange({ site_category: event.target.value })
                        }
                        placeholder={pt.siteCategoryPlaceholder}
                        disabled={!isPost}
                      />
                      {options?.site_categories.length ? (
                        <datalist id="publishing-site-categories">
                          {options.site_categories.map((item) => (
                            <option
                              key={`site-${item.id ?? item.title}`}
                              value={item.title}
                            />
                          ))}
                        </datalist>
                      ) : null}
                    </Field>
                    <Field label={pt.fieldFeaturedImage}>
                      <Input
                        value={state.featured_image}
                        onChange={(event) =>
                          onChange({ featured_image: event.target.value })
                        }
                        placeholder={pt.featuredImagePlaceholder}
                      />
                    </Field>
                </>
              ) : null}
            </div>
          </div>

          <div className="rounded-md border p-3">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-sm font-medium">{pt.strictLabel}</p>
                <p className="text-muted-foreground mt-1 text-xs">
                  {pt.strictHint}
                </p>
              </div>
              <Switch
                checked={strict}
                onCheckedChange={onStrictChange}
                aria-label={pt.strictLabel}
              />
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
