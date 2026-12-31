"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { useI18n } from "@/core/i18n/hooks";
import type { PlatformOptionItem, PublishingPlatformSettings } from "@/core/publishing/types";

import { Field, INPUT_CLASS, SELECT_CLASS, ToggleOption } from "./draft-editor-fields";
import { fromLocalDateTimeInput, type DraftEditorState } from "./draft-editor-model";

type PublishingLabels = ReturnType<typeof useI18n>["t"]["publishing"];

export function PublishingPlatformSettings({
  state,
  settings,
  pt,
  onChange,
  updateSetting,
  isCNBlogs,
  isCSDN,
  isJuejin,
  isMetaweblog,
  csdnPublishMode,
  csdnDeclaration,
  csdnTemplate,
  csdnActivity,
  csdnTopic,
  csdnCreativeAvailable,
  csdnActivityOptions,
  csdnTopicOptions,
  availableTemplateIds,
  juejinTopic,
  metaweblogStatus,
  publishAtValue,
}: {
  state: DraftEditorState;
  settings: PublishingPlatformSettings;
  pt: PublishingLabels;
  onChange: (patch: Partial<DraftEditorState>) => void;
  updateSetting: (key: keyof PublishingPlatformSettings, value: string | boolean) => void;
  isCNBlogs: boolean;
  isCSDN: boolean;
  isJuejin: boolean;
  isMetaweblog: boolean;
  csdnPublishMode: string;
  csdnDeclaration: string;
  csdnTemplate: string;
  csdnActivity: string;
  csdnTopic: string;
  csdnCreativeAvailable: boolean;
  csdnActivityOptions: PlatformOptionItem[];
  csdnTopicOptions: PlatformOptionItem[];
  availableTemplateIds: Set<string>;
  juejinTopic: string;
  metaweblogStatus: string;
  publishAtValue: string;
}) {
  return (
    <>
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

    </>
  );
}
