/** The register of requests across the projects the user can reach, with filters and file actions. */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { FileSpreadsheet, FileText, Printer, Table2 } from 'lucide-react';

import { Badge, Card, EmptyState } from '@/shared/ui';
import { useToastStore } from '@/stores/useToastStore';

import { iskaniaApi, iskaniaUrls } from './api';
import { download, openPdf } from './components/files';
import { requestStatusLabel } from './components/labels';
import { formatAmount, formatDate } from './data/format';

const inputCls =
  'h-9 rounded-lg border border-border bg-surface-primary px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-oe-blue/30';

export function RegisterTab() {
  const { t } = useTranslation();
  const { addToast } = useToastStore();
  const [, setParams] = useSearchParams();
  const [filters, setFilters] = useState({ project_id: '', supplier: '', status: '', number: '', date_from: '', date_to: '' });
  const [offset, setOffset] = useState(0);
  const limit = 50;
  const projects = useQuery({ queryKey: ['iskania', 'projects'], queryFn: iskaniaApi.projects });
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) });
  for (const [k, v] of Object.entries(filters)) if (v) query.set(k, v);
  const register = useQuery({ queryKey: ['iskania', 'register', query.toString()], queryFn: () => iskaniaApi.register(query.toString()) });
  const set = (k: keyof typeof filters) => (e: { target: { value: string } }) => {
    setOffset(0);
    setFilters((f) => ({ ...f, [k]: e.target.value }));
  };
  const onError = (e: unknown) =>
    addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) });
  const openRequest = (id: string) => {
    const p = new URLSearchParams();
    p.set('tab', 'new');
    p.set('request', id);
    setParams(p);
  };
  const items = register.data?.items ?? [];
  const total = register.data?.total ?? 0;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <select className={inputCls} value={filters.project_id} onChange={set('project_id')} aria-label={t('iskania.upload.project', { defaultValue: 'Project' })}>
          <option value="">{t('iskania.register.all_projects', { defaultValue: 'All projects' })}</option>
          {(projects.data?.items ?? []).map((p) => (
            <option key={p.project_id} value={p.project_id}>
              {p.config.display_name || p.project_name}
            </option>
          ))}
        </select>
        <input className={inputCls} placeholder={t('iskania.register.supplier', { defaultValue: 'Supplier or ЕИК' })} value={filters.supplier} onChange={set('supplier')} />
        <input className={inputCls} placeholder={t('iskania.register.number', { defaultValue: 'Request or invoice number' })} value={filters.number} onChange={set('number')} />
        <select className={inputCls} value={filters.status} onChange={set('status')} aria-label={t('iskania.register.status', { defaultValue: 'Status' })}>
          <option value="">{t('iskania.register.all_statuses', { defaultValue: 'All statuses' })}</option>
          {['needs_review', 'ready', 'issued', 'reopened', 'cancelled'].map((s) => (
            <option key={s} value={s}>
              {requestStatusLabel(t, s)}
            </option>
          ))}
        </select>
        <input className={inputCls} type="date" value={filters.date_from} onChange={set('date_from')} aria-label={t('iskania.register.from', { defaultValue: 'Invoice date from' })} />
        <input className={inputCls} type="date" value={filters.date_to} onChange={set('date_to')} aria-label={t('iskania.register.to', { defaultValue: 'Invoice date to' })} />
      </div>

      {items.length === 0 && !register.isLoading ? (
        <EmptyState icon={<Table2 size={26} />} title={t('iskania.register.empty', { defaultValue: 'No requests match' })} />
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-content-secondary">
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_project', { defaultValue: 'Project' })}</th>
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_number', { defaultValue: 'Request №' })}</th>
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_invoice', { defaultValue: 'Invoice' })}</th>
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_supplier', { defaultValue: 'Supplier' })}</th>
                  <th className="px-3 py-2.5 text-right font-medium">{t('iskania.register.col_amount', { defaultValue: 'For payment' })}</th>
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_status', { defaultValue: 'Status' })}</th>
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_date', { defaultValue: 'Date' })}</th>
                  <th className="px-3 py-2.5 font-medium">{t('iskania.register.col_creator', { defaultValue: 'Created by' })}</th>
                  <th className="px-3 py-2.5 font-medium" />
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.id} className="border-b border-border/60 last:border-0 hover:bg-surface-secondary/40">
                    <td className="px-3 py-2 text-content-secondary">{r.project_name}</td>
                    <td className="px-3 py-2">
                      <button type="button" className="font-medium text-oe-blue hover:underline" onClick={() => openRequest(r.id)}>
                        {r.number_display || r.draft_reference}
                      </button>
                    </td>
                    <td className="px-3 py-2 text-content-secondary">
                      {r.invoice_number} {r.invoice_date ? `/ ${formatDate(r.invoice_date)}` : ''}
                    </td>
                    <td className="px-3 py-2">{r.supplier_name}</td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {formatAmount(r.payable)} {r.currency}
                    </td>
                    <td className="px-3 py-2">
                      <Badge size="sm" variant={r.status === 'issued' ? 'success' : r.status === 'cancelled' ? 'neutral' : 'warning'}>
                        {requestStatusLabel(t, r.status)}
                      </Badge>
                    </td>
                    <td className="px-3 py-2 text-content-secondary">{formatDate(r.issued_at ?? r.created_at)}</td>
                    <td className="px-3 py-2 text-content-secondary">{r.created_by_name}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right">
                      {r.has_pdf && (
                        <>
                          <ActionBtn label={t('iskania.register.pdf', { defaultValue: 'PDF' })} onClick={() => openPdf(iskaniaUrls.requestFile(r.id, 'pdf')).catch(onError)}>
                            <FileText size={15} />
                          </ActionBtn>
                          <ActionBtn label={t('iskania.register.reprint', { defaultValue: 'Reprint the cover' })} onClick={() => openPdf(iskaniaUrls.requestFile(r.id, 'cover')).catch(onError)}>
                            <Printer size={15} />
                          </ActionBtn>
                        </>
                      )}
                      {r.has_excel && (
                        <ActionBtn label={t('iskania.register.excel', { defaultValue: 'Register copy' })} onClick={() => download(iskaniaUrls.requestFile(r.id, 'xlsx'), 'register.xlsx').catch(onError)}>
                          <FileSpreadsheet size={15} />
                        </ActionBtn>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {total > limit && (
            <div className="flex items-center justify-end gap-2 border-t border-border p-2 text-xs text-content-secondary">
              <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))} className="rounded px-2 py-1 hover:bg-surface-secondary disabled:opacity-40">
                ‹
              </button>
              {offset + 1}–{Math.min(offset + limit, total)} / {total}
              <button type="button" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)} className="rounded px-2 py-1 hover:bg-surface-secondary disabled:opacity-40">
                ›
              </button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}

function ActionBtn({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" title={label} aria-label={label} onClick={onClick} className="rounded p-1.5 text-content-secondary hover:bg-surface-secondary hover:text-content-primary">
      {children}
    </button>
  );
}
