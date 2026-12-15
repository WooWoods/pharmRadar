import { z } from 'zod';

export const ApiErrorResponseSchema = z.object({
  error_code: z.string(),
  message: z.string(),
});
export type ApiErrorResponse = z.infer<typeof ApiErrorResponseSchema>;

export const HealthResponseSchema = z.object({
  status: z.string(),
  database: z.string(),
  environment: z.string(),
});
export type HealthResponse = z.infer<typeof HealthResponseSchema>;

export const ChatStatusResponseSchema = z.object({
  configured: z.boolean(),
  model: z.string(),
});
export type ChatStatusResponse = z.infer<typeof ChatStatusResponseSchema>;

export const TargetLinkOutSchema = z.object({
  id: z.number(),
  hgnc_symbol: z.string(),
  name: z.string().nullable().optional(),
  uniprot_accession: z.string().nullable().optional(),
  action_type: z.string().nullable().optional(),
  mechanism_of_action: z.string().nullable().optional(),
  is_primary: z.boolean(),
});
export type TargetLinkOut = z.infer<typeof TargetLinkOutSchema>;

export const DrugAliasOutSchema = z.object({
  alias: z.string(),
  alias_type: z.string(),
  source_name: z.string().nullable().optional(),
});
export type DrugAliasOut = z.infer<typeof DrugAliasOutSchema>;

export const DrugTrialLinkOutSchema = z.object({
  nct_id: z.string(),
  brief_title: z.string(),
  zh_brief_title: z.string().nullable().optional(),
  display_title: z.string().nullable().optional(),
  phase: z.string().nullable().optional(),
  overall_status: z.string().nullable().optional(),
  has_results: z.boolean(),
  last_update_posted_date: z.string().nullable().optional(),
});
export type DrugTrialLinkOut = z.infer<typeof DrugTrialLinkOutSchema>;

export const DrugApprovalOutSchema = z.object({
  agency: z.string(),
  application_number: z.string(),
  submission_number: z.string().nullable().optional(),
  brand_name: z.string().nullable().optional(),
  approval_type: z.string().nullable().optional(),
  approval_date: z.string().nullable().optional(),
  source_url: z.string().nullable().optional(),
});
export type DrugApprovalOut = z.infer<typeof DrugApprovalOutSchema>;

export const LinkedEvidenceOutSchema = z.object({
  id: z.number(),
  doc_type: z.string(),
  source_name: z.string(),
  external_id: z.string(),
  title: z.string(),
  en_title: z.string().nullable().optional(),
  zh_title: z.string().nullable().optional(),
  display_title: z.string().nullable().optional(),
  published_at: z.string().nullable().optional(),
  url: z.string().nullable().optional(),
  evidence_tier: z.string(),
  is_preprint: z.boolean(),
});
export type LinkedEvidenceOut = z.infer<typeof LinkedEvidenceOutSchema>;

export const DrugSummarySchema = z.object({
  id: z.number(),
  canonical_name: z.string(),
  inn_name: z.string().nullable().optional(),
  zh_name: z.string().nullable().optional(),
  display_name: z.string().nullable().optional(),
  modality: z.string(),
  highest_phase: z.string().nullable().optional(),
  chembl_id: z.string().nullable().optional(),
  fda_unii: z.string().nullable().optional(),
  pubchem_cid: z.string().nullable().optional(),
  review_status: z.string(),
  drug_role: z.string().default('INNOVATIVE'),
  is_ai_pharma: z.boolean().default(false),
  ai_tags: z.array(z.string()).default([]),
  updated_at: z.string(),
  trial_count: z.number().default(0),
  primary_trial_count: z.number().default(0),
  recent_trial_count: z.number().default(0),
  recent_event_count: z.number().default(0),
  latest_activity_date: z.string().nullable().optional(),
  targets: z.array(z.string()).default([]),
});
export type DrugSummary = z.infer<typeof DrugSummarySchema>;

export const DrugDetailSchema = DrugSummarySchema.extend({
  description: z.string().nullable().optional(),
  zh_description: z.string().nullable().optional(),
  display_description: z.string().nullable().optional(),
  extra_meta: z.record(z.unknown()).nullable().optional(),
  created_at: z.string(),
  targets: z.array(TargetLinkOutSchema).default([]),
  aliases: z.array(DrugAliasOutSchema).default([]),
  approvals: z.array(DrugApprovalOutSchema).default([]),
  trials: z.array(DrugTrialLinkOutSchema).default([]),
  evidence_docs: z.array(LinkedEvidenceOutSchema).default([]),
});
export type DrugDetail = z.infer<typeof DrugDetailSchema>;

export const DrugListResponseSchema = z.object({
  total: z.number(),
  items: z.array(DrugSummarySchema),
});
export type DrugListResponse = z.infer<typeof DrugListResponseSchema>;

export const TrialDrugOutSchema = z.object({
  drug_id: z.number(),
  canonical_name: z.string(),
  zh_name: z.string().nullable().optional(),
  display_name: z.string().nullable().optional(),
  modality: z.string(),
  intervention_name: z.string().nullable().optional(),
  arm_role: z.string().nullable().optional(),
  study_role: z.string().nullable().optional(),
});
export type TrialDrugOut = z.infer<typeof TrialDrugOutSchema>;

export const TrialChangelogOutSchema = z.object({
  id: z.number(),
  field_name: z.string(),
  old_value: z.string().nullable().optional(),
  new_value: z.string().nullable().optional(),
  detected_at: z.string(),
});
export type TrialChangelogOut = z.infer<typeof TrialChangelogOutSchema>;

export const TrialSummarySchema = z.object({
  id: z.number(),
  nct_id: z.string(),
  registry_name: z.string(),
  brief_title: z.string(),
  zh_brief_title: z.string().nullable().optional(),
  display_title: z.string().nullable().optional(),
  phase: z.string().nullable().optional(),
  overall_status: z.string().nullable().optional(),
  enrollment_count: z.number().nullable().optional(),
  last_update_posted_date: z.string().nullable().optional(),
  has_results: z.boolean(),
  lead_sponsor_name: z.string().nullable().optional(),
  updated_at: z.string(),
});
export type TrialSummary = z.infer<typeof TrialSummarySchema>;

export const TrialDetailSchema = TrialSummarySchema.extend({
  official_title: z.string().nullable().optional(),
  study_type: z.string().nullable().optional(),
  start_date: z.string().nullable().optional(),
  primary_completion_date: z.string().nullable().optional(),
  completion_date: z.string().nullable().optional(),
  organization_id: z.number().nullable().optional(),
  conditions_json: z.array(z.string()).nullable().optional(),
  interventions_json: z.array(z.record(z.unknown())).nullable().optional(),
  primary_outcomes_json: z.array(z.record(z.unknown())).nullable().optional(),
  locations_json: z.array(z.record(z.unknown())).nullable().optional(),
  created_at: z.string(),
  drugs: z.array(TrialDrugOutSchema).default([]),
  changelogs: z.array(TrialChangelogOutSchema).default([]),
  evidence_docs: z.array(LinkedEvidenceOutSchema).default([]),
});
export type TrialDetail = z.infer<typeof TrialDetailSchema>;

export const TrialListResponseSchema = z.object({
  total: z.number(),
  items: z.array(TrialSummarySchema),
});
export type TrialListResponse = z.infer<typeof TrialListResponseSchema>;

export const ApprovalSummarySchema = z.object({
  id: z.number(),
  drug_id: z.number().nullable().optional(),
  agency: z.string(),
  application_number: z.string(),
  submission_number: z.string().nullable().optional(),
  brand_name: z.string().nullable().optional(),
  generic_name: z.string().nullable().optional(),
  approval_type: z.string().nullable().optional(),
  indication_summary: z.string().nullable().optional(),
  zh_indication_summary: z.string().nullable().optional(),
  display_indication_summary: z.string().nullable().optional(),
  approval_date: z.string().nullable().optional(),
  source_url: z.string().nullable().optional(),
  updated_at: z.string(),
});
export type ApprovalSummary = z.infer<typeof ApprovalSummarySchema>;

export const ApprovalListResponseSchema = z.object({
  total: z.number(),
  items: z.array(ApprovalSummarySchema),
});
export type ApprovalListResponse = z.infer<typeof ApprovalListResponseSchema>;

export const RdEventSummarySchema = z.object({
  id: z.number(),
  event_type: z.string(),
  severity: z.string(),
  title: z.string(),
  en_title: z.string().nullable().optional(),
  zh_title: z.string().nullable().optional(),
  en_summary: z.string().nullable().optional(),
  zh_summary: z.string().nullable().optional(),
  display_title: z.string().nullable().optional(),
  display_summary: z.string().nullable().optional(),
  event_date: z.string().nullable().optional(),
  drug_id: z.number().nullable().optional(),
  clinical_trial_id: z.number().nullable().optional(),
  evidence_doc_id: z.number().nullable().optional(),
  evidence_tier: z.string(),
  source_url: z.string().nullable().optional(),
  review_status: z.string(),
  is_ai_pharma: z.boolean().default(false),
  ai_tags: z.array(z.string()).default([]),
  updated_at: z.string(),
});
export type RdEventSummary = z.infer<typeof RdEventSummarySchema>;

export const RdEventListResponseSchema = z.object({
  total: z.number(),
  items: z.array(RdEventSummarySchema),
});
export type RdEventListResponse = z.infer<typeof RdEventListResponseSchema>;

export const DataSourceSummarySchema = z.object({
  id: z.number(),
  code: z.string(),
  name: z.string(),
  en_name: z.string().nullable().optional(),
  display_name: z.string().nullable().optional(),
  category: z.string().nullable().optional(),
  en_category: z.string().nullable().optional(),
  display_category: z.string().nullable().optional(),
  source_kind: z.string(),
  collection_level: z.string(),
  tier: z.string(),
  operator: z.string().nullable().optional(),
  url: z.string().nullable().optional(),
  access_policy: z.string().nullable().optional(),
  description: z.string().nullable().optional(),
  en_description: z.string().nullable().optional(),
  display_description: z.string().nullable().optional(),
  is_enabled: z.boolean(),
  last_synced_at: z.string().nullable().optional(),
});
export type DataSourceSummary = z.infer<typeof DataSourceSummarySchema>;

export const DataSourceListResponseSchema = z.object({
  total: z.number(),
  items: z.array(DataSourceSummarySchema),
});
export type DataSourceListResponse = z.infer<typeof DataSourceListResponseSchema>;

export const ChartItemSchema = z.object({
  name: z.string(),
  value: z.number(),
});
export type ChartItem = z.infer<typeof ChartItemSchema>;

export const DashboardCountsSchema = z.object({
  drug_count: z.number(),
  target_count: z.number(),
  trial_count: z.number(),
  event_count: z.number(),
  approval_count: z.number(),
  evidence_count: z.number(),
  result_count: z.number(),
  pending_review_count: z.number(),
});
export type DashboardCounts = z.infer<typeof DashboardCountsSchema>;

export const SourceHealthItemSchema = z.object({
  code: z.string(),
  name: z.string(),
  en_name: z.string().nullable().optional(),
  display_name: z.string().nullable().optional(),
  tier: z.string(),
  collection_level: z.string(),
  last_synced_at: z.string().nullable().optional(),
  latest_status: z.string(),
  latest_fetched: z.number(),
});
export type SourceHealthItem = z.infer<typeof SourceHealthItemSchema>;

export const DashboardOverviewResponseSchema = z.object({
  counts: DashboardCountsSchema,
  phase_dist: z.array(ChartItemSchema),
  modality_dist: z.array(ChartItemSchema),
  top_targets: z.array(ChartItemSchema),
  event_type_dist: z.array(ChartItemSchema),
  recent_events: z.array(RdEventSummarySchema),
  source_health: z.array(SourceHealthItemSchema),
});
export type DashboardOverviewResponse = z.infer<typeof DashboardOverviewResponseSchema>;

export const EvidenceDocOutSchema = z.object({
  id: z.number(),
  doc_type: z.string(),
  source_name: z.string(),
  external_id: z.string(),
  title: z.string(),
  en_title: z.string().nullable().optional(),
  zh_title: z.string().nullable().optional(),
  abstract: z.string().nullable().optional(),
  en_summary: z.string().nullable().optional(),
  zh_summary: z.string().nullable().optional(),
  display_title: z.string().nullable().optional(),
  display_summary: z.string().nullable().optional(),
  published_at: z.string().nullable().optional(),
  url: z.string().nullable().optional(),
  evidence_tier: z.string(),
  is_preprint: z.boolean(),
  created_at: z.string(),
});
export type EvidenceDocOut = z.infer<typeof EvidenceDocOutSchema>;

export const EvidenceListResponseSchema = z.object({
  total: z.number(),
  items: z.array(EvidenceDocOutSchema),
});
export type EvidenceListResponse = z.infer<typeof EvidenceListResponseSchema>;

export const ClinicalResultOutSchema = z.object({
  id: z.number(),
  clinical_trial_id: z.number(),
  nct_id: z.string(),
  endpoint_type: z.string(),
  endpoint_title: z.string(),
  arm_group: z.string().nullable().optional(),
  population_desc: z.string().nullable().optional(),
  metric_value: z.string().nullable().optional(),
  unit: z.string().nullable().optional(),
  hazard_ratio: z.string().nullable().optional(),
  p_value: z.string().nullable().optional(),
  time_frame: z.string().nullable().optional(),
  evidence_doc_id: z.number().nullable().optional(),
  raw_excerpt: z.string().nullable().optional(),
  created_at: z.string(),
});
export type ClinicalResultOut = z.infer<typeof ClinicalResultOutSchema>;

export const ClinicalResultListResponseSchema = z.object({
  items: z.array(ClinicalResultOutSchema),
});
export type ClinicalResultListResponse = z.infer<typeof ClinicalResultListResponseSchema>;

export const SyncRunOutSchema = z.object({
  id: z.number(),
  data_source_id: z.number(),
  source_name: z.string(),
  status: z.string(),
  started_at: z.string(),
  finished_at: z.string().nullable().optional(),
  records_fetched: z.number(),
  records_inserted: z.number(),
  records_updated: z.number(),
  events_generated: z.number(),
  error_message: z.string().nullable().optional(),
});
export type SyncRunOut = z.infer<typeof SyncRunOutSchema>;

export const AdminOverviewResponseSchema = z.object({
  sources: z.array(DataSourceSummarySchema),
  runs: z.array(SyncRunOutSchema),
  pending_drugs: z.array(DrugSummarySchema),
});
export type AdminOverviewResponse = z.infer<typeof AdminOverviewResponseSchema>;

export const ManualArticleImportRequestSchema = z.object({
  title: z.string().min(2).max(500),
  source_name: z.string().min(1).max(128).default('公众号人工导入'),
  url: z.string().max(512).nullable().optional(),
  evidence_tier: z.enum(['L1', 'L2', 'L3', 'L4']).default('L4'),
  content: z.string().min(5),
  use_llm: z.boolean().default(false),
});
export type ManualArticleImportRequest = z.infer<typeof ManualArticleImportRequestSchema>;

export const ManualArticleImportResponseSchema = z.object({
  created: z.boolean(),
  doc_id: z.number(),
  event_created: z.boolean(),
  matched_drugs: z.number(),
  endpoints_inserted: z.number(),
});
export type ManualArticleImportResponse = z.infer<typeof ManualArticleImportResponseSchema>;

export const RssImportRequestSchema = z.object({
  feed_url: z.string().min(8).max(512),
  source_name: z.string().min(1).max(128).default('RSS 订阅源'),
  evidence_tier: z.enum(['L1', 'L2', 'L3', 'L4']).default('L4'),
  oncology_only: z.boolean().default(true),
});
export type RssImportRequest = z.infer<typeof RssImportRequestSchema>;

export const RssImportResponseSchema = z.object({
  items_parsed: z.number(),
  matched_oncology: z.number(),
  created: z.number(),
  skipped: z.number(),
});
export type RssImportResponse = z.infer<typeof RssImportResponseSchema>;

export const TargetDiseaseAssociationSchema = z.object({
  disease_id: z.string(),
  disease_name: z.string(),
  score: z.number(),
});
export type TargetDiseaseAssociation = z.infer<typeof TargetDiseaseAssociationSchema>;

export const TargetTractabilitySchema = z.object({
  sm: z.string().nullable().optional(),
  ab: z.string().nullable().optional(),
  pr: z.string().nullable().optional(),
  oc: z.string().nullable().optional(),
  positive_labels: z.array(z.string()).default([]),
});
export type TargetTractability = z.infer<typeof TargetTractabilitySchema>;

export const TargetOpenTargetsSchema = z.object({
  ensembl_id: z.string(),
  approved_symbol: z.string().nullable().optional(),
  approved_name: z.string().nullable().optional(),
  biotype: z.string().nullable().optional(),
  url: z.string().nullable().optional(),
  tractability: TargetTractabilitySchema.default({}),
  safety_liability_count: z.number().default(0),
  safety_events: z.array(z.string()).default([]),
  total_associated_diseases: z.number().default(0),
  max_oncology_score: z.number().nullable().optional(),
  top_oncology_diseases: z.array(TargetDiseaseAssociationSchema).default([]),
  synced_at: z.string().nullable().optional(),
});
export type TargetOpenTargets = z.infer<typeof TargetOpenTargetsSchema>;

export const TargetTtdSchema = z.object({
  ttd_id: z.string(),
  target_name: z.string().nullable().optional(),
  target_type: z.string().nullable().optional(),
  highest_status: z.string().nullable().optional(),
  biochemical_class: z.string().nullable().optional(),
  drug_count: z.number().default(0),
  indications: z.array(z.string()).default([]),
  url: z.string().nullable().optional(),
  synced_at: z.string().nullable().optional(),
});
export type TargetTtd = z.infer<typeof TargetTtdSchema>;

export const TargetDrugBriefSchema = z.object({
  id: z.number(),
  canonical_name: z.string(),
  modality: z.string(),
  highest_phase: z.string().nullable().optional(),
});
export type TargetDrugBrief = z.infer<typeof TargetDrugBriefSchema>;

export const TargetSummarySchema = z.object({
  id: z.number(),
  hgnc_symbol: z.string(),
  name: z.string().nullable().optional(),
  uniprot_accession: z.string().nullable().optional(),
  ensembl_id: z.string().nullable().optional(),
  gene_family: z.string().nullable().optional(),
  drug_count: z.number().default(0),
  drugs: z.array(TargetDrugBriefSchema).default([]),
  opentargets: TargetOpenTargetsSchema.nullable().optional(),
  ttd: TargetTtdSchema.nullable().optional(),
});
export type TargetSummary = z.infer<typeof TargetSummarySchema>;

export const TargetListResponseSchema = z.object({
  total: z.number(),
  items: z.array(TargetSummarySchema),
});
export type TargetListResponse = z.infer<typeof TargetListResponseSchema>;

export const AiddFacetCountSchema = z.object({
  key: z.string(),
  count: z.number(),
});
export type AiddFacetCount = z.infer<typeof AiddFacetCountSchema>;

export const AiddPaperOutSchema = z.object({
  id: z.number(),
  external_id: z.string(),
  source_name: z.string(),
  source_group: z.string(),
  feed_code: z.string().nullable().optional(),
  title: z.string(),
  en_title: z.string().nullable().optional(),
  zh_title: z.string().nullable().optional(),
  abstract: z.string().nullable().optional(),
  en_summary: z.string().nullable().optional(),
  zh_summary: z.string().nullable().optional(),
  display_title: z.string().nullable().optional(),
  display_summary: z.string().nullable().optional(),
  published_at: z.string().nullable().optional(),
  url: z.string().nullable().optional(),
  evidence_tier: z.string(),
  is_preprint: z.boolean(),
  aidd_score: z.number(),
  aidd_subtopics: z.array(z.string()).default([]),
  ai_tags: z.array(z.string()).default([]),
  has_oncology_context: z.boolean().default(false),
  authors: z.string().nullable().optional(),
  doi: z.string().nullable().optional(),
});
export type AiddPaperOut = z.infer<typeof AiddPaperOutSchema>;

export const AiddPaperListResponseSchema = z.object({
  total: z.number(),
  subtopic_counts: z.array(AiddFacetCountSchema).default([]),
  source_group_counts: z.array(AiddFacetCountSchema).default([]),
  items: z.array(AiddPaperOutSchema),
});
export type AiddPaperListResponse = z.infer<typeof AiddPaperListResponseSchema>;

export const SecurityConfigSummarySchema = z.object({
  enabled: z.boolean(),
  rate_limit_window_seconds: z.number(),
  rate_limit_max_requests: z.number(),
  sensitive_rate_limit_max_requests: z.number(),
  burst_window_seconds: z.number(),
  burst_max_requests: z.number(),
  violation_window_seconds: z.number(),
  auto_ban_violation_threshold: z.number(),
  auto_ban_duration_seconds: z.number(),
  max_ban_duration_seconds: z.number(),
  max_offset_without_filter: z.number(),
  honeypot_enabled: z.boolean(),
  block_bad_user_agents: z.boolean(),
  block_missing_user_agent: z.boolean(),
});
export type SecurityConfigSummary = z.infer<typeof SecurityConfigSummarySchema>;

export const SecurityEventTypeCountSchema = z.object({
  event_type: z.string(),
  count: z.number(),
});
export type SecurityEventTypeCount = z.infer<typeof SecurityEventTypeCountSchema>;

export const TopOffenderIpSchema = z.object({
  ip_address: z.string(),
  event_count: z.number(),
  is_banned: z.boolean(),
});
export type TopOffenderIp = z.infer<typeof TopOffenderIpSchema>;

export const SecurityOverviewResponseSchema = z.object({
  config: SecurityConfigSummarySchema,
  active_blacklist_count: z.number(),
  events_last_24h: z.number(),
  event_breakdown: z.array(SecurityEventTypeCountSchema).default([]),
  top_offenders: z.array(TopOffenderIpSchema).default([]),
});
export type SecurityOverviewResponse = z.infer<typeof SecurityOverviewResponseSchema>;

export const IpBlacklistOutSchema = z.object({
  id: z.number(),
  ip_address: z.string(),
  reason: z.string(),
  ban_source: z.string(),
  ban_count: z.number(),
  is_active: z.boolean(),
  banned_at: z.string(),
  expires_at: z.string().nullable().optional(),
  unbanned_at: z.string().nullable().optional(),
  last_path: z.string().nullable().optional(),
  last_user_agent: z.string().nullable().optional(),
  notes: z.string().nullable().optional(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type IpBlacklistOut = z.infer<typeof IpBlacklistOutSchema>;

export const IpBlacklistListResponseSchema = z.object({
  total: z.number(),
  items: z.array(IpBlacklistOutSchema),
});
export type IpBlacklistListResponse = z.infer<typeof IpBlacklistListResponseSchema>;

export interface IpBanCreateRequest {
  ip_address: string;
  reason: string;
  duration_seconds: number | null;
  notes?: string | null;
}

export const IpUnbanResponseSchema = z.object({
  ip_address: z.string(),
  unbanned: z.boolean(),
});
export type IpUnbanResponse = z.infer<typeof IpUnbanResponseSchema>;

export const SecurityEventOutSchema = z.object({
  id: z.number(),
  ip_address: z.string(),
  event_type: z.string(),
  action: z.string(),
  path: z.string(),
  method: z.string(),
  user_agent: z.string().nullable().optional(),
  detail: z.string().nullable().optional(),
  created_at: z.string(),
});
export type SecurityEventOut = z.infer<typeof SecurityEventOutSchema>;

export const SecurityEventListResponseSchema = z.object({
  total: z.number(),
  items: z.array(SecurityEventOutSchema),
});
export type SecurityEventListResponse = z.infer<typeof SecurityEventListResponseSchema>;

export const AdminAuthStatusResponseSchema = z.object({
  authenticated: z.boolean(),
  username: z.string().nullable().optional(),
  role: z.literal('admin').nullable().optional(),
  configured: z.boolean(),
});
export type AdminAuthStatusResponse = z.infer<typeof AdminAuthStatusResponseSchema>;

export interface AdminLoginRequest {
  username: string;
  password: string;
}
