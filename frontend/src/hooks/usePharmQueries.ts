import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiDelete, apiGet, apiSend } from '../api/client';
import { useLocale } from '../i18n/localeContext';
import {
  AdminAuthStatusResponseSchema,
  AdminOverviewResponseSchema,
  AiddPaperListResponseSchema,
  ApprovalListResponseSchema,
  ChatStatusResponseSchema,
  ClinicalResultListResponseSchema,
  DashboardOverviewResponseSchema,
  DataSourceListResponseSchema,
  DrugDetailSchema,
  DrugListResponseSchema,
  DrugSummarySchema,
  EvidenceListResponseSchema,
  HealthResponseSchema,
  IpBlacklistListResponseSchema,
  IpBlacklistOutSchema,
  IpUnbanResponseSchema,
  ManualArticleImportResponseSchema,
  RdEventListResponseSchema,
  RdEventSummarySchema,
  RssImportResponseSchema,
  SecurityEventListResponseSchema,
  SecurityOverviewResponseSchema,
  TargetListResponseSchema,
  TrialDetailSchema,
  TrialListResponseSchema,
  type AdminLoginRequest,
  type IpBanCreateRequest,
  type ManualArticleImportRequest,
  type RssImportRequest,
} from '../types/api';

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: () => apiGet('/health', HealthResponseSchema),
    retry: 1,
    staleTime: 30_000,
  });
}

export function useChatStatus() {
  return useQuery({
    queryKey: ['chat-status'],
    queryFn: () => apiGet('/api/v1/chat/status', ChatStatusResponseSchema),
    retry: 1,
    staleTime: 30_000,
  });
}

export function useDashboardOverview() {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['dashboard-overview', locale],
    queryFn: () => apiGet('/api/v1/dashboard/overview', DashboardOverviewResponseSchema),
  });
}

export type DrugScope = 'pipeline' | 'innovative' | 'all';
export type DrugSortBy = 'activity' | 'latest_activity' | 'primary_trials' | 'total_trials' | 'phase';

export interface DrugListParams {
  q?: string;
  modality?: string;
  phase?: string;
  target?: string;
  reviewStatus?: string;
  aiPharmaOnly?: boolean;
  scope?: DrugScope;
  sortBy?: DrugSortBy;
  limit?: number;
  offset?: number;
}

export function useDrugs(params: DrugListParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['drugs', locale, params],
    queryFn: () =>
      apiGet('/api/v1/drugs', DrugListResponseSchema, {
        q: params.q,
        modality: params.modality,
        phase: params.phase,
        target: params.target,
        review_status: params.reviewStatus,
        ai_pharma_only: params.aiPharmaOnly ? true : undefined,
        scope: params.scope,
        sort_by: params.sortBy,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export function useDrugDetail(drugId: number | null) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['drug-detail', locale, drugId],
    queryFn: () => apiGet(`/api/v1/drugs/${drugId}`, DrugDetailSchema),
    enabled: drugId !== null && drugId > 0,
  });
}

export interface TrialListParams {
  q?: string;
  phase?: string;
  overallStatus?: string;
  hasResults?: boolean;
  limit?: number;
  offset?: number;
}

export function useTrials(params: TrialListParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['trials', locale, params],
    queryFn: () =>
      apiGet('/api/v1/trials', TrialListResponseSchema, {
        q: params.q,
        phase: params.phase,
        overall_status: params.overallStatus,
        has_results: params.hasResults,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export function useTrialDetail(nctId: string | null) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['trial-detail', locale, nctId],
    queryFn: () => apiGet(`/api/v1/trials/${nctId}`, TrialDetailSchema),
    enabled: Boolean(nctId),
  });
}

export interface ApprovalListParams {
  agency?: string;
  drugId?: number;
  limit?: number;
  offset?: number;
}

export function useApprovals(params: ApprovalListParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['approvals', locale, params],
    queryFn: () =>
      apiGet('/api/v1/approvals', ApprovalListResponseSchema, {
        agency: params.agency,
        drug_id: params.drugId,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export interface RadarEventsParams {
  eventType?: string;
  severity?: string;
  evidenceTier?: string;
  riskOnly?: boolean;
  aiPharmaOnly?: boolean;
  q?: string;
  dateFrom?: string;
  dateTo?: string;
  limit?: number;
  offset?: number;
}

export function useRadarEvents(params: RadarEventsParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['radar-events', locale, params],
    queryFn: () =>
      apiGet('/api/v1/intelligence/events', RdEventListResponseSchema, {
        event_type: params.riskOnly ? undefined : params.eventType,
        severity: params.severity,
        evidence_tier: params.evidenceTier,
        risk_only: params.riskOnly ? true : undefined,
        ai_pharma_only: params.aiPharmaOnly ? true : undefined,
        q: params.q,
        date_from: params.dateFrom,
        date_to: params.dateTo,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export interface EvidenceListParams {
  q?: string;
  docType?: string;
  isPreprint?: boolean;
  limit?: number;
  offset?: number;
}

export function useEvidence(params: EvidenceListParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['evidence', locale, params],
    queryFn: () =>
      apiGet('/api/v1/evidence', EvidenceListResponseSchema, {
        q: params.q,
        doc_type: params.docType,
        is_preprint: params.isPreprint,
        limit: params.limit ?? 30,
        offset: params.offset ?? 0,
      }),
  });
}

export function useClinicalResults(limit = 30) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['clinical-results', locale, limit],
    queryFn: () => apiGet('/api/v1/evidence/clinical-results', ClinicalResultListResponseSchema, { limit }),
  });
}

export function useAdminAuth() {
  return useQuery({
    queryKey: ['admin-auth'],
    queryFn: () => apiGet('/api/v1/auth/admin/me', AdminAuthStatusResponseSchema),
    staleTime: 5 * 60_000,
    retry: false,
  });
}

export function useAdminLoginMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: AdminLoginRequest) =>
      apiSend('POST', '/api/v1/auth/admin/login', payload, AdminAuthStatusResponseSchema),
    onSuccess: (data) => {
      queryClient.setQueryData(['admin-auth'], data);
      void queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['security'] });
    },
  });
}

export function useAdminLogoutMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiSend('POST', '/api/v1/auth/admin/logout', {}, AdminAuthStatusResponseSchema),
    onSuccess: (data) => {
      queryClient.setQueryData(['admin-auth'], data);
      queryClient.removeQueries({ queryKey: ['admin-overview'] });
      queryClient.removeQueries({ queryKey: ['security'] });
    },
  });
}

export interface DataSourcesParams {
  tier?: string;
  collectionLevel?: string;
  isEnabled?: boolean;
  enabled?: boolean;
}

export function useDataSources(params: DataSourcesParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['data-sources', locale, params],
    enabled: params.enabled ?? true,
    queryFn: () =>
      apiGet('/api/v1/sources', DataSourceListResponseSchema, {
        tier: params.tier,
        collection_level: params.collectionLevel,
        is_enabled: params.isEnabled,
      }),
  });
}

export function useAdminOverview(options: { enabled?: boolean } = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['admin-overview', locale],
    enabled: options.enabled ?? true,
    queryFn: () => apiGet('/api/v1/admin/overview', AdminOverviewResponseSchema),
  });
}

export function useReviewDrugMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ drugId, reviewStatus }: { drugId: number; reviewStatus: 'VERIFIED' | 'REJECTED' }) =>
      apiSend('PATCH', `/api/v1/admin/reviews/drugs/${drugId}`, { review_status: reviewStatus }, DrugSummarySchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['drugs'] });
    },
  });
}

export function useImportArticleMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ManualArticleImportRequest) =>
      apiSend('POST', '/api/v1/admin/import/article', payload, ManualArticleImportResponseSchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['evidence'] });
      void queryClient.invalidateQueries({ queryKey: ['radar-events'] });
    },
  });
}

export function useImportRssMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: RssImportRequest) =>
      apiSend('POST', '/api/v1/admin/import/rss', payload, RssImportResponseSchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['evidence'] });
      void queryClient.invalidateQueries({ queryKey: ['radar-events'] });
    },
  });
}

export interface TargetListParams {
  q?: string;
  tractability?: string;
  ttdStatus?: string;
  enrichedOnly?: boolean;
  limit?: number;
  offset?: number;
}

export function useTargets(params: TargetListParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['targets', locale, params],
    queryFn: () =>
      apiGet('/api/v1/targets', TargetListResponseSchema, {
        q: params.q,
        tractability: params.tractability && params.tractability !== 'ALL' ? params.tractability : undefined,
        ttd_status: params.ttdStatus,
        enriched_only: params.enrichedOnly ? true : undefined,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export interface AiddPapersParams {
  q?: string;
  subtopic?: string;
  sourceGroup?: string;
  isPreprint?: boolean;
  oncologyOnly?: boolean;
  minScore?: number;
  sort?: 'score' | 'recent';
  limit?: number;
  offset?: number;
}

export function useAiddPapers(params: AiddPapersParams = {}) {
  const { locale } = useLocale();
  return useQuery({
    queryKey: ['aidd-papers', locale, params],
    queryFn: () =>
      apiGet('/api/v1/intelligence/aidd-papers', AiddPaperListResponseSchema, {
        q: params.q,
        subtopic: params.subtopic,
        source_group: params.sourceGroup,
        is_preprint: params.isPreprint,
        oncology_only: params.oncologyOnly ? true : undefined,
        min_score: params.minScore,
        sort: params.sort ?? 'score',
        limit: params.limit ?? 30,
        offset: params.offset ?? 0,
      }),
  });
}

export function useSecurityOverview(options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: ['security', 'overview'],
    enabled: options.enabled ?? true,
    queryFn: () => apiGet('/api/v1/admin/security/overview', SecurityOverviewResponseSchema),
  });
}

export interface SecurityBlacklistParams {
  activeOnly?: boolean;
  q?: string;
  limit?: number;
  offset?: number;
  enabled?: boolean;
}

export function useSecurityBlacklist(params: SecurityBlacklistParams = {}) {
  return useQuery({
    queryKey: ['security', 'blacklist', params],
    enabled: params.enabled ?? true,
    queryFn: () =>
      apiGet('/api/v1/admin/security/blacklist', IpBlacklistListResponseSchema, {
        active_only: params.activeOnly ?? true,
        q: params.q,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export interface SecurityEventsParams {
  ipAddress?: string;
  eventType?: string;
  limit?: number;
  offset?: number;
  enabled?: boolean;
}

export function useSecurityEvents(params: SecurityEventsParams = {}) {
  return useQuery({
    queryKey: ['security', 'events', params],
    enabled: params.enabled ?? true,
    queryFn: () =>
      apiGet('/api/v1/admin/security/events', SecurityEventListResponseSchema, {
        ip_address: params.ipAddress,
        event_type: params.eventType,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      }),
  });
}

export function useBanIpMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: IpBanCreateRequest) =>
      apiSend('POST', '/api/v1/admin/security/blacklist', payload, IpBlacklistOutSchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['security'] });
    },
  });
}

export function useUnbanIpMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (ipAddress: string) =>
      apiDelete(`/api/v1/admin/security/blacklist/${encodeURIComponent(ipAddress)}`, IpUnbanResponseSchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['security'] });
    },
  });
}

export interface DrugTranslationUpdatePayload {
  zh_name?: string | null;
  zh_description?: string | null;
}

export function useUpdateDrugTranslationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ drugId, payload }: { drugId: number; payload: DrugTranslationUpdatePayload }) =>
      apiSend('PATCH', `/api/v1/admin/translations/drugs/${drugId}`, payload, DrugSummarySchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['drugs'] });
      void queryClient.invalidateQueries({ queryKey: ['drug-detail'] });
      void queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
    },
  });
}

export interface EventTranslationUpdatePayload {
  zh_title?: string | null;
  zh_summary?: string | null;
  en_title?: string | null;
  en_summary?: string | null;
}

export function useUpdateEventTranslationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ eventId, payload }: { eventId: number; payload: EventTranslationUpdatePayload }) =>
      apiSend('PATCH', `/api/v1/admin/translations/events/${eventId}`, payload, RdEventSummarySchema),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['radar-events'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
  });
}
