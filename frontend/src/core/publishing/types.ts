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
  csdn_publish_mode?: "publish" | "draft" | "scheduled";
  csdn_activity?: string;
  csdn_topic?: string;
  juejin_topic?: string;
  metaweblog_post_status?: string;
}

export interface PublishingPlatform {
  id: string;
  name: string;
  description: string;
  capabilities: string[];
  default_post_type: DraftType;
  account_mode: string;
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
  created_at: string;
  published_at: string | null;
  verified_at: string | null;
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


export interface PublishingDraftVersionSummary {
  revision: number;
  title: string;
  type: DraftType;
  chars: number;
  updated_at: string;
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
