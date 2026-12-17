import { useQueryClient } from '@tanstack/react-query';
import { ExternalLink, Search, Sparkles } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getSeverityVariant, type BadgeVariant } from '../components/ui/statusVariants';
import { prefetchAiddPapers, useAiddPapers, useRadarEvents } from '../hooks/usePharmQueries';
import { formatDate, formatNumber, getEventTypeLabel } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';
import type { AiddPaperOut, RdEventSummary } from '../types/api';

type ActiveTab = 'papers' | 'industry' | 'resources';
type PubFilter = 'ALL' | 'PEER' | 'PREPRINT';
type SortMode = 'score' | 'recent';

const SUBTOPIC_KEYS = [
  'aidd_molecule_gen',
  'aidd_protein_design',
  'aidd_structure_pred',
  'aidd_docking_affinity',
  'aidd_admet_tox',
  'aidd_retrosynthesis',
  'aidd_target_discovery',
  'aidd_phenotypic_imaging',
  'aidd_clinical_ai',
  'aidd_bio_foundation',
] as const;

const SOURCE_GROUP_KEYS = ['', 'arxiv', 'biorxiv', 'medrxiv', 'journal'] as const;

interface CuratedResource {
  name: string;
  category: string;
  description: string;
  url: string;
  internalRoute?: { to: string; label: string };
}

function getCuratedResources(locale: 'zh' | 'en'): ReadonlyArray<CuratedResource> {
  if (locale === 'en') {
    return [
      {
        name: 'Open Targets Platform',
        category: 'Target & Disease Evidence',
        description:
          'Integrates 23 public data sources for target-disease associations, tractability (SM/AB/PR/OC), and safety liabilities.',
        url: 'https://platform.opentargets.org/',
        internalRoute: { to: '/targets', label: 'Open Target Workbench' },
      },
      {
        name: 'TTD (Therapeutic Target Database)',
        category: 'Target & Drug Context',
        description:
          'Catalogs therapeutic targets with clinical/approved drugs and historical indications.',
        url: 'https://idrblab.net/ttd/',
        internalRoute: { to: '/targets', label: 'View Target Stages' },
      },
      {
        name: 'awesome-AIDD',
        category: 'Open Curated List',
        description:
          'Community-maintained index of AIDD reviews, molecular representations, structure prediction, and benchmarks (e.g., DrugOOD).',
        url: 'https://github.com/daiyun02211/awesome-AIDD',
      },
      {
        name: 'Therapeutics Data Commons (TDC)',
        category: 'ML Drug Discovery Benchmarks',
        description:
          'Standardized evaluation datasets and public leaderboards for ADMET, DTI affinity, generation, and retrosynthesis.',
        url: 'https://tdcommons.ai/',
      },
      {
        name: 'AIDD Idea Atlas',
        category: 'Research Topic Map',
        description:
          'Open research map for AI drug discovery scientists covering topic breakdowns and entry points.',
        url: 'https://aiddea.minddanceai.com/',
      },
      {
        name: 'EU AIDD Project',
        category: 'EU Research Consortium',
        description:
          'European Union AIDD doctoral training network providing cheminformatics & deep learning papers and open-source code.',
        url: 'https://aidd.ochem.eu/',
      },
    ];
  }
  return [
    {
      name: 'Open Targets Platform',
      category: '靶点与疾病证据库',
      description:
        '整合 23 个公共数据源的靶点-疾病关联、可成药性（SM/AB/PR/OC）与安全警示，已接入 PharmRadar 靶点工作台。',
      url: 'https://platform.opentargets.org/',
      internalRoute: { to: '/targets', label: '打开本地靶点工作台' },
    },
    {
      name: 'TTD (Therapeutic Target Database)',
      category: '治疗靶点与药物开发上下文',
      description:
        '收录治疗靶点与在研/获批药物及适应症历史，回答靶点是否曾进入临床或上市开发阶段。',
      url: 'https://idrblab.net/ttd/',
      internalRoute: { to: '/targets', label: '查看靶点成药阶段' },
    },
    {
      name: 'awesome-AIDD',
      category: '开源清单与知识库',
      description:
        'GitHub 社区维护的 AIDD 综述、分子表示、蛋白结构预测、结合位点预测与数据集/基准导航（如 DrugOOD）。',
      url: 'https://github.com/daiyun02211/awesome-AIDD',
    },
    {
      name: 'Therapeutics Data Commons (TDC)',
      category: '机器学习药物发现基准',
      description:
        '涵盖 ADMET、DTI 结合亲和力、分子生成与逆合成等标准化评估数据集与公开排行榜。',
      url: 'https://tdcommons.ai/',
    },
    {
      name: 'AIDD Idea Atlas',
      category: '研究选题图谱',
      description:
        '面向 AI 药物发现科研人员的公开免费选题图谱，覆盖多方向课题拆解与研究切入点梳理。',
      url: 'https://aiddea.minddanceai.com/',
    },
    {
      name: 'EU AIDD Project',
      category: '欧盟研究联盟与开源工具',
      description:
        '欧盟 AIDD 博士培养与科研项目官网，提供化学信息学与深度学习药物发现专刊论文及开源代码库。',
      url: 'https://aidd.ochem.eu/',
    },
  ];
}

function getScoreVariant(score: number): BadgeVariant {
  if (score >= 70) return 'teal';
  if (score >= 50) return 'info';
  return 'neutral';
}

export function AiddFrontierPage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<ActiveTab>('papers');
  const [rawSearch, setRawSearch] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [isComposing, setIsComposing] = useState(false);
  const [subtopic, setSubtopic] = useState('');
  const [sourceGroup, setSourceGroup] = useState('');
  const [pubFilter, setPubFilter] = useState<PubFilter>('ALL');
  const [oncologyOnly, setOncologyOnly] = useState(false);
  const [sortMode, setSortMode] = useState<SortMode>('score');
  const [selectedId, setSelectedId] = useState<number | null>(null);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => setDebouncedQ(rawSearch.trim()), 240);
    return () => window.clearTimeout(timer);
  }, [rawSearch, isComposing]);

  const isPreprintParam =
    pubFilter === 'PREPRINT' ? true : pubFilter === 'PEER' ? false : undefined;

  const papersQuery = useAiddPapers({
    q: debouncedQ || undefined,
    subtopic: subtopic || undefined,
    sourceGroup: sourceGroup || undefined,
    isPreprint: isPreprintParam,
    oncologyOnly,
    sort: sortMode,
    limit: 50,
  });

  const industryQuery = useRadarEvents({
    aiPharmaOnly: true,
    limit: 30,
  });

  useEffect(() => {
    if (!papersQuery.isSuccess) return;
    let idleId: number | null = null;
    const prewarm = () => {
      for (const key of SOURCE_GROUP_KEYS) {
        if (key === sourceGroup) continue;
        prefetchAiddPapers(queryClient, locale, {
          q: debouncedQ || undefined,
          subtopic: subtopic || undefined,
          sourceGroup: key || undefined,
          isPreprint: isPreprintParam,
          oncologyOnly,
          sort: sortMode,
          limit: 50,
        });
      }
    };
    const timer = window.setTimeout(() => {
      if (typeof window.requestIdleCallback === 'function') {
        idleId = window.requestIdleCallback(prewarm);
      } else {
        prewarm();
      }
    }, 600);

    return () => {
      window.clearTimeout(timer);
      if (idleId !== null && typeof window.cancelIdleCallback === 'function') {
        window.cancelIdleCallback(idleId);
      }
    };
  }, [
    papersQuery.isSuccess,
    queryClient,
    locale,
    debouncedQ,
    subtopic,
    sourceGroup,
    isPreprintParam,
    oncologyOnly,
    sortMode,
  ]);

  const subtopicCountMap = useMemo(() => {
    const map: Record<string, number> = {};
    for (const item of papersQuery.data?.subtopic_counts ?? []) {
      map[item.key] = item.count;
    }
    return map;
  }, [papersQuery.data?.subtopic_counts]);

  const papers = papersQuery.data?.items ?? [];
  const selectedPaper: AiddPaperOut | null =
    papers.find((p) => p.id === selectedId) ?? papers[0] ?? null;

  const industryEvents = industryQuery.data?.items ?? [];
  const curatedResources = getCuratedResources(locale);

  const getSubtopicLabel = (key: string) => {
    const full = `aidd.subtopics.${key}`;
    const label = t(full);
    return label === full ? key : label;
  };

  const resolvePaperTitle = (paper: AiddPaperOut) =>
    paper.display_title || (locale === 'zh' ? paper.zh_title || paper.title : paper.en_title || paper.title);

  const resolvePaperSummary = (paper: AiddPaperOut) =>
    paper.display_summary || (locale === 'zh' ? paper.zh_summary : paper.en_summary) || paper.abstract || null;

  const resolveEventTitle = (ev: RdEventSummary) =>
    ev.display_title || (locale === 'zh' ? ev.zh_title || ev.title : ev.en_title || ev.title);

  const resolveEventSummary = (ev: RdEventSummary) =>
    ev.display_summary || (locale === 'zh' ? ev.zh_summary : ev.en_summary) || null;

  return (
    <WorkbenchLayout
      title={t('aidd.title')}
      subtitle={t('aidd.subtitle')}
      actions={
        <div className="hidden xl:flex items-center gap-2 text-[12px] text-slate-muted font-mono">
          <span>{t('aidd.indexedCount')}</span>
          <span className="px-2 py-0.5 rounded bg-lab-canvas border border-hairline-border text-slate-ink">
            {papersQuery.data?.total !== undefined ? formatNumber(papersQuery.data.total, locale) : '—'}
          </span>
        </div>
      }
    >
      {/* Top Tab Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 pt-2 flex flex-wrap items-center gap-2">
        {[
          { id: 'papers' as const, label: t('aidd.tabs.papers') },
          { id: 'industry' as const, label: t('aidd.tabs.industry') },
          { id: 'resources' as const, label: t('aidd.tabs.resources') },
        ].map((tab) => {
          const isCurrent = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isCurrent}
              onClick={() => setActiveTab(tab.id)}
              className={`px-3 py-2 text-[13px] font-medium border-b-2 transition-colors duration-150 ease-out ${
                isCurrent
                  ? 'border-deep-teal text-deep-teal'
                  : 'border-transparent text-slate-muted hover:text-slate-ink'
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {activeTab === 'papers' ? (
        <>
          {/* Subtopic Pills Bar */}
          <div
            className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-2.5 flex flex-wrap items-center gap-1.5"
            role="group"
            aria-label={t('aidd.subtopicAria')}
          >
            <button
              type="button"
              onClick={() => setSubtopic('')}
              onMouseEnter={() =>
                prefetchAiddPapers(queryClient, locale, {
                  q: debouncedQ || undefined,
                  subtopic: undefined,
                  sourceGroup: sourceGroup || undefined,
                  isPreprint: isPreprintParam,
                  oncologyOnly,
                  sort: sortMode,
                  limit: 50,
                })
              }
              className={`px-2.5 py-1 rounded-full text-[12px] font-medium border transition-colors duration-150 ease-out ${
                subtopic === ''
                  ? 'bg-deep-teal text-on-deep-teal border-deep-teal'
                  : 'bg-lab-canvas text-slate-ink border-hairline-border hover:border-deep-teal'
              }`}
            >
              {t('aidd.allSubtopics')}
            </button>
            {SUBTOPIC_KEYS.map((key) => {
              const count = subtopicCountMap[key] ?? 0;
              const active = subtopic === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setSubtopic(active ? '' : key)}
                  onMouseEnter={() =>
                    prefetchAiddPapers(queryClient, locale, {
                      q: debouncedQ || undefined,
                      subtopic: active ? undefined : key,
                      sourceGroup: sourceGroup || undefined,
                      isPreprint: isPreprintParam,
                      oncologyOnly,
                      sort: sortMode,
                      limit: 50,
                    })
                  }
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[12px] font-medium border transition-colors duration-150 ease-out ${
                    active
                      ? 'bg-deep-teal text-on-deep-teal border-deep-teal'
                      : 'bg-lab-canvas text-slate-ink border-hairline-border hover:border-deep-teal'
                  }`}
                >
                  <span>{getSubtopicLabel(key)}</span>
                  <span
                    className={`font-mono text-[11px] tabular-nums ${
                      active ? 'text-on-deep-teal/80' : 'text-slate-muted'
                    }`}
                  >
                    {count}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Filter Bar */}
          <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center gap-3">
            <div className="relative min-w-[200px] flex-1 max-w-xs">
              <Search
                className="w-4 h-4 text-slate-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
                strokeWidth={1.5}
              />
              <input
                id="aidd-search"
                name="aidd_search"
                type="search"
                value={rawSearch}
                onChange={(e) => setRawSearch(e.target.value)}
                onCompositionStart={() => setIsComposing(true)}
                onCompositionEnd={(e) => {
                  setIsComposing(false);
                  setDebouncedQ(e.currentTarget.value.trim());
                }}
                placeholder={t('aidd.searchPlaceholder')}
                aria-label={t('aidd.searchAria')}
                className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
              />
            </div>

            <div
              className="inline-flex flex-wrap items-center rounded border border-hairline-border bg-lab-canvas p-0.5 gap-0.5"
              role="group"
              aria-label={t('aidd.sourceAria')}
            >
              {SOURCE_GROUP_KEYS.map((key) => (
                <button
                  key={key || 'all'}
                  type="button"
                  onClick={() => setSourceGroup(key)}
                  onMouseEnter={() =>
                    prefetchAiddPapers(queryClient, locale, {
                      q: debouncedQ || undefined,
                      subtopic: subtopic || undefined,
                      sourceGroup: key || undefined,
                      isPreprint: isPreprintParam,
                      oncologyOnly,
                      sort: sortMode,
                      limit: 50,
                    })
                  }
                  onFocus={() =>
                    prefetchAiddPapers(queryClient, locale, {
                      q: debouncedQ || undefined,
                      subtopic: subtopic || undefined,
                      sourceGroup: key || undefined,
                      isPreprint: isPreprintParam,
                      oncologyOnly,
                      sort: sortMode,
                      limit: 50,
                    })
                  }
                  className={`px-2.5 py-1 rounded-sm text-[12px] font-medium transition-colors duration-150 ease-out ${
                    sourceGroup === key
                      ? 'bg-deep-teal text-on-deep-teal'
                      : 'text-slate-muted hover:text-slate-ink'
                  }`}
                >
                  {t(`aidd.sourceGroups.${key || 'all'}`)}
                </button>
              ))}
            </div>

            <select
              id="aidd-pub-filter"
              name="pub_filter"
              aria-label={t('aidd.pubTypeAria')}
              value={pubFilter}
              onChange={(e) => setPubFilter(e.target.value as PubFilter)}
              className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
            >
              <option value="ALL">{t('aidd.pubAll')}</option>
              <option value="PEER">{t('aidd.pubPeer')}</option>
              <option value="PREPRINT">{t('aidd.pubPreprint')}</option>
            </select>

            <label className="inline-flex items-center gap-2 text-[13px] text-slate-ink cursor-pointer select-none">
              <input
                id="aidd-oncology-only"
                name="oncology_only"
                type="checkbox"
                checked={oncologyOnly}
                onChange={(e) => setOncologyOnly(e.target.checked)}
                className="rounded border-hairline-border text-deep-teal focus:ring-deep-teal"
              />
              <span>{t('aidd.oncologyOnly')}</span>
            </label>

            <select
              id="aidd-sort-mode"
              name="sort_mode"
              aria-label={t('aidd.sortAria')}
              value={sortMode}
              onChange={(e) => setSortMode(e.target.value as SortMode)}
              className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
            >
              <option value="score">{t('aidd.sortScore')}</option>
              <option value="recent">{t('aidd.sortRecent')}</option>
            </select>

            <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
              {t('aidd.totalPapers', { total: formatNumber(papersQuery.data?.total ?? 0, locale) })}
            </span>
          </div>

          {/* Split Workspace */}
          <div className="flex-1 flex flex-col xl:flex-row min-h-0">
            <main className="flex-1 min-w-0 p-4 lg:p-6 flex flex-col gap-3">
              {papersQuery.isLoading ? (
                <div className="bg-panel-white border border-hairline-border rounded-lg">
                  <TableSkeleton rows={6} cols={3} />
                </div>
              ) : papersQuery.isError ? (
                <div className="bg-panel-white border border-hairline-border rounded-lg">
                  <ErrorState
                    message={papersQuery.error instanceof Error ? papersQuery.error.message : t('common.errorTitle')}
                    onRetry={() => void papersQuery.refetch()}
                  />
                </div>
              ) : papers.length === 0 ? (
                <div className="bg-panel-white border border-hairline-border rounded-lg">
                  <EmptyState
                    title={t('aidd.emptyPapersTitle')}
                    description={t('aidd.emptyPapersDesc')}
                  />
                </div>
              ) : (
                papers.map((paper) => {
                  const active = selectedPaper?.id === paper.id;
                  const summary = resolvePaperSummary(paper);
                  return (
                    <article
                      key={paper.id}
                      onClick={() => setSelectedId(paper.id)}
                      className={`p-4 rounded-lg border cursor-pointer flex flex-col gap-2 transition-colors duration-150 ease-out ${
                        active
                          ? 'bg-light-primary-container border-primary-90'
                          : 'bg-panel-white border-hairline-border hover:border-deep-teal'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <StatusBadge
                            label={t('aidd.scoreBadge', { score: paper.aidd_score })}
                            variant={getScoreVariant(paper.aidd_score)}
                          />
                          <StatusBadge label={paper.source_name} variant="neutral" />
                          <StatusBadge
                            label={paper.is_preprint ? t('aidd.pubPreprint') : t('aidd.pubPeer')}
                            variant={paper.is_preprint ? 'neutral' : 'info'}
                          />
                          {paper.has_oncology_context ? (
                            <StatusBadge label={t('aidd.oncologyBadge')} variant="warning" />
                          ) : null}
                        </div>
                        <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                          {formatDate(paper.published_at, locale)}
                        </span>
                      </div>

                      <h2 className="text-[15px] font-semibold text-slate-ink leading-snug">
                        {resolvePaperTitle(paper)}
                      </h2>

                      {summary ? (
                        <p className="text-[13px] text-slate-muted line-clamp-2">{summary}</p>
                      ) : null}

                      {paper.aidd_subtopics.length > 0 ? (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {paper.aidd_subtopics.map((topic) => (
                            <span
                              key={topic}
                              className="px-2 py-0.5 rounded bg-lab-canvas border border-hairline-border text-[11px] text-slate-muted"
                            >
                              {getSubtopicLabel(topic)}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </article>
                  );
                })
              )}
            </main>

            {/* Right Detail Drawer */}
            <aside className="w-full xl:w-[360px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border p-5 flex flex-col gap-4">
              {selectedPaper ? (
                <>
                  <header className="border-b border-hairline-border pb-4 flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge
                          label={t('aidd.scoreBadge', { score: selectedPaper.aidd_score })}
                          variant={getScoreVariant(selectedPaper.aidd_score)}
                        />
                        <StatusBadge
                          label={selectedPaper.is_preprint ? t('aidd.pubPreprint') : t('aidd.pubPeer')}
                          variant={selectedPaper.is_preprint ? 'neutral' : 'info'}
                        />
                        <StatusBadge label={selectedPaper.evidence_tier} variant="neutral" />
                      </div>
                      <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                        {formatDate(selectedPaper.published_at, locale)}
                      </span>
                    </div>
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                      {resolvePaperTitle(selectedPaper)}
                    </h2>
                    {resolvePaperTitle(selectedPaper) !== selectedPaper.title ? (
                      <p className="text-[12px] text-slate-muted">{selectedPaper.title}</p>
                    ) : null}
                    <div className="text-[12px] text-slate-muted flex flex-col gap-0.5">
                      <span>{selectedPaper.source_name}</span>
                      {selectedPaper.authors ? (
                        <span className="line-clamp-2">{selectedPaper.authors}</span>
                      ) : null}
                      {selectedPaper.doi ? (
                        <span className="font-mono">DOI: {selectedPaper.doi}</span>
                      ) : null}
                    </div>
                  </header>

                  {selectedPaper.aidd_subtopics.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {selectedPaper.aidd_subtopics.map((topic) => (
                        <StatusBadge key={topic} label={getSubtopicLabel(topic)} variant="teal" />
                      ))}
                    </div>
                  ) : null}

                  <div className="flex flex-col gap-2">
                    <span className="text-[13px] font-semibold text-deep-teal">{t('aidd.summaryHeading')}</span>
                    <p className="text-[13px] text-slate-ink leading-relaxed p-3 rounded bg-lab-canvas border border-hairline-border max-h-72 overflow-y-auto">
                      {resolvePaperSummary(selectedPaper) || t('aidd.noAbstract')}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-hairline-border">
                    {selectedPaper.url ? (
                      <a
                        href={selectedPaper.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:opacity-90"
                      >
                        <span>{t('common.viewOriginal')}</span>
                        <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                      </a>
                    ) : null}
                    <Link
                      to="/targets"
                      className="text-[13px] font-medium text-deep-teal hover:underline"
                    >
                      {t('nav.targets')} ↗
                    </Link>
                    <Link
                      to="/radar"
                      className="text-[13px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                    >
                      {t('nav.radar')} ↗
                    </Link>
                  </div>
                </>
              ) : (
                <EmptyState
                  title={t('aidd.unselectedTitle')}
                  description={t('aidd.unselectedDesc')}
                />
              )}
            </aside>
          </div>
        </>
      ) : activeTab === 'industry' ? (
        <main className="flex-1 p-4 lg:p-6 flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3 bg-panel-white border border-hairline-border rounded-lg px-4 py-3">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
              <span className="text-[14px] font-semibold text-slate-ink">
                {t('aidd.industry.title')}
              </span>
            </div>
            <Link to="/radar" className="text-[13px] font-medium text-deep-teal hover:underline">
              {t('dashboard.radarLink')}
            </Link>
          </div>

          {industryQuery.isLoading ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <TableSkeleton rows={5} cols={3} />
            </div>
          ) : industryQuery.isError ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <ErrorState
                message={industryQuery.error instanceof Error ? industryQuery.error.message : t('common.errorTitle')}
                onRetry={() => void industryQuery.refetch()}
              />
            </div>
          ) : industryEvents.length === 0 ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <EmptyState title={t('aidd.industry.emptyTitle')} description={t('aidd.industry.emptyDesc')} />
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              {industryEvents.map((ev) => {
                const summary = resolveEventSummary(ev);
                return (
                <article
                  key={ev.id}
                  className="bg-panel-white border border-hairline-border rounded-lg p-4 flex flex-col gap-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge
                        label={`${getEventTypeLabel(t, ev.event_type)} · ${ev.severity}`}
                        variant={getSeverityVariant(ev.severity)}
                      />
                      <StatusBadge label={ev.evidence_tier} variant="neutral" />
                      {ev.is_ai_pharma ? <StatusBadge label={t('common.aiPharma')} variant="teal" /> : null}
                      {ev.ai_tags.includes('ai_bd_deal') ? (
                        <StatusBadge label={t('common.aiBd')} variant="info" />
                      ) : null}
                    </div>
                    <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                      {formatDate(ev.event_date ?? ev.updated_at, locale)}
                    </span>
                  </div>

                  <h3 className="text-[15px] font-semibold text-slate-ink">
                    {resolveEventTitle(ev)}
                  </h3>
                  {summary ? (
                    <p className="text-[13px] text-slate-muted line-clamp-3">{summary}</p>
                  ) : null}

                  <div className="flex flex-wrap items-center gap-3 pt-1 mt-auto">
                    {ev.drug_id ? (
                      <Link
                        to={`/drugs/${ev.drug_id}`}
                        className="text-[12px] font-medium text-deep-teal hover:underline"
                      >
                        {t('aidd.industry.viewDrug', { id: ev.drug_id })}
                      </Link>
                    ) : null}
                    {ev.source_url ? (
                      <a
                        href={ev.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[12px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                      >
                        <span>{t('common.originalSource')}</span>
                        <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                      </a>
                    ) : null}
                  </div>
                </article>
                );
              })}
            </div>
          )}
        </main>
      ) : (
        <main className="flex-1 p-4 lg:p-6 flex flex-col gap-4">
          <div className="bg-panel-white border border-hairline-border rounded-lg px-4 py-3">
            <h2 className="text-[14px] font-semibold text-slate-ink">
              {t('aidd.resources.title')}
            </h2>
            <p className="text-[13px] text-slate-muted mt-0.5">
              {t('aidd.resources.subtitle')}
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {curatedResources.map((res) => (
              <article
                key={res.name}
                className="bg-panel-white border border-hairline-border rounded-lg p-4 flex flex-col gap-2.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-[15px] font-semibold text-slate-ink">{res.name}</h3>
                  <StatusBadge label={res.category} variant="info" />
                </div>
                <p className="text-[13px] text-slate-muted leading-relaxed flex-1">
                  {res.description}
                </p>
                <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-hairline-border">
                  <a
                    href={res.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-[13px] font-medium text-deep-teal hover:underline"
                  >
                    <span>{t('aidd.resources.visitSite')}</span>
                    <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                  </a>
                  {res.internalRoute ? (
                    <Link
                      to={res.internalRoute.to}
                      className="text-[13px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                    >
                      {res.internalRoute.label} ↗
                    </Link>
                  ) : null}
                </div>
              </article>
            ))}
          </div>
        </main>
      )}
    </WorkbenchLayout>
  );
}
