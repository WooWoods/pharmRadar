import { ExternalLink, Search, Sparkles } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getSeverityVariant, type BadgeVariant } from '../components/ui/statusVariants';
import { useAiddPapers, useRadarEvents } from '../hooks/usePharmQueries';
import type { AiddPaperOut } from '../types/api';

type ActiveTab = 'papers' | 'industry' | 'resources';
type PubFilter = 'ALL' | 'PEER' | 'PREPRINT';
type SortMode = 'score' | 'recent';

const SUBTOPIC_OPTIONS: ReadonlyArray<{ key: string; label: string }> = [
  { key: 'aidd_molecule_gen', label: '分子生成' },
  { key: 'aidd_protein_design', label: '蛋白/抗体设计' },
  { key: 'aidd_structure_pred', label: '结构预测' },
  { key: 'aidd_docking_affinity', label: '对接与亲和力' },
  { key: 'aidd_admet_tox', label: 'ADMET/毒理' },
  { key: 'aidd_retrosynthesis', label: '逆合成' },
  { key: 'aidd_target_discovery', label: '靶点发现' },
  { key: 'aidd_phenotypic_imaging', label: '表型/影像' },
  { key: 'aidd_clinical_ai', label: '临床试验 AI' },
  { key: 'aidd_bio_foundation', label: '生物大模型' },
];

const SUBTOPIC_LABEL_MAP: Record<string, string> = Object.fromEntries(
  SUBTOPIC_OPTIONS.map((item) => [item.key, item.label]),
);

const SOURCE_GROUP_FILTERS: ReadonlyArray<{ id: string; label: string }> = [
  { id: '', label: '全部来源' },
  { id: 'arxiv', label: 'arXiv' },
  { id: 'biorxiv', label: 'bioRxiv' },
  { id: 'medrxiv', label: 'medRxiv' },
  { id: 'journal', label: '权威期刊' },
];

interface CuratedResource {
  name: string;
  category: string;
  description: string;
  url: string;
  internalRoute?: { to: string; label: string };
}

const CURATED_RESOURCES: ReadonlyArray<CuratedResource> = [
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

function getScoreVariant(score: number): BadgeVariant {
  if (score >= 70) return 'teal';
  if (score >= 50) return 'info';
  return 'neutral';
}

function getSubtopicLabel(key: string): string {
  return SUBTOPIC_LABEL_MAP[key] ?? key;
}

export function AiddFrontierPage() {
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

  return (
    <WorkbenchLayout
      title="AIDD 前沿情报工作台"
      subtitle="每日聚合 arXiv / bioRxiv / medRxiv 与权威期刊的 AI 药物发现文献、产业动态与开源基准"
      actions={
        <div className="hidden xl:flex items-center gap-2 text-[12px] text-slate-muted font-mono">
          <span>已收录 AIDD 文献：</span>
          <span className="px-2 py-0.5 rounded bg-lab-canvas border border-hairline-border text-slate-ink">
            {papersQuery.data?.total ?? '—'}
          </span>
        </div>
      }
    >
      {/* Top Tab Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 pt-2 flex flex-wrap items-center gap-2">
        {[
          { id: 'papers' as const, label: '论文简报' },
          { id: 'industry' as const, label: 'AI 制药动态与 BD' },
          { id: 'resources' as const, label: '开源基准与知识库' },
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
            aria-label="AIDD 子方向筛选"
          >
            <button
              type="button"
              onClick={() => setSubtopic('')}
              className={`px-2.5 py-1 rounded-full text-[12px] font-medium border transition-colors duration-150 ease-out ${
                subtopic === ''
                  ? 'bg-deep-teal text-on-deep-teal border-deep-teal'
                  : 'bg-lab-canvas text-slate-ink border-hairline-border hover:border-deep-teal'
              }`}
            >
              全部方向
            </button>
            {SUBTOPIC_OPTIONS.map((opt) => {
              const count = subtopicCountMap[opt.key] ?? 0;
              const active = subtopic === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setSubtopic(active ? '' : opt.key)}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[12px] font-medium border transition-colors duration-150 ease-out ${
                    active
                      ? 'bg-deep-teal text-on-deep-teal border-deep-teal'
                      : 'bg-lab-canvas text-slate-ink border-hairline-border hover:border-deep-teal'
                  }`}
                >
                  <span>{opt.label}</span>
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
                placeholder="搜索论文标题、摘要或作者..."
                aria-label="搜索 AIDD 文献"
                className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
              />
            </div>

            <div
              className="inline-flex flex-wrap items-center rounded border border-hairline-border bg-lab-canvas p-0.5 gap-0.5"
              role="group"
              aria-label="来源分组筛选"
            >
              {SOURCE_GROUP_FILTERS.map((opt) => (
                <button
                  key={opt.id || 'all'}
                  type="button"
                  onClick={() => setSourceGroup(opt.id)}
                  className={`px-2.5 py-1 rounded-sm text-[12px] font-medium transition-colors duration-150 ease-out ${
                    sourceGroup === opt.id
                      ? 'bg-deep-teal text-on-deep-teal'
                      : 'text-slate-muted hover:text-slate-ink'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <select
              id="aidd-pub-filter"
              name="pub_filter"
              aria-label="出版类型筛选"
              value={pubFilter}
              onChange={(e) => setPubFilter(e.target.value as PubFilter)}
              className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
            >
              <option value="ALL">全部类型</option>
              <option value="PEER">同行评审</option>
              <option value="PREPRINT">预印本</option>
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
              <span>仅看肿瘤相关</span>
            </label>

            <select
              id="aidd-sort-mode"
              name="sort_mode"
              aria-label="排序方式"
              value={sortMode}
              onChange={(e) => setSortMode(e.target.value as SortMode)}
              className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
            >
              <option value="score">按相关度评分</option>
              <option value="recent">按发布时间</option>
            </select>

            <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
              共 {papersQuery.data?.total ?? 0} 篇文献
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
                    message={
                      papersQuery.error instanceof Error
                        ? papersQuery.error.message
                        : 'AIDD 文献加载失败'
                    }
                    onRetry={() => void papersQuery.refetch()}
                  />
                </div>
              ) : papers.length === 0 ? (
                <div className="bg-panel-white border border-hairline-border rounded-lg">
                  <EmptyState
                    title="未检索到匹配的 AIDD 文献"
                    description="请调整子方向、来源或检索词；也可运行 `sync aidd-papers` 拉取最新预印本与期刊。"
                  />
                </div>
              ) : (
                papers.map((paper) => {
                  const active = selectedPaper?.id === paper.id;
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
                            label={`评分 ${paper.aidd_score}`}
                            variant={getScoreVariant(paper.aidd_score)}
                          />
                          <StatusBadge label={paper.source_name} variant="neutral" />
                          <StatusBadge
                            label={paper.is_preprint ? '预印本' : '同行评审'}
                            variant={paper.is_preprint ? 'neutral' : 'info'}
                          />
                          {paper.has_oncology_context ? (
                            <StatusBadge label="肿瘤相关" variant="warning" />
                          ) : null}
                        </div>
                        <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                          {paper.published_at ? paper.published_at.slice(0, 10) : '—'}
                        </span>
                      </div>

                      <h2 className="text-[15px] font-semibold text-slate-ink leading-snug">
                        {paper.zh_title || paper.title}
                      </h2>

                      {paper.zh_summary || paper.abstract ? (
                        <p className="text-[13px] text-slate-muted line-clamp-2">
                          {paper.zh_summary || paper.abstract}
                        </p>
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
                          label={`评分 ${selectedPaper.aidd_score}`}
                          variant={getScoreVariant(selectedPaper.aidd_score)}
                        />
                        <StatusBadge
                          label={selectedPaper.is_preprint ? '预印本' : '同行评审'}
                          variant={selectedPaper.is_preprint ? 'neutral' : 'info'}
                        />
                        <StatusBadge label={selectedPaper.evidence_tier} variant="neutral" />
                      </div>
                      <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                        {selectedPaper.published_at
                          ? selectedPaper.published_at.slice(0, 10)
                          : '—'}
                      </span>
                    </div>
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                      {selectedPaper.zh_title || selectedPaper.title}
                    </h2>
                    {selectedPaper.zh_title && selectedPaper.zh_title !== selectedPaper.title ? (
                      <p className="text-[12px] text-slate-muted">{selectedPaper.title}</p>
                    ) : null}
                    <div className="text-[12px] text-slate-muted flex flex-col gap-0.5">
                      <span>来源：{selectedPaper.source_name}</span>
                      {selectedPaper.authors ? (
                        <span className="line-clamp-2">作者：{selectedPaper.authors}</span>
                      ) : null}
                      {selectedPaper.doi ? (
                        <span className="font-mono">DOI: {selectedPaper.doi}</span>
                      ) : null}
                    </div>
                  </header>

                  {selectedPaper.aidd_subtopics.length > 0 ? (
                    <div className="flex flex-col gap-1.5">
                      <span className="text-[12px] font-semibold text-deep-teal">覆盖子方向</span>
                      <div className="flex flex-wrap gap-1.5">
                        {selectedPaper.aidd_subtopics.map((topic) => (
                          <StatusBadge key={topic} label={getSubtopicLabel(topic)} variant="teal" />
                        ))}
                      </div>
                    </div>
                  ) : null}

                  <div className="flex flex-col gap-2">
                    <span className="text-[13px] font-semibold text-deep-teal">摘要与研究要点</span>
                    <p className="text-[13px] text-slate-ink leading-relaxed p-3 rounded bg-lab-canvas border border-hairline-border max-h-72 overflow-y-auto">
                      {selectedPaper.abstract ||
                        selectedPaper.zh_summary ||
                        '暂无摘要详情，请点击下方原始论文链接查看全文。'}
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
                        <span>查看原始论文</span>
                        <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                      </a>
                    ) : null}
                    <Link
                      to="/targets"
                      className="text-[13px] font-medium text-deep-teal hover:underline"
                    >
                      靶点竞争格局 ↗
                    </Link>
                    <Link
                      to="/radar"
                      className="text-[13px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                    >
                      研发预警雷达 ↗
                    </Link>
                  </div>
                </>
              ) : (
                <EmptyState
                  title="未选中 AIDD 文献"
                  description="点击左侧文献卡片查看摘要、子方向标签与原文出处。"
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
                AI 制药与 TechBio 产业动态（BD / 合作 / 管线进展）
              </span>
            </div>
            <Link to="/radar" className="text-[13px] font-medium text-deep-teal hover:underline">
              前往完整雷达筛选 ↗
            </Link>
          </div>

          {industryQuery.isLoading ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <TableSkeleton rows={5} cols={3} />
            </div>
          ) : industryQuery.isError ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <ErrorState
                message={
                  industryQuery.error instanceof Error
                    ? industryQuery.error.message
                    : 'AI 制药动态加载失败'
                }
                onRetry={() => void industryQuery.refetch()}
              />
            </div>
          ) : industryEvents.length === 0 ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <EmptyState title="暂无 AI 制药产业信号" />
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              {industryEvents.map((ev) => (
                <article
                  key={ev.id}
                  className="bg-panel-white border border-hairline-border rounded-lg p-4 flex flex-col gap-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge
                        label={`${ev.event_type} · ${ev.severity}`}
                        variant={getSeverityVariant(ev.severity)}
                      />
                      <StatusBadge label={ev.evidence_tier} variant="neutral" />
                      {ev.is_ai_pharma ? <StatusBadge label="AI 制药" variant="teal" /> : null}
                      {ev.ai_tags.includes('ai_bd_deal') ? (
                        <StatusBadge label="AI BD" variant="info" />
                      ) : null}
                    </div>
                    <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                      {ev.event_date ?? ev.updated_at.slice(0, 10)}
                    </span>
                  </div>

                  <h3 className="text-[15px] font-semibold text-slate-ink">
                    {ev.zh_title || ev.title}
                  </h3>
                  {ev.zh_summary ? (
                    <p className="text-[13px] text-slate-muted line-clamp-3">{ev.zh_summary}</p>
                  ) : null}

                  <div className="flex flex-wrap items-center gap-3 pt-1 mt-auto">
                    {ev.drug_id ? (
                      <Link
                        to={`/drugs/${ev.drug_id}`}
                        className="text-[12px] font-medium text-deep-teal hover:underline"
                      >
                        查看关联药物 ↗
                      </Link>
                    ) : null}
                    {ev.source_url ? (
                      <a
                        href={ev.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[12px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                      >
                        <span>原始出处</span>
                        <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                      </a>
                    ) : null}
                  </div>
                </article>
              ))}
            </div>
          )}
        </main>
      ) : (
        <main className="flex-1 p-4 lg:p-6 flex flex-col gap-4">
          <div className="bg-panel-white border border-hairline-border rounded-lg px-4 py-3">
            <h2 className="text-[14px] font-semibold text-slate-ink">
              开源基准、公共数据库与 AIDD 研究图谱导航
            </h2>
            <p className="text-[13px] text-slate-muted mt-0.5">
              严选公开可访问的靶点证据库、机器学习基准与前沿研究综述资源，点击直达原始官方站点。
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {CURATED_RESOURCES.map((res) => (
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
                    <span>访问官网</span>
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
