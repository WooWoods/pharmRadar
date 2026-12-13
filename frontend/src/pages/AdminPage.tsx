import { useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Languages, Lock, LogOut, Rss, ShieldAlert, ShieldCheck, Upload, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ApiError } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import {
  useAdminAuth,
  useAdminLoginMutation,
  useAdminLogoutMutation,
  useAdminOverview,
  useBanIpMutation,
  useDataSources,
  useDrugs,
  useImportArticleMutation,
  useImportRssMutation,
  useRadarEvents,
  useReviewDrugMutation,
  useSecurityBlacklist,
  useSecurityEvents,
  useSecurityOverview,
  useUnbanIpMutation,
  useUpdateDrugTranslationMutation,
  useUpdateEventTranslationMutation,
} from '../hooks/usePharmQueries';

function AdminLoginCard({ configured }: { configured: boolean }) {
  const { t } = useTranslation();
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [errorMessage, setErrorMessage] = useState('');
  const loginMutation = useAdminLoginMutation();

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setErrorMessage('');
    try {
      await loginMutation.mutateAsync({ username: username.trim(), password });
      setPassword('');
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : t('admin.loginFailed'));
    }
  }

  return (
    <WorkbenchLayout
      title={t('admin.authTitle')}
      subtitle={t('admin.authSubtitle')}
    >
      <main className="flex-1 flex items-center justify-center p-4 lg:p-8">
        <section className="w-full max-w-md bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
          <div className="px-6 py-4 border-b border-hairline-border bg-light-surface-variant flex items-center gap-2.5">
            <div className="w-8 h-8 rounded bg-deep-teal text-on-deep-teal flex items-center justify-center shrink-0">
              <Lock className="w-4 h-4" strokeWidth={1.5} />
            </div>
            <div>
              <h2 className="text-[16px] leading-[22px] font-semibold text-slate-ink">{t('admin.loginHeading')}</h2>
              <p className="text-[12px] text-slate-muted">{t('admin.loginSubheading')}</p>
            </div>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="p-6 flex flex-col gap-4">
            {!configured ? (
              <div
                role="alert"
                className="rounded border border-warning-30 bg-warning-95 px-3 py-2.5 text-[12px] text-slate-ink"
              >
                {t('admin.notConfigured')}
              </div>
            ) : null}

            {errorMessage ? (
              <div
                role="alert"
                className="rounded border border-error-30 bg-error-95 px-3 py-2.5 text-[13px] text-error-30"
              >
                {errorMessage}
              </div>
            ) : null}

            <div className="flex flex-col gap-1.5">
              <label htmlFor="admin-login-username" className="text-[13px] font-medium text-slate-ink">
                {t('admin.username')}
              </label>
              <input
                id="admin-login-username"
                name="username"
                type="text"
                autoComplete="username"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="rounded border border-hairline-border bg-panel-white px-3 py-2 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="admin-login-password" className="text-[13px] font-medium text-slate-ink">
                {t('admin.password')}
              </label>
              <input
                id="admin-login-password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t('admin.passwordPlaceholder')}
                className="rounded border border-hairline-border bg-panel-white px-3 py-2 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              />
            </div>

            <button
              type="submit"
              disabled={!configured || loginMutation.isPending}
              className="mt-1 inline-flex items-center justify-center gap-2 rounded bg-deep-teal px-4 py-2 text-[13px] font-medium text-on-deep-teal hover:bg-primary-40 disabled:opacity-50 transition-colors"
            >
              <ShieldCheck className="w-4 h-4" strokeWidth={1.5} />
              <span>{loginMutation.isPending ? t('admin.verifying') : t('admin.submitLogin')}</span>
            </button>
          </form>
        </section>
      </main>
    </WorkbenchLayout>
  );
}

export function AdminPage() {
  const { t } = useTranslation();
  const adminAuthQuery = useAdminAuth();

  if (adminAuthQuery.isLoading) {
    return (
      <WorkbenchLayout
        title={t('admin.title')}
        subtitle={t('admin.checkingSession')}
      >
        <main className="p-4 lg:p-6">
          <TableSkeleton rows={4} cols={4} />
        </main>
      </WorkbenchLayout>
    );
  }

  const isAdmin = Boolean(adminAuthQuery.data?.authenticated && adminAuthQuery.data?.role === 'admin');
  if (!isAdmin) {
    return <AdminLoginCard configured={adminAuthQuery.data?.configured ?? false} />;
  }

  return <AdminConsoleContent username={adminAuthQuery.data?.username ?? 'admin'} />;
}

function AdminConsoleContent({ username }: { username: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const logoutMutation = useAdminLogoutMutation();
  const [activeTab, setActiveTab] = useState<'sources' | 'import' | 'queue' | 'translations' | 'security'>('sources');
  const [levelFilter, setLevelFilter] = useState<string>('');
  const [notice, setNotice] = useState<string>('');

  const [drugTransQueryText, setDrugTransQueryText] = useState('');
  const [selectedTransDrugId, setSelectedTransDrugId] = useState<number | null>(null);
  const [editZhName, setEditZhName] = useState('');
  const [editZhDesc, setEditZhDesc] = useState('');

  const [eventTransQueryText, setEventTransQueryText] = useState('');
  const [selectedTransEventId, setSelectedTransEventId] = useState<number | null>(null);
  const [editEvZhTitle, setEditEvZhTitle] = useState('');
  const [editEvZhSummary, setEditEvZhSummary] = useState('');
  const [editEvEnTitle, setEditEvEnTitle] = useState('');
  const [editEvEnSummary, setEditEvEnSummary] = useState('');

  const [banIpInput, setBanIpInput] = useState('');
  const [banDuration, setBanDuration] = useState<string>('3600');
  const [banReason, setBanReason] = useState('手动封禁高频异常访问');
  const [blacklistActiveOnly, setBlacklistActiveOnly] = useState(true);

  const [articleTitle, setArticleTitle] = useState('');
  const [articleSource, setArticleSource] = useState('医药魔方');
  const [articleUrl, setArticleUrl] = useState('');
  const [articleTier, setArticleTier] = useState<'L1' | 'L2' | 'L3' | 'L4'>('L4');
  const [articleContent, setArticleContent] = useState('');
  const [articleUseLlm, setArticleUseLlm] = useState(false);

  const [rssUrl, setRssUrl] = useState('');
  const [rssSource, setRssSource] = useState('行业 RSS 快讯');
  const [rssTier, setRssTier] = useState<'L1' | 'L2' | 'L3' | 'L4'>('L4');
  const [rssOncologyOnly, setRssOncologyOnly] = useState(true);

  const adminOverviewQuery = useAdminOverview();
  const filteredSourcesQuery = useDataSources({
    collectionLevel: levelFilter || undefined,
  });

  const reviewMutation = useReviewDrugMutation();
  const articleMutation = useImportArticleMutation();
  const rssMutation = useImportRssMutation();

  const securityOverviewQuery = useSecurityOverview();
  const securityBlacklistQuery = useSecurityBlacklist({ activeOnly: blacklistActiveOnly, limit: 50 });
  const securityEventsQuery = useSecurityEvents({ limit: 50 });
  const banIpMutation = useBanIpMutation();
  const unbanIpMutation = useUnbanIpMutation();

  const transDrugsQuery = useDrugs({ q: drugTransQueryText.trim() || undefined, limit: 15 });
  const transEventsQuery = useRadarEvents({ q: eventTransQueryText.trim() || undefined, limit: 15 });
  const updateDrugTransMutation = useUpdateDrugTranslationMutation();
  const updateEventTransMutation = useUpdateEventTranslationMutation();

  const hasUnauthorizedError = [
    adminOverviewQuery.error,
    securityOverviewQuery.error,
    securityBlacklistQuery.error,
    securityEventsQuery.error,
  ].some((err) => err instanceof ApiError && err.status === 401);

  useEffect(() => {
    if (hasUnauthorizedError) {
      void queryClient.invalidateQueries({ queryKey: ['admin-auth'] });
    }
  }, [hasUnauthorizedError, queryClient]);

  const sources = levelFilter
    ? filteredSourcesQuery.data?.items ?? []
    : adminOverviewQuery.data?.sources ?? [];
  const runs = adminOverviewQuery.data?.runs ?? [];
  const pendingDrugs = adminOverviewQuery.data?.pending_drugs ?? [];
  const blacklistItems = securityBlacklistQuery.data?.items ?? [];
  const securityEvents = securityEventsQuery.data?.items ?? [];

  async function handleReviewDrug(drugId: number, status: 'VERIFIED' | 'REJECTED') {
    try {
      const updated = await reviewMutation.mutateAsync({ drugId, reviewStatus: status });
      setNotice(`已完成药物「${updated.canonical_name}」(#${updated.id}) 人工复核：${updated.review_status}`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '复核操作失败');
    }
  }

  async function handleArticleSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      const res = await articleMutation.mutateAsync({
        title: articleTitle,
        source_name: articleSource,
        url: articleUrl.trim() ? articleUrl.trim() : null,
        evidence_tier: articleTier,
        content: articleContent,
        use_llm: articleUseLlm,
      });
      setNotice(
        res.created
          ? `导入成功：文档 #${res.doc_id}，匹配药物 ${res.matched_drugs} 个，抽取终点 ${res.endpoints_inserted} 条`
          : `已跳过重复文档（doc #${res.doc_id}）`,
      );
      setArticleTitle('');
      setArticleUrl('');
      setArticleContent('');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '导入失败');
    }
  }

  async function handleRssSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      const res = await rssMutation.mutateAsync({
        feed_url: rssUrl.trim(),
        source_name: rssSource.trim(),
        evidence_tier: rssTier,
        oncology_only: rssOncologyOnly,
      });
      setNotice(
        `RSS 抓取完成：解析 ${res.items_parsed} 条，肿瘤命中 ${res.matched_oncology} 条，新增 ${res.created} 条，跳过 ${res.skipped} 条`,
      );
      setRssUrl('');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'RSS 抓取失败');
    }
  }

  async function handleManualBanSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      const durationVal = banDuration === 'permanent' ? null : Number(banDuration);
      const res = await banIpMutation.mutateAsync({
        ip_address: banIpInput.trim(),
        reason: banReason.trim(),
        duration_seconds: durationVal,
      });
      setNotice(`已封禁 IP「${res.ip_address}」（累计封禁 ${res.ban_count} 次）`);
      setBanIpInput('');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '封禁 IP 失败');
    }
  }

  async function handleUnbanIp(ipAddress: string) {
    try {
      const res = await unbanIpMutation.mutateAsync(ipAddress);
      setNotice(res.unbanned ? `已解封 IP「${res.ip_address}」` : `IP「${res.ip_address}」当前未处于封禁状态`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '解封 IP 失败');
    }
  }

  return (
    <WorkbenchLayout
      title="采集监控与人工复核台"
      subtitle="精选信源管理、同步任务流水、人工投喂与待复核药物队列"
      actions={
        <button
          type="button"
          onClick={() => logoutMutation.mutate()}
          disabled={logoutMutation.isPending}
          className="inline-flex items-center gap-1.5 rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] font-medium text-slate-ink hover:bg-lab-canvas disabled:opacity-50"
        >
          <LogOut className="w-3.5 h-3.5" strokeWidth={1.5} />
          <span>退出管理员 ({username})</span>
        </button>
      }
    >
      <main className="p-4 lg:p-6 flex flex-col gap-5">
        {notice ? (
          <div className="rounded-lg bg-light-primary-container border border-primary-90 px-4 py-3 flex items-center justify-between gap-3 text-[13px] text-light-on-primary-container" role="status">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-deep-teal shrink-0" strokeWidth={1.5} />
              <span>{notice}</span>
            </div>
            <button type="button" onClick={() => setNotice('')} aria-label="关闭提示">
              <X className="w-4 h-4" strokeWidth={1.5} />
            </button>
          </div>
        ) : null}

        <div className="inline-flex flex-wrap items-center rounded-md border border-hairline-border bg-panel-white p-1 gap-1 self-start" role="tablist">
          {[
            { id: 'sources' as const, label: `${t('admin.tabs.sources')} (${sources.length})` },
            { id: 'import' as const, label: t('admin.tabs.import') },
            { id: 'queue' as const, label: t('admin.tabs.queue', { count: pendingDrugs.length }) },
            { id: 'translations' as const, label: t('admin.tabs.translations') },
            {
              id: 'security' as const,
              label: t('admin.tabs.security', { count: securityOverviewQuery.data?.active_blacklist_count ?? 0 }),
            },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-3 py-1.5 rounded text-[13px] font-medium transition-colors duration-150 ease-out ${
                activeTab === tab.id ? 'bg-deep-teal text-on-deep-teal' : 'text-slate-muted hover:text-slate-ink'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* TAB 1: Sync Runs + Data Source Registry */}
        {activeTab === 'sources' ? (
          <div className="flex flex-col gap-5">
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">近期采集任务流水</h2>
                <span className="text-[12px] text-slate-muted tabular-nums">最近 {runs.length} 条</span>
              </div>
              {adminOverviewQuery.isLoading ? (
                <TableSkeleton rows={4} cols={6} />
              ) : adminOverviewQuery.isError ? (
                <ErrorState message={adminOverviewQuery.error.message} onRetry={() => void adminOverviewQuery.refetch()} />
              ) : runs.length === 0 ? (
                <EmptyState title="暂无采集同步记录" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">任务号</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">数据源</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">状态</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">拉取</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">新增</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">更新</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">事件</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">开始时间</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {runs.map((run) => (
                        <tr key={run.id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">#{run.id}</td>
                          <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{run.source_name}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge
                              label={run.status}
                              variant={
                                run.status === 'SUCCESS'
                                  ? 'teal'
                                  : run.status === 'FAILED'
                                    ? 'error'
                                    : 'warning'
                              }
                            />
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{run.records_fetched}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{run.records_inserted}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{run.records_updated}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-deep-teal font-medium tabular-nums">{run.events_generated}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                            {run.started_at.slice(0, 16).replace('T', ' ')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">精选肿瘤信源注册表</h2>
                <select
                  id="admin-source-level"
                  name="source_level"
                  aria-label="采集级别筛选"
                  value={levelFilter}
                  onChange={(e) => setLevelFilter(e.target.value)}
                  className="rounded border border-hairline-border bg-panel-white py-1 pl-2.5 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                >
                  <option value="">全部采集级别</option>
                  <option value="L1">L1 官方 API</option>
                  <option value="L2">L2 定期数据包</option>
                  <option value="L3">L3 公开网页 / RSS</option>
                  <option value="L4">L4 人工投喂 / 替代</option>
                </select>
              </div>

              {(levelFilter ? filteredSourcesQuery.isLoading : adminOverviewQuery.isLoading) ? (
                <TableSkeleton rows={6} cols={5} />
              ) : (levelFilter ? filteredSourcesQuery.isError : adminOverviewQuery.isError) ? (
                <ErrorState
                  message={(levelFilter ? filteredSourcesQuery.error : adminOverviewQuery.error)?.message}
                  onRetry={() => void (levelFilter ? filteredSourcesQuery.refetch() : adminOverviewQuery.refetch())}
                />
              ) : sources.length === 0 ? (
                <EmptyState title="暂无已注册信源" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">信源名称</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">梯队</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">采集级别</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">类型</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">状态</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">最近同步</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {sources.map((src) => (
                        <tr key={src.id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{src.display_name || src.name}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">{src.tier}</td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-ink">{src.collection_level}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">{src.source_kind}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge label={src.is_enabled ? '已启用' : '待接入'} variant={src.is_enabled ? 'teal' : 'neutral'} />
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                            {src.last_synced_at ? src.last_synced_at.slice(0, 16).replace('T', ' ') : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        ) : null}

        {/* TAB 2: Manual Import & RSS */}
        {activeTab === 'import' ? (
          <section className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <form onSubmit={(e) => void handleArticleSubmit(e)} className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <div className="border-b border-hairline-border pb-3">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">人工投喂快讯 / 公众号 / 审评快照</h2>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="article-title" className="block text-[13px] font-medium text-slate-ink mb-1">文章标题 *</label>
                  <input
                    id="article-title"
                    name="article_title"
                    type="text"
                    required
                    minLength={2}
                    value={articleTitle}
                    onChange={(e) => setArticleTitle(e.target.value)}
                    placeholder="如：依沃西单抗 III 期 OS 阳性"
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>
                <div>
                  <label htmlFor="article-source" className="block text-[13px] font-medium text-slate-ink mb-1">来源名称</label>
                  <input
                    id="article-source"
                    name="article_source"
                    type="text"
                    value={articleSource}
                    onChange={(e) => setArticleSource(e.target.value)}
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="article-url" className="block text-[13px] font-medium text-slate-ink mb-1">原文链接（可选）</label>
                  <input
                    id="article-url"
                    name="article_url"
                    type="url"
                    value={articleUrl}
                    onChange={(e) => setArticleUrl(e.target.value)}
                    placeholder="https://mp.weixin.qq.com/s/..."
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>
                <div>
                  <label htmlFor="article-tier" className="block text-[13px] font-medium text-slate-ink mb-1">证据等级</label>
                  <select
                    id="article-tier"
                    name="article_tier"
                    value={articleTier}
                    onChange={(e) => setArticleTier(e.target.value as 'L1' | 'L2' | 'L3' | 'L4')}
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  >
                    <option value="L4">L4 媒体快讯</option>
                    <option value="L3">L3 企业披露</option>
                    <option value="L2">L2 注册与顶刊</option>
                    <option value="L1">L1 官方监管</option>
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor="article-content" className="block text-[13px] font-medium text-slate-ink mb-1">正文 / 核心数据片段 *</label>
                <textarea
                  id="article-content"
                  name="article_content"
                  rows={4}
                  required
                  minLength={5}
                  value={articleContent}
                  onChange={(e) => setArticleContent(e.target.value)}
                  className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="inline-flex items-center gap-2 text-[13px] text-slate-muted cursor-pointer">
                  <input
                    id="article-use-llm"
                    name="article_use_llm"
                    type="checkbox"
                    checked={articleUseLlm}
                    onChange={(e) => setArticleUseLlm(e.target.checked)}
                    className="rounded border-hairline-border text-deep-teal"
                  />
                  <span>调用 LLM 抽取中文要点与 OS / PFS / ORR</span>
                </label>
                <button
                  type="submit"
                  disabled={articleMutation.isPending}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 disabled:opacity-50"
                >
                  <Upload className="w-4 h-4" strokeWidth={1.5} />
                  <span>{articleMutation.isPending ? '提交中...' : '导入图谱'}</span>
                </button>
              </div>
            </form>

            <form onSubmit={(e) => void handleRssSubmit(e)} className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col justify-between gap-4">
              <div className="flex flex-col gap-4">
                <div className="border-b border-hairline-border pb-3">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">标准 RSS / Atom 订阅拉取</h2>
                </div>

                <div>
                  <label htmlFor="rss-url" className="block text-[13px] font-medium text-slate-ink mb-1">RSS / Atom XML 地址 *</label>
                  <input
                    id="rss-url"
                    name="rss_url"
                    type="url"
                    required
                    minLength={8}
                    value={rssUrl}
                    onChange={(e) => setRssUrl(e.target.value)}
                    placeholder="https://www.fiercebiotech.com/rss/xml"
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="rss-source" className="block text-[13px] font-medium text-slate-ink mb-1">信源名称</label>
                    <input
                      id="rss-source"
                      name="rss_source"
                      type="text"
                      value={rssSource}
                      onChange={(e) => setRssSource(e.target.value)}
                      className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                    />
                  </div>
                  <div>
                    <label htmlFor="rss-tier" className="block text-[13px] font-medium text-slate-ink mb-1">证据等级</label>
                    <select
                      id="rss-tier"
                      name="rss_tier"
                      value={rssTier}
                      onChange={(e) => setRssTier(e.target.value as 'L1' | 'L2' | 'L3' | 'L4')}
                      className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                    >
                      <option value="L4">L4 媒体快讯</option>
                      <option value="L3">L3 企业官网披露</option>
                    </select>
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-hairline-border">
                <label className="inline-flex items-center gap-2 text-[13px] text-slate-muted cursor-pointer">
                  <input
                    id="rss-oncology-only"
                    name="rss_oncology_only"
                    type="checkbox"
                    checked={rssOncologyOnly}
                    onChange={(e) => setRssOncologyOnly(e.target.checked)}
                    className="rounded border-hairline-border text-deep-teal"
                  />
                  <span>仅导入命中肿瘤关键词的文章</span>
                </label>
                <button
                  type="submit"
                  disabled={rssMutation.isPending}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-slate-ink text-on-deep-teal text-[13px] font-medium hover:bg-slate-muted disabled:opacity-50"
                >
                  <Rss className="w-4 h-4" strokeWidth={1.5} />
                  <span>{rssMutation.isPending ? '抓取中...' : '立即抓取导入'}</span>
                </button>
              </div>
            </form>
          </section>
        ) : null}

        {/* TAB 3: Pending Drug Review Queue */}
        {activeTab === 'queue' ? (
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">待人工复核药物与代号队列</h2>
            </div>

            {adminOverviewQuery.isLoading ? (
              <TableSkeleton rows={5} cols={4} />
            ) : adminOverviewQuery.isError ? (
              <ErrorState message={adminOverviewQuery.error.message} onRetry={() => void adminOverviewQuery.refetch()} />
            ) : pendingDrugs.length === 0 ? (
              <EmptyState title="当前暂无待复核药物" description="所有已入库抗癌药均已完成别名归并与人工确认。" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-lab-canvas border-b border-hairline-border">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">编号</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">药物名称 / 代号</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">推断模态</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">最高阶段</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">审核操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline-border">
                    {pendingDrugs.map((drug) => (
                      <tr key={drug.id} className="hover:bg-lab-canvas">
                        <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">#{drug.id}</td>
                        <td className="px-4 py-2.5">
                            <Link to={`/drugs/${drug.id}`} className="text-[13px] font-medium text-deep-teal hover:underline">
                              {drug.display_name || drug.canonical_name}
                            </Link>
                        </td>
                        <td className="px-4 py-2.5 text-[13px]">{drug.modality}</td>
                        <td className="px-4 py-2.5 text-[13px]">{drug.highest_phase ?? '—'}</td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={reviewMutation.isPending}
                              onClick={() => void handleReviewDrug(drug.id, 'VERIFIED')}
                              className="px-2.5 py-1 rounded bg-deep-teal text-on-deep-teal text-[12px] font-medium hover:bg-primary-40 disabled:opacity-50"
                            >
                              确认有效
                            </button>
                            <button
                              type="button"
                              disabled={reviewMutation.isPending}
                              onClick={() => void handleReviewDrug(drug.id, 'REJECTED')}
                              className="px-2.5 py-1 rounded bg-panel-white text-error-30 border border-error-90 text-[12px] font-medium hover:bg-error-95 disabled:opacity-50"
                            >
                              标记剔除
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ) : null}

        {/* TAB 3.5: Bilingual Translation Override */}
        {activeTab === 'translations' ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <section className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <div className="flex items-center gap-2 border-b border-hairline-border pb-3">
                <Languages className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                <div>
                  <h2 className="text-[15px] font-semibold text-slate-ink">{t('admin.translations.drugSection')}</h2>
                  <p className="text-[12px] text-slate-muted">{t('admin.translations.subtitle')}</p>
                </div>
              </div>

              <input
                type="search"
                value={drugTransQueryText}
                onChange={(e) => setDrugTransQueryText(e.target.value)}
                placeholder={t('admin.translations.drugSearchPlaceholder')}
                className="rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              />

              <select
                value={selectedTransDrugId ?? ''}
                onChange={(e) => {
                  const nextId = Number(e.target.value) || null;
                  setSelectedTransDrugId(nextId);
                  const found = transDrugsQuery.data?.items.find((d) => d.id === nextId);
                  setEditZhName(found?.zh_name ?? '');
                  setEditZhDesc('');
                }}
                className="rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              >
                <option value="">{t('admin.translations.selectDrug')}</option>
                {(transDrugsQuery.data?.items ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    #{d.id} · {d.canonical_name} {d.zh_name ? `(${d.zh_name})` : ''}
                  </option>
                ))}
              </select>

              <div className="flex flex-col gap-1.5">
                <label className="text-[12px] font-medium text-slate-ink">{t('admin.translations.zhNameLabel')}</label>
                <input
                  type="text"
                  value={editZhName}
                  onChange={(e) => setEditZhName(e.target.value)}
                  className="rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-[12px] font-medium text-slate-ink">{t('admin.translations.zhDescLabel')}</label>
                <textarea
                  rows={3}
                  value={editZhDesc}
                  onChange={(e) => setEditZhDesc(e.target.value)}
                  className="rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                />
              </div>

              <button
                type="button"
                disabled={!selectedTransDrugId || updateDrugTransMutation.isPending}
                onClick={() => {
                  if (!selectedTransDrugId) return;
                  void updateDrugTransMutation
                    .mutateAsync({
                      drugId: selectedTransDrugId,
                      payload: {
                        zh_name: editZhName.trim() || null,
                        zh_description: editZhDesc.trim() || null,
                      },
                    })
                    .then(() => {
                      setNotice(t('admin.translations.drugSaved', { id: selectedTransDrugId }));
                    });
                }}
                className="self-start px-4 py-2 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 disabled:opacity-50"
              >
                {t('admin.translations.saveDrug')}
              </button>
            </section>

            <section className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <div className="flex items-center gap-2 border-b border-hairline-border pb-3">
                <Languages className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                <div>
                  <h2 className="text-[15px] font-semibold text-slate-ink">{t('admin.translations.eventSection')}</h2>
                  <p className="text-[12px] text-slate-muted">{t('admin.translations.subtitle')}</p>
                </div>
              </div>

              <input
                type="search"
                value={eventTransQueryText}
                onChange={(e) => setEventTransQueryText(e.target.value)}
                placeholder={t('admin.translations.eventSearchPlaceholder')}
                className="rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              />

              <select
                value={selectedTransEventId ?? ''}
                onChange={(e) => {
                  const nextId = Number(e.target.value) || null;
                  setSelectedTransEventId(nextId);
                  const found = transEventsQuery.data?.items.find((ev) => ev.id === nextId);
                  setEditEvZhTitle(found?.zh_title ?? '');
                  setEditEvZhSummary(found?.zh_summary ?? '');
                  setEditEvEnTitle(found?.en_title ?? '');
                  setEditEvEnSummary(found?.en_summary ?? '');
                }}
                className="rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              >
                <option value="">{t('admin.translations.selectEvent')}</option>
                {(transEventsQuery.data?.items ?? []).map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    #{ev.id} · {ev.display_title || ev.title}
                  </option>
                ))}
              </select>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="flex flex-col gap-1">
                  <label className="text-[12px] font-medium text-slate-ink">{t('admin.translations.zhTitleLabel')}</label>
                  <input
                    type="text"
                    value={editEvZhTitle}
                    onChange={(e) => setEditEvZhTitle(e.target.value)}
                    className="rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                  />
                </div>
                <div className="flex flex-col gap-1">
                  <label className="text-[12px] font-medium text-slate-ink">{t('admin.translations.enTitleLabel')}</label>
                  <input
                    type="text"
                    value={editEvEnTitle}
                    onChange={(e) => setEditEvEnTitle(e.target.value)}
                    className="rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="flex flex-col gap-1">
                  <label className="text-[12px] font-medium text-slate-ink">{t('admin.translations.zhSummaryLabel')}</label>
                  <textarea
                    rows={3}
                    value={editEvZhSummary}
                    onChange={(e) => setEditEvZhSummary(e.target.value)}
                    className="rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                  />
                </div>
                <div className="flex flex-col gap-1">
                  <label className="text-[12px] font-medium text-slate-ink">{t('admin.translations.enSummaryLabel')}</label>
                  <textarea
                    rows={3}
                    value={editEvEnSummary}
                    onChange={(e) => setEditEvEnSummary(e.target.value)}
                    className="rounded border border-hairline-border bg-panel-white px-3 py-1.5 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                  />
                </div>
              </div>

              <button
                type="button"
                disabled={!selectedTransEventId || updateEventTransMutation.isPending}
                onClick={() => {
                  if (!selectedTransEventId) return;
                  void updateEventTransMutation
                    .mutateAsync({
                      eventId: selectedTransEventId,
                      payload: {
                        zh_title: editEvZhTitle.trim() || null,
                        zh_summary: editEvZhSummary.trim() || null,
                        en_title: editEvEnTitle.trim() || null,
                        en_summary: editEvEnSummary.trim() || null,
                      },
                    })
                    .then(() => {
                      setNotice(t('admin.translations.eventSaved', { id: selectedTransEventId }));
                    });
                }}
                className="self-start px-4 py-2 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 disabled:opacity-50"
              >
                {t('admin.translations.saveEvent')}
              </button>
            </section>
          </div>
        ) : null}

        {/* TAB 4: Anti-Scraping & IP Blacklist */}
        {activeTab === 'security' ? (
          <div className="flex flex-col gap-5">
            {securityOverviewQuery.data ? (
              <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="bg-panel-white border border-hairline-border rounded-lg p-4">
                  <div className="text-[12px] text-slate-muted">反爬与限流防护</div>
                  <div className="mt-1 flex items-center gap-2">
                    <StatusBadge
                      label={securityOverviewQuery.data.config.enabled ? '已开启' : '已关闭'}
                      variant={securityOverviewQuery.data.config.enabled ? 'teal' : 'neutral'}
                    />
                    <span className="text-[12px] text-slate-muted">
                      蜜罐{securityOverviewQuery.data.config.honeypot_enabled ? '开启' : '关闭'}
                    </span>
                  </div>
                </div>

                <div className="bg-panel-white border border-hairline-border rounded-lg p-4">
                  <div className="text-[12px] text-slate-muted">当前活跃黑名单 IP</div>
                  <div className="mt-1 text-[22px] font-semibold font-mono text-slate-ink tabular-nums">
                    {securityOverviewQuery.data.active_blacklist_count}
                  </div>
                </div>

                <div className="bg-panel-white border border-hairline-border rounded-lg p-4">
                  <div className="text-[12px] text-slate-muted">近 24 小时拦截事件</div>
                  <div className="mt-1 text-[22px] font-semibold font-mono text-deep-teal tabular-nums">
                    {securityOverviewQuery.data.events_last_24h}
                  </div>
                </div>

                <div className="bg-panel-white border border-hairline-border rounded-lg p-4">
                  <div className="text-[12px] text-slate-muted">限流与自动拉黑阈值</div>
                  <div className="mt-1 text-[13px] font-mono text-slate-ink">
                    {securityOverviewQuery.data.config.rate_limit_max_requests}次/{securityOverviewQuery.data.config.rate_limit_window_seconds}s · 突发 {securityOverviewQuery.data.config.burst_max_requests}次/{securityOverviewQuery.data.config.burst_window_seconds}s
                  </div>
                  <div className="mt-0.5 text-[12px] text-slate-muted">
                    {securityOverviewQuery.data.config.auto_ban_violation_threshold} 次违规自动封禁
                  </div>
                </div>
              </section>
            ) : null}

            <form
              onSubmit={(e) => void handleManualBanSubmit(e)}
              className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4"
            >
              <div className="border-b border-hairline-border pb-3 flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">手动拉黑 IP</h2>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
                <div>
                  <label htmlFor="ban-ip" className="block text-[13px] font-medium text-slate-ink mb-1">
                    IP 地址 *
                  </label>
                  <input
                    id="ban-ip"
                    name="ban_ip"
                    type="text"
                    required
                    value={banIpInput}
                    onChange={(e) => setBanIpInput(e.target.value)}
                    placeholder="如：203.0.113.10"
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] font-mono"
                  />
                </div>

                <div>
                  <label htmlFor="ban-duration" className="block text-[13px] font-medium text-slate-ink mb-1">
                    封禁时长
                  </label>
                  <select
                    id="ban-duration"
                    name="ban_duration"
                    value={banDuration}
                    onChange={(e) => setBanDuration(e.target.value)}
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  >
                    <option value="3600">1 小时</option>
                    <option value="86400">24 小时</option>
                    <option value="604800">7 天</option>
                    <option value="permanent">永久封禁</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="ban-reason" className="block text-[13px] font-medium text-slate-ink mb-1">
                    封禁原因 *
                  </label>
                  <input
                    id="ban-reason"
                    name="ban_reason"
                    type="text"
                    required
                    value={banReason}
                    onChange={(e) => setBanReason(e.target.value)}
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>

                <div>
                  <button
                    type="submit"
                    disabled={banIpMutation.isPending}
                    className="w-full px-4 py-1.5 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 disabled:opacity-50"
                  >
                    {banIpMutation.isPending ? '提交中...' : '加入黑名单'}
                  </button>
                </div>
              </div>
            </form>

            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">IP 黑名单</h2>
                <label className="inline-flex items-center gap-2 text-[13px] text-slate-muted cursor-pointer">
                  <input
                    id="blacklist-active-only"
                    name="blacklist_active_only"
                    type="checkbox"
                    checked={blacklistActiveOnly}
                    onChange={(e) => setBlacklistActiveOnly(e.target.checked)}
                    className="rounded border-hairline-border text-deep-teal"
                  />
                  <span>仅显示生效中封禁</span>
                </label>
              </div>

              {securityBlacklistQuery.isLoading ? (
                <TableSkeleton rows={4} cols={6} />
              ) : securityBlacklistQuery.isError ? (
                <ErrorState
                  message={securityBlacklistQuery.error.message}
                  onRetry={() => void securityBlacklistQuery.refetch()}
                />
              ) : blacklistItems.length === 0 ? (
                <EmptyState title="暂无黑名单记录" description="触发反爬策略或手动封禁的 IP 将在此展示。" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">IP 地址</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">来源</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">状态</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">封禁原因</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">次数</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">到期时间</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {blacklistItems.map((entry) => (
                        <tr key={entry.id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 font-mono text-[13px] font-medium text-slate-ink">{entry.ip_address}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">{entry.ban_source}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge
                              label={entry.is_active ? '封禁中' : '已解除'}
                              variant={entry.is_active ? 'error' : 'neutral'}
                            />
                          </td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-ink max-w-xs truncate" title={entry.reason}>
                            {entry.reason}
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{entry.ban_count}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                            {entry.expires_at ? entry.expires_at.slice(0, 16).replace('T', ' ') : '永久'}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {entry.is_active ? (
                              <button
                                type="button"
                                disabled={unbanIpMutation.isPending}
                                onClick={() => void handleUnbanIp(entry.ip_address)}
                                className="px-2.5 py-1 rounded bg-panel-white text-deep-teal border border-hairline-border text-[12px] font-medium hover:bg-lab-canvas disabled:opacity-50"
                              >
                                解封
                              </button>
                            ) : (
                              <span className="text-[12px] text-slate-muted">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">近期反爬与拦截日志</h2>
                <span className="text-[12px] text-slate-muted tabular-nums">最近 {securityEvents.length} 条</span>
              </div>

              {securityEventsQuery.isLoading ? (
                <TableSkeleton rows={5} cols={6} />
              ) : securityEventsQuery.isError ? (
                <ErrorState
                  message={securityEventsQuery.error.message}
                  onRetry={() => void securityEventsQuery.refetch()}
                />
              ) : securityEvents.length === 0 ? (
                <EmptyState title="暂无安全拦截日志" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">时间</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">IP 地址</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">事件类型</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">动作</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">请求路径</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">详情</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {securityEvents.map((ev) => (
                        <tr key={ev.id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 font-mono text-[12px] text-slate-muted tabular-nums">
                            {ev.created_at.slice(0, 19).replace('T', ' ')}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-ink">{ev.ip_address}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge
                              label={ev.event_type}
                              variant={
                                ev.event_type === 'AUTO_BAN' || ev.event_type === 'HONEYPOT'
                                  ? 'error'
                                  : ev.event_type === 'MANUAL_UNBAN'
                                    ? 'teal'
                                    : 'warning'
                              }
                            />
                          </td>
                          <td className="px-4 py-2.5 text-[12px] font-mono text-slate-muted">{ev.action}</td>
                          <td className="px-4 py-2.5 font-mono text-[12px] text-slate-ink">{ev.method} {ev.path}</td>
                          <td className="px-4 py-2.5 text-[12px] text-slate-muted max-w-xs truncate" title={ev.detail ?? ''}>
                            {ev.detail ?? '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        ) : null}
      </main>
    </WorkbenchLayout>
  );
}
