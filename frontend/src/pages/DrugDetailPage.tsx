import { ArrowLeft, ExternalLink, FileDown } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { buildApiUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getPhaseVariant } from '../components/ui/statusVariants';
import { useDrugDetail } from '../hooks/usePharmQueries';

export function DrugDetailPage() {
  const { drugId } = useParams<{ drugId: string }>();
  const parsedId = drugId ? Number(drugId) : NaN;
  const validId = Number.isFinite(parsedId) && parsedId > 0 ? parsedId : null;

  const detailQuery = useDrugDetail(validId);

  return (
    <WorkbenchLayout
      title={detailQuery.data ? detailQuery.data.canonical_name : '单药全景档案'}
      subtitle="跨靶点、临床试验、监管获批与文献证据全景视图"
      actions={
        validId ? (
          <a
            href={buildApiUrl(`/api/v1/drugs/${validId}/export.md`)}
            download
            className="inline-flex items-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-1.5 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
          >
            <FileDown className="w-4 h-4" strokeWidth={1.5} />
            <span>下载 Markdown 调研档案</span>
          </a>
        ) : null
      }
    >
      <main className="p-4 lg:p-6 max-w-6xl w-full mx-auto flex flex-col gap-5">
        <div>
          <Link to="/drugs" className="inline-flex items-center gap-1 text-[13px] font-medium text-deep-teal hover:underline">
            <ArrowLeft className="w-4 h-4" strokeWidth={1.5} />
            <span>返回抗癌药管线库</span>
          </Link>
        </div>

        {validId === null ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <ErrorState title="无效的药物编号" message="请从抗癌药管线库重新选择有效的药物记录。" />
          </div>
        ) : detailQuery.isLoading ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <TableSkeleton rows={8} cols={4} />
          </div>
        ) : detailQuery.isError ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <ErrorState message={detailQuery.error.message} onRetry={() => void detailQuery.refetch()} />
          </div>
        ) : !detailQuery.data ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <EmptyState title="未找到药物档案" />
          </div>
        ) : (
          <>
            {/* Drug Identity Header Panel */}
            <section className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                <div>
                  <h2 className="text-[20px] leading-[28px] font-semibold text-slate-ink">
                    {detailQuery.data.canonical_name}
                  </h2>
                  <p className="text-[14px] text-slate-muted mt-1">
                    {detailQuery.data.inn_name ?? '未登记 INN 通用名'} · {detailQuery.data.modality}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge
                    label={`最高阶段：${detailQuery.data.highest_phase ?? '未知'}`}
                    variant={getPhaseVariant(detailQuery.data.highest_phase)}
                  />
                  <StatusBadge label={`复核：${detailQuery.data.review_status}`} variant="neutral" />
                </div>
              </div>

              <dl className="grid grid-cols-2 sm:grid-cols-4 border-t border-hairline-border pt-4 gap-4">
                <div>
                  <dt className="text-[12px] text-slate-muted">ChEMBL 编号</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink mt-0.5">
                    {detailQuery.data.chembl_id ?? '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[12px] text-slate-muted">FDA UNII</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink mt-0.5">
                    {detailQuery.data.fda_unii ?? '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[12px] text-slate-muted">PubChem CID</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {detailQuery.data.pubchem_cid ?? '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[12px] text-slate-muted">关联试验总数</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {detailQuery.data.trial_count}
                  </dd>
                </div>
              </dl>
            </section>

            {/* Targets & Aliases */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <section className="lg:col-span-7 bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
                <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                    作用靶点与机制 ({detailQuery.data.targets.length})
                  </h2>
                  <Link to="/targets" className="text-[13px] font-medium text-deep-teal hover:underline">
                    靶点竞争热力图 ↗
                  </Link>
                </div>
                {detailQuery.data.targets.length === 0 ? (
                  <EmptyState title="暂无已关联靶点" />
                ) : (
                  <div className="divide-y divide-hairline-border">
                    {detailQuery.data.targets.map((tgt) => (
                      <div key={tgt.id} className="p-4 flex flex-col gap-1">
                        <div className="flex items-center justify-between">
                          <span className="text-[14px] font-semibold text-deep-teal">{tgt.hgnc_symbol}</span>
                          <span className="font-mono text-[12px] text-slate-muted">{tgt.uniprot_accession ?? '—'}</span>
                        </div>
                        <div className="text-[13px] text-slate-ink">{tgt.name ?? '—'}</div>
                        <p className="text-[13px] text-slate-muted">
                          {tgt.action_type ?? '—'} · {tgt.mechanism_of_action ?? '暂无机制描述'}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="lg:col-span-5 bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
                <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                    别名与研发代号 ({detailQuery.data.aliases.length})
                  </h2>
                </div>
                {detailQuery.data.aliases.length === 0 ? (
                  <EmptyState title="暂无别名记录" />
                ) : (
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted">名称 / 代号</th>
                        <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted text-right">类别</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {detailQuery.data.aliases.map((al, idx) => (
                        <tr key={`${al.alias}-${idx}`}>
                          <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{al.alias}</td>
                          <td className="px-4 py-2.5 text-[12px] text-slate-muted text-right">{al.alias_type}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>
            </div>

            {/* Regulatory Approvals */}
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  监管获批记录 ({detailQuery.data.approvals.length})
                </h2>
                <Link to="/approvals" className="text-[13px] font-medium text-deep-teal hover:underline">
                  全球监管获批库 ↗
                </Link>
              </div>
              {detailQuery.data.approvals.length === 0 ? (
                <EmptyState title="暂无监管获批记录" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">机构</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">申请号</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">批准日期</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">商品名</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">类型</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">官方文件</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {detailQuery.data.approvals.map((app, idx) => (
                        <tr key={`${app.application_number}-${idx}`} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 text-[13px] font-semibold text-slate-ink">{app.agency}</td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-ink">
                            {app.application_number} {app.submission_number ? `(S${app.submission_number})` : ''}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">
                            {app.approval_date ?? '—'}
                          </td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-ink">{app.brand_name ?? '—'}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">{app.approval_type ?? '—'}</td>
                          <td className="px-4 py-2.5 text-right">
                            {app.source_url ? (
                              <a href={app.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[13px] text-deep-teal hover:underline">
                                <span>查看</span>
                                <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                              </a>
                            ) : (
                              '—'
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Linked Trials */}
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  关联临床试验 ({detailQuery.data.trials.length})
                </h2>
              </div>
              {detailQuery.data.trials.length === 0 ? (
                <EmptyState title="暂无关联临床试验" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">NCT 编号</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">阶段</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">状态</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">最近更新</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">试验标题</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {detailQuery.data.trials.map((tr) => (
                        <tr key={tr.nct_id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 font-mono text-[13px]">
                            <Link to={`/trials?nct=${tr.nct_id}`} className="text-deep-teal hover:underline font-medium">
                              {tr.nct_id}
                            </Link>
                          </td>
                          <td className="px-4 py-2.5 text-[13px]">{tr.phase ?? '—'}</td>
                          <td className="px-4 py-2.5 text-[13px]">{tr.overall_status ?? '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">
                            {tr.last_update_posted_date ?? '—'}
                          </td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-ink">{tr.brief_title}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Linked Evidence */}
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  关联医学文献与证据 ({detailQuery.data.evidence_docs.length})
                </h2>
              </div>
              {detailQuery.data.evidence_docs.length === 0 ? (
                <EmptyState title="暂无关联医学文献" />
              ) : (
                <ul className="divide-y divide-hairline-border">
                  {detailQuery.data.evidence_docs.map((doc) => (
                    <li key={doc.id} className="p-4 flex flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-muted">
                        <StatusBadge label={doc.evidence_tier} variant="teal" />
                        {doc.is_preprint ? <StatusBadge label="预印本" variant="warning" /> : null}
                        <span>{doc.source_name}</span>
                        <span className="font-mono">{doc.external_id}</span>
                      </div>
                      {doc.url ? (
                        <a href={doc.url} target="_blank" rel="noopener noreferrer" className="text-[14px] font-medium text-deep-teal hover:underline">
                          {doc.title}
                        </a>
                      ) : (
                        <span className="text-[14px] font-medium text-slate-ink">{doc.title}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </main>
    </WorkbenchLayout>
  );
}
