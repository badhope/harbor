export type DraftType = "article" | "post";
export type DraftArticleType = "original" | "repost" | "translated";
export type DraftAccess = "public" | "login" | "private" | "vip";

export interface PublishingPlatformSettings {
  cnblogs_draft?: boolean;
  csdn_declaration?: string;
  csdn_template?: string;
  csdn_source_authorized?: boolean;
  csdn_multi_platform?: boolean;
  csdn_gitcode_backup?: boolean;
  csdn_fast_draft?: boolean;
  csdn_publish_mode?: "publish" | "draft" | "scheduled";
  csdn_activity?: string;
  csdn_topic?: string;
  juejin_topic?: string;
  metaweblog_post_status?: string;
  account_alias?: string;
}

export interface PublishingPlatform {
  id: string;
  name: string;
  description: string;
  capabilities: string[];
  capability_map?: Record<string, boolean>;
  tool_groups?: string[];
  default_post_type: DraftType;
  account_mode: string;
  content_policy?: Record<string, unknown>;
}

export interface PublishingAccount {
  platform: string;
  name: string;
  authenticated: boolean;
  configured: boolean;
  display_name: string;
  alias: string;
  blog_title: string;
  blog_url: string;
  endpoint?: string;
  username?: string;
  checked_at: string;
  error: string | null;
  paused?: boolean;
  paused_until?: string | null;
  pause_reason?: string;
  identity_mismatch?: boolean;
  structure_status?: "stable" | "changed" | "unknown";
  structure_changed?: boolean;
  structure_warning?: string;
  health_status?: string;
}

export interface PublishingDraftFields {
  platform: string;
  title: string;
  content_md: string;
  summary: string;
  slug: string;
  tags: string[];
  collections: string[];
  categories: string[];
  site_category: string;
  featured_image: string;
  type: DraftType;
  article_type: DraftArticleType;
  source_url: string;
  password: string;
  is_aigc: boolean;
  access: DraftAccess;
  display_on_home: boolean;
  allow_comments: boolean;
  rss: boolean;
  pinned: boolean;
  in_site_candidate: boolean;
  in_site_home: boolean;
  publish_at: string | null;
  platform_settings: PublishingPlatformSettings;
}

export interface PublishingDraft extends PublishingDraftFields {
  id: string;
  revision: number;
  created_at: string;
  updated_at: string;
}

export interface PublishingDraftSummary {
  id: string;
  platform: string;
  title: string;
  summary: string;
  type: DraftType;
  tags: string[];
  revision: number;
  created_at: string;
  updated_at: string;
}

export type PublicationStatus =
  | "verified"
  | "published"
  | "verification_failed"
  | "failed";

export interface PublishingDraftInput {
  platform?: string;
  title?: string;
  content_md?: string;
  summary?: string;
  slug?: string;
  tags?: string[];
  collections?: string[];
  categories?: string[];
  site_category?: string;
  featured_image?: string;
  type?: DraftType;
  article_type?: DraftArticleType;
  source_url?: string;
  password?: string;
  is_aigc?: boolean;
  access?: DraftAccess;
  display_on_home?: boolean;
  allow_comments?: boolean;
  rss?: boolean;
  pinned?: boolean;
  in_site_candidate?: boolean;
  in_site_home?: boolean;
  publish_at?: string | null;
  platform_settings?: PublishingPlatformSettings;
}

export interface Publication {
  id: string;
  draft_id: string;
  draft_title: string;
  platform: string;
  platform_name: string;
  title: string;
  post_id: string | null;
  post_type: DraftType;
  url: string;
  edit_url: string;
  status: PublicationStatus;
  draft: boolean;
  published: boolean;
  fields: Record<string, unknown>;
  uploaded_images: unknown[];
  warnings: string[];
  verification: Record<string, unknown> | null;
  error: string | null;
  error_kind?: string | null;
  error_label?: string | null;
  error_hint?: string | null;
  error_retryable?: boolean;
  status_stage?: string;
  error_history?: Array<{
    at: string;
    status: string;
    error: string;
    error_kind: string;
  }>;
  created_at: string;
  published_at: string | null;
  verified_at: string | null;
}

export interface PublishingPublicationPage {
  publications: Publication[];
  total: number;
  limit: number;
  offset: number;
}

export const EMPTY_DRAFT_FIELDS: PublishingDraftFields = {
  platform: "cnblogs",
  title: "",
  content_md: "",
  summary: "",
  slug: "",
  tags: [],
  collections: [],
  categories: [],
  site_category: "",
  featured_image: "",
  type: "article",
  article_type: "original",
  source_url: "",
  password: "",
  is_aigc: true,
  access: "public",
  display_on_home: true,
  allow_comments: true,
  rss: true,
  pinned: false,
  in_site_candidate: false,
  in_site_home: false,
  publish_at: null,
  platform_settings: {},
};

export interface PlatformOptionItem {
  id: number | string | null;
  title: string;
  path: string;
  parent_id: number | string | null;
  is_leaf: boolean;
}

export interface PlatformOptions {
  collections: PlatformOptionItem[];
  article_categories: PlatformOptionItem[];
  post_categories: PlatformOptionItem[];
  site_categories: PlatformOptionItem[];
  extras?: Record<string, PlatformOptionItem[]>;
}


export interface PublishingTemplate {
  id: string;
  name: string;
  description: string;
  platform: string;
  type: DraftType;
  title: string;
  summary: string;
  content_md: string;
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface PublishingTemplateInput {
  name: string;
  description?: string;
  platform?: string;
  type?: DraftType;
  title?: string;
  summary?: string;
  content_md?: string;
  tags?: string[];
}

export interface PublishingCoverInput {
  title: string;
  subtitle?: string;
  platform: "cnblogs" | "csdn" | "juejin";
}

export interface PublishingTopic {
  id: string;
  title_hint: string;
  keywords: string[];
  brief: string;
}

export interface PublishingTopics {
  kinds: Record<string, PublishingTopic[]>;
  kind_labels: Record<string, string>;
  platform_kinds: Record<string, string[]>;
}

export interface PublishingDraftVersionSummary {
  revision: number;
  title: string;
  type: DraftType;
  chars: number;
  updated_at: string;
}


export interface PublishingRemoteDraft {
  id: string;
  title: string;
  status: string;
  url: string;
  updated_at: string;
}

export interface PublishingDraftBatchEntry {
  draft_id: string;
  platform: string;
  title: string;
  action: string;
  ok: boolean;
  status: string;
  error: string | null;
  warnings: string[];
  post_id: string | null;
  url: string;
  publication_id: string | null;
}

export interface PublishingDraftBatchResult {
  action: string;
  success: number;
  failed: number;
  entries: PublishingDraftBatchEntry[];
}

export interface PublishingPreflight {
  ok: boolean;
  errors: string[];
  warnings: string[];
  error: string | null;
}

export type PublishingAssistAction = "draft" | "polish" | "metadata";

export interface PublishingAssistInput {
  action: PublishingAssistAction;
  instructions: string;
  platform: string;
  title: string;
  summary: string;
  content_md: string;
  tags: string[];
  model?: string | null;
}

export interface PublishingAssistResult {
  action: PublishingAssistAction;
  model: string;
  model_label: string;
  title?: string | null;
  summary?: string | null;
  content_md?: string | null;
  tags?: string[] | null;
  warnings: string[];
  attempts: number;
}

export type PublishingAssistBatchStatus = "running" | "completed" | "partial" | "failed";
export type PublishingAssistBatchItemStatus = "pending" | "running" | "completed" | "failed";

export interface PublishingAssistBatchItem {
  index: number;
  topic: string;
  status: PublishingAssistBatchItemStatus;
  draft_id?: string | null;
  title?: string;
  error?: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface PublishingAssistBatch {
  id: string;
  status: PublishingAssistBatchStatus;
  platform: string;
  instructions: string;
  topics: string[];
  items: PublishingAssistBatchItem[];
  generated_draft_ids: string[];
  created_at: string;
  updated_at: string;
  error?: string;
}

export interface PublishingAssistBatchInput {
  platform: string;
  instructions: string;
  topics: string[];
}

export type PublishingAssistStreamEvent =
  | {
      type: "attempt";
      attempt: number;
      model: string;
      model_label: string;
    }
  | { type: "delta"; text: string }
  | { type: "done"; result: PublishingAssistResult }
  | { type: "error"; message: string; status?: number };

export interface PublishingAssistUsageCounters {
  requests: number;
  succeeded: number;
  failed: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface PublishingAssistDailyUsage extends PublishingAssistUsageCounters {
  date: string;
}

export interface PublishingAssistModelUsage extends PublishingAssistUsageCounters {
  model: string;
  model_label: string;
}

export interface PublishingAssistRecentUsage {
  id: string;
  created_at: string;
  date: string;
  action: PublishingAssistAction;
  platform: string;
  model: string;
  model_label: string;
  success: boolean;
  attempts: number;
  duration_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  failed_models: string[];
  error: string;
}

export interface PublishingAssistUsage {
  today: PublishingAssistDailyUsage;
  totals: PublishingAssistUsageCounters;
  daily: PublishingAssistDailyUsage[];
  models: PublishingAssistModelUsage[];
  recent: PublishingAssistRecentUsage[];
}

export interface PublishingMedia {
  id: string;
  platform: string;
  platform_name: string;
  url: string;
  image_id: string | number | null;
  width: number | null;
  height: number | null;
  bytes: number;
  name: string;
  mime: string;
  original_name: string;
  folder?: string;
  favorite?: boolean;
  created_at: string;
}


export interface PublishingProfile {
  voice: string;
  taboos: string[];
  signature_tags: string[];
  extra_rules: string;
  updated_at?: string | null;
}

export interface PublishingProfileInput {
  voice: string;
  taboos: string[];
  signature_tags: string[];
  extra_rules: string;
}

export interface PlatformCredentialsInput {
  endpoint: string;
  username: string;
  password: string;
}

export interface PublishingOperationsConcept {
  keyword: string;
  count: number;
  median_views: number | null;
}

export interface PublishingOperationsWindow {
  count: number;
  views: number;
  median_views: number | null;
  mature_median_views?: number | null;
}

export interface PublishingOperationsArticle {
  id: string;
  title: string;
  url: string;
  published_at: string | null;
  views: number;
  likes: number;
  comments: number;
  collects: number;
  displays: number | null;
}

export interface PublishingOperationsPlatform {
  platform: string;
  label: string;
  total_articles: number;
  last_7d: PublishingOperationsWindow | null;
  previous_7d: PublishingOperationsWindow | null;
  last_30d_mature_median: number | null;
  recent_vs_baseline_pct: number | null;
  suggested_daily: number | null;
  frequency_reason: string;
  top_concepts: PublishingOperationsConcept[];
  bottom_concepts: PublishingOperationsConcept[];
  top_articles: PublishingOperationsArticle[];
  low_articles: PublishingOperationsArticle[];
  error: string | null;
}

export interface PublishingOperationsRewrite {
  platform: string;
  platform_label: string;
  id: string;
  old_title: string;
  new_title: string;
  fields: string[];
  verified: boolean;
}

export interface PublishingOperationsAnalytics {
  date: string | null;
  generated_at: string | null;
  guidance: string;
  platforms: PublishingOperationsPlatform[];
  rewrites: PublishingOperationsRewrite[];
}

export interface PublishingOperationsAction {
  name: string;
  status: string;
  count: number | null;
}

export interface PublishingOperationsEngagementPlatform {
  platform: string;
  label: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  actions: PublishingOperationsAction[];
  errors: string[];
}

export interface PublishingOperationsEngagement {
  date: string;
  platforms: PublishingOperationsEngagementPlatform[];
}

export interface PublishingOperationsRun {
  date: string;
  platform: string;
  platform_label: string;
  kind: string;
  kind_label: string;
  status: string;
  title: string;
  url: string;
  draft_id: string | null;
  publication_id: string | null;
  post_id: string | null;
  warnings: string[];
  error: string | null;
  updated_at: string | null;
}

export interface PublishingOperationsScheduledTask {
  id: string;
  title: string;
  role: "daily" | "engage" | "weekly" | "resource" | "other";
  role_label: string;
  platform: string | null;
  platform_label: string;
  cron: string | null;
  timezone: string;
  status: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_error: string | null;
  active_run_status: string | null;
}

export interface PublishingOperations {
  generated_at: string;
  analytics: PublishingOperationsAnalytics | null;
  engagement: PublishingOperationsEngagement | null;
  automation: {
    latest_date: string | null;
    recent_runs: PublishingOperationsRun[];
  };
  resources: {
    date: string;
    title: string;
    description: string;
    tags: string[];
    category: string;
    zip_bytes: number | null;
    status: string;
    verified: string | null;
    manage_url: string | null;
  } | null;
  upcoming: Array<{
    kind: "draft" | "publication";
    id: string;
    draft_id: string;
    title: string;
    platform: string;
    platform_label: string;
    publish_at: string;
    status: string;
    url: string;
  }>;
  scheduled_tasks: PublishingOperationsScheduledTask[];
  system_status?: {
    publications_total?: number;
    published_verified?: number;
    pending_review?: number;
    failed_publications?: number;
    scheduled_tasks_total?: number;
    failed_tasks?: number;
    paused_accounts?: number;
    last_run_at?: string | null;
  };
  error_stats?: {
    total: number;
    by_kind: Array<{ code: string; label: string; hint: string; count: number }>;
    recent: Array<{
      id: string;
      title: string;
      platform: string;
      platform_name: string;
      status: string;
      error: string;
      error_kind: string;
      error_label: string;
      created_at: string;
    }>;
  };
}



export interface PublishingInboxItem {
  id: string;
  platform: string;
  platform_label: string;
  kind: "interaction" | "notice" | "digest";
  title: string;
  content: string;
  url: string;
  status: "unread" | "read" | "handled";
  reply_text: string;
  replied_at: string | null;
  received_at: string;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface PublishingDistributionEntry {
  draft_id: string;
  platform: string;
  platform_label: string;
  title: string;
  is_root: boolean;
  status: string;
  publication_url: string;
  publication_id: string | null;
  error?: string | null;
  error_kind?: string | null;
  error_label?: string | null;
  error_hint?: string | null;
  review_status?: string;
  created_at: string | null;
}

export interface PublishingDistributionCompareEntry {
  draft_id: string;
  platform: string;
  platform_label: string;
  is_root: boolean;
  diff_fields: string[];
}

export interface PublishingDistributionCompare {
  root_draft_id: string;
  entries: PublishingDistributionCompareEntry[];
}

export interface PublishingDistribution {
  root_draft_id: string;
  entries: PublishingDistributionEntry[];
}

export interface PublishingDistributionPublishEntry {
  draft_id: string;
  platform: string;
  platform_label: string;
  title: string;
  action: "published" | "skipped" | "failed";
  status: string;
  ok: boolean;
  publication_id: string | null;
  url: string;
  error: string | null;
  error_kind: string | null;
}

export interface PublishingDistributionPublishResult {
  ok: boolean;
  root_draft_id: string;
  published: number;
  skipped: number;
  failed: number;
  entries: PublishingDistributionPublishEntry[];
}

export interface PublishingCalendarEvent {
  date: string;
  kind: "draft" | "publication" | "automation";
  id: string;
  title: string;
  platform: string;
  platform_label: string;
  status: string;
  url: string;
  error_kind: string | null;
}

export interface PublishingCalendar {
  month: string;
  events: PublishingCalendarEvent[];
}

export interface PublishingTitleVariant {
  id: string;
  title: string;
  note: string;
  created_at: string;
}

export interface PublishingTitleVariants {
  draft_id: string;
  current_title: string;
  variants: PublishingTitleVariant[];
}

export interface PublishingReviewEntry {
  id: string;
  decision: "submitted" | "approved" | "changes_requested";
  note: string;
  created_at: string;
}

export interface PublishingReview {
  draft_id: string;
  status: "none" | "submitted" | "approved" | "changes_requested";
  entries: PublishingReviewEntry[];
}

export interface PublishingWebhook {
  enabled: boolean;
  url: string;
}
