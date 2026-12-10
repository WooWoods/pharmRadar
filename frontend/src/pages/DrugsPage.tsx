import { ArrowUpRight, Download, FileDown, Search, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { buildApiUrl, buildQueryUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  PaginationBar,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getPhaseVariant } from '../components/ui/statusVariants';
import { useDrugDetail, useDrugs } from '../hooks/usePharmQueries';

const PAGE_SIZE = 60;

export function DrugsPage() {
  const [searchParams] = useSearchParams();
  const [rawSearch, setRawSearch] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [isComposing, setIsComposing] = useState(false);
  const [phaseFilter, setPhaseFilter] = useState(searchParams.get('phase') ?? '');
  const [modalityFilter, setModalityFilter] = useState(searchParams.get('modality') ?? '');
  const [targetFilter, setTargetFilter] = useState(searchParams.get('target') ?? '');
  const [aiPharmaOnly, setAiPharmaOnly] = useState(searchParams.get('ai_pharma_only') === 'true');
  const [density, setDensity] = useState<'compact' | 'standard'>('compact');
  const [offset, setOffset] = useState(0);
  const [selectedDrugId, setSelectedDrugId] = useState<number | null>(null);

  useEffect(() => {
    setTargetFilter(searchParams.get('target') ?? '');
    if (searchParams.get('modality')) setModalityFilter(searchParams.get('modality') ?? '');
    if (searchParams.get('phase')) setPhaseFilter(searchParams.get('phase') ?? '');
    if (searchParams.get('ai_pharma_only')) {
      setAiPharmaOnly(searchParams.get('ai_pharma_only') === 'true');
    }
  }, [searchParams]);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => {
      setDebouncedQuery(rawSearch.trim());
    }, 240);
    return () => window.clearTimeout(timer);
  }, [rawSearch, isComposing]);

  const hasFilter = Boolean(
    debouncedQuery || modalityFilter || phaseFilter || targetFilter.trim() || aiPharmaOnly,
  );

  useEffect(() => {
    setOffset(0);
  }, [debouncedQuery, modalityFilter, phaseFilter, targetFilter, aiPharmaOnly]);

  const drugsQuery = useDrugs({
    q: debouncedQuery || undefined,
    modality: modalityFilter || undefined,
    phase: phaseFilter || undefined,
    target: targetFilter.trim() || undefined,
    aiPharmaOnly,
    limit: PAGE_SIZE,
    offset,
  });

  const items = drugsQuery.data?.items ?? [];
  const activeDrugId = selectedDrugId ?? items[0]?.id ?? null;
  const detailQuery = useDrugDetail(activeDrugId);
  const rowPad = density === 'compact' ? 'py-2' : 'py-3';

  const exportUrl = buildQueryUrl('/api/v1/exports/drugs', {
    format: 'xlsx',
    q: debouncedQuery || undefined,
    modality: modalityFilter || undefined,
    phase: phaseFilter || undefined,
    target: targetFilter.trim() || undefined,
    ai_pharma_only: aiPharmaOnly ? true : undefined,
  });

  return (
    <WorkbenchLayout
      title="抗癌药物与管线资料库"
      subtitle="支持研发代号、通用名与靶点全文检索"
      actions={
        <div className="flex items-center gap-2">
          <div className="hidden md:inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label="表格密度">
            <button
              type="button"
              onClick={() => setDensity('compact')}
              className={`px-2 py-1 rounded-sm text-[12px] font-medium ${
                density === 'compact' ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
              }`}
            >
              紧凑 36px
            </button>
            <button
              type="button"
              onClick={() => setDensity('standard')}
              className={`px-2 py-1 rounded-sm text-[12px] font-medium ${
                density === 'standard' ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
              }`}
            >
              标准 44px
            </button>
          </div>
          <a
            href={exportUrl}
            download
            className="inline-flex items-center gap-1.5 bg-panel-white text-slate-ink px-3 py-1.5 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
          >
            <Download className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
            <span>导出 Excel</span>
          </a>
        </div>
      }
    >
      {/* Faceted Filter Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-4 h-4 text-slate-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" strokeWidth={1.5} />
          <input
            id="drugs-search"
            name="drugs_search"
            type="search"
            aria-label="检索药物代号、通用名或别名"
            value={rawSearch}
            onChange={(e) => setRawSearch(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQuery(e.currentTarget.value.trim());
            }}
            placeholder="检索药物代号（DS-8201）、通用名或别名..."
            className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
          />
        </div>

        <input
          id="drugs-target-filter"
          name="target_filter"
          type="text"
          aria-label="HGNC 靶点符号筛选"
          value={targetFilter}
          onChange={(e) => setTargetFilter(e.target.value)}
          placeholder="靶点符号 (如 ERBB2)"
          className="w-40 rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
        />

        <select
          id="drugs-phase-filter"
          name="phase_filter"
          aria-label="最高阶段筛选"
          value={phaseFilter}
          onChange={(e) => setPhaseFilter(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">全部临床阶段</option>
          <option value="APPROVED">Approved (已获批)</option>
          <option value="PHASE3">Phase III</option>
          <option value="PHASE2">Phase II</option>
          <option value="PHASE1">Phase I</option>
          <option value="PRECLINICAL">Preclinical</option>
        </select>

        <select
          id="drugs-modality-filter"
          name="modality_filter"
          aria-label="药物模态筛选"
          value={modalityFilter}
          onChange={(e) => setModalityFilter(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">全部药物模态</option>
          <option value="SMALL_MOLECULE">小分子靶向 (SMALL_MOLECULE)</option>
          <option value="MONOCLONAL_ANTIBODY">单克隆抗体 (MONOCLONAL_ANTIBODY)</option>
          <option value="BISPECIFIC">双抗 / 多抗 (BISPECIFIC)</option>
          <option value="ADC">偶联药物 (ADC)</option>
          <option value="PROTAC">蛋白降解剂 (PROTAC)</option>
          <option value="CELL_THERAPY">细胞治疗 (CELL_THERAPY)</option>
          <option value="VACCINE">肿瘤疫苗 (VACCINE)</option>
          <option value="NUCLEIC_ACID">核酸药物 (NUCLEIC_ACID)</option>
          <option value="OTHER">其他 (OTHER)</option>
        </select>

        <button
          type="button"
          aria-pressed={aiPharmaOnly}
          onClick={() => setAiPharmaOnly((prev) => !prev)}
          className={`px-3 py-1.5 rounded border text-[12px] font-medium transition-colors duration-150 ease-out ${
            aiPharmaOnly
              ? 'bg-deep-teal text-on-deep-teal border-deep-teal'
              : 'bg-lab-canvas text-slate-ink border-hairline-border hover:border-deep-teal'
          }`}
        >
          仅 AI 制药
        </button>

        <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
          显示 {items.length} / {drugsQuery.data?.total ?? 0} 条管线
        </span>
      </div>

      {/* Split Workspace */}
      <div className="flex-1 flex flex-col xl:flex-row min-h-0">
        <main className="flex-1 min-w-0 p-4 lg:p-6">
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            {drugsQuery.isLoading ? (
              <TableSkeleton rows={8} cols={5} />
            ) : drugsQuery.isError ? (
              <ErrorState
                message={drugsQuery.error.message}
                error={drugsQuery.error}
                onRetry={() => void drugsQuery.refetch()}
              />
            ) : items.length === 0 ? (
              <EmptyState title="未找到匹配抗癌药物" />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">标准名称 / INN</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">药物模态</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">作用靶点</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">最高阶段</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted text-right whitespace-nowrap">试验数</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {items.map((drug) => {
                        const active = activeDrugId === drug.id;
                        return (
                          <tr
                            key={drug.id}
                            onClick={() => setSelectedDrugId(drug.id)}
                            className={`cursor-pointer transition-colors duration-150 ease-out ${
                              active ? 'bg-light-primary-container' : 'hover:bg-lab-canvas'
                            }`}
                          >
                            <td className={`px-3 ${rowPad}`}>
                              <div className="flex items-center gap-1.5 whitespace-nowrap">
                                <span className="text-[13px] font-medium text-slate-ink">{drug.canonical_name}</span>
                                {drug.is_ai_pharma ? <StatusBadge label="AI 制药" variant="teal" /> : null}
                              </div>
                              {drug.inn_name ? (
                                <div className="text-[12px] text-slate-muted whitespace-nowrap">{drug.inn_name}</div>
                              ) : null}
                            </td>
                            <td className={`px-3 ${rowPad} text-[13px] text-slate-ink whitespace-nowrap`}>{drug.modality}</td>
                            <td className={`px-3 ${rowPad} text-[13px] text-slate-muted whitespace-nowrap`}>
                              {drug.targets.length > 0 ? drug.targets.join(', ') : '—'}
                            </td>
                            <td className={`px-3 ${rowPad} whitespace-nowrap`}>
                              <StatusBadge
                                label={drug.highest_phase ?? '未知'}
                                variant={getPhaseVariant(drug.highest_phase)}
                              />
                            </td>
                            <td className={`px-3 ${rowPad} text-right font-mono text-[13px] text-slate-ink tabular-nums whitespace-nowrap`}>
                              {drug.trial_count}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <PaginationBar
                  offset={offset}
                  limit={PAGE_SIZE}
                  total={drugsQuery.data?.total ?? 0}
                  hasFilter={hasFilter}
                  onPageChange={setOffset}
                />
              </>
            )}
          </section>
        </main>

        {/* Right Slide-Over Detail Drawer */}
        <aside className="w-full xl:w-[390px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border flex flex-col justify-between">
          {activeDrugId === null ? (
            <EmptyState title="未选中药物" description="点击左侧管线行即可查看跨实体详情。" />
          ) : detailQuery.isLoading ? (
            <TableSkeleton rows={6} cols={2} />
          ) : detailQuery.isError ? (
            <ErrorState message={detailQuery.error.message} onRetry={() => void detailQuery.refetch()} />
          ) : detailQuery.data ? (
            <>
              <div className="p-5 flex flex-col gap-4 overflow-y-auto">
                <header className="border-b border-hairline-border pb-4 flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2 mb-1.5">
                      <StatusBadge
                        label={detailQuery.data.highest_phase ?? '未知阶段'}
                        variant={getPhaseVariant(detailQuery.data.highest_phase)}
                      />
                      {detailQuery.data.is_ai_pharma ? <StatusBadge label="AI 制药" variant="teal" /> : null}
                      {detailQuery.data.chembl_id ? (
                        <span className="font-mono text-[12px] text-slate-muted">{detailQuery.data.chembl_id}</span>
                      ) : null}
                    </div>
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                      {detailQuery.data.canonical_name}
                    </h2>
                    <p className="text-[13px] text-slate-muted mt-0.5">
                      {detailQuery.data.modality}
                      {detailQuery.data.inn_name ? ` · ${detailQuery.data.inn_name}` : ''}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedDrugId(null)}
                    aria-label="重置选中"
                    className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink"
                  >
                    <X className="w-4 h-4" strokeWidth={1.5} />
                  </button>
                </header>

                <section className="flex flex-col gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">
                    作用靶点 ({detailQuery.data.targets.length})
                  </h3>
                  {detailQuery.data.targets.length === 0 ? (
                    <p className="text-[13px] text-slate-muted">暂无关联靶点</p>
                  ) : (
                    <div className="border border-hairline-border rounded-lg divide-y divide-hairline-border bg-lab-canvas">
                      {detailQuery.data.targets.map((tgt) => (
                        <div key={tgt.id} className="p-3">
                          <div className="flex items-center justify-between">
                            <span className="text-[13px] font-semibold text-deep-teal">{tgt.hgnc_symbol}</span>
                            <span className="font-mono text-[12px] text-slate-muted">{tgt.uniprot_accession ?? '—'}</span>
                          </div>
                          {tgt.mechanism_of_action ? (
                            <p className="text-[12px] text-slate-muted mt-1">{tgt.mechanism_of_action}</p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                <section className="flex flex-col gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">
                    监管获批记录 ({detailQuery.data.approvals.length})
                  </h3>
                  {detailQuery.data.approvals.length === 0 ? (
                    <p className="text-[13px] text-slate-muted">暂无监管获批记录</p>
                  ) : (
                    <ul className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                      {detailQuery.data.approvals.slice(0, 4).map((app, idx) => (
                        <li key={`${app.application_number}-${idx}`} className="p-3 text-[13px]">
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-slate-ink">{app.agency} · {app.application_number}</span>
                            <span className="font-mono text-[12px] text-slate-muted tabular-nums">{app.approval_date ?? '—'}</span>
                          </div>
                          <div className="text-[12px] text-slate-muted mt-0.5">{app.brand_name ?? app.approval_type ?? '—'}</div>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="flex flex-col gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">
                    关联临床试验 ({detailQuery.data.trials.length})
                  </h3>
                  {detailQuery.data.trials.length === 0 ? (
                    <p className="text-[13px] text-slate-muted">暂无关联临床试验</p>
                  ) : (
                    <ul className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                      {detailQuery.data.trials.slice(0, 4).map((tr) => (
                        <li key={tr.nct_id} className="p-3 text-[13px]">
                          <div className="flex items-center justify-between">
                            <Link to={`/trials?nct=${tr.nct_id}`} className="font-mono text-[12px] font-medium text-deep-teal hover:underline">
                              {tr.nct_id}
                            </Link>
                            <span className="text-[12px] text-slate-muted">{tr.phase ?? '—'}</span>
                          </div>
                          <p className="text-[12px] text-slate-ink line-clamp-2 mt-0.5">{tr.brief_title}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>

              <div className="p-4 border-t border-hairline-border bg-lab-canvas flex items-center gap-2">
                <a
                  href={buildApiUrl(`/api/v1/drugs/${detailQuery.data.id}/export.md`)}
                  download
                  className="flex-1 inline-flex items-center justify-center gap-1.5 bg-panel-white text-slate-ink px-3 py-2 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
                >
                  <FileDown className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
                  <span>导出档案</span>
                </a>
                <Link
                  to={`/drugs/${detailQuery.data.id}`}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-2 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
                >
                  <span>全景详情</span>
                  <ArrowUpRight className="w-4 h-4" strokeWidth={1.5} />
                </Link>
              </div>
            </>
          ) : null}
        </aside>
      </div>
    </WorkbenchLayout>
  );
}
