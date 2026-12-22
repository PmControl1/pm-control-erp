/**
 * Review: the original pages on the left, the proposed values on the right.
 *
 * Every value shows where it came from and opens that page on click. Totals
 * are read-only: each edit is saved with the version the engineer was looking
 * at, the server recomputes, and the screen shows what came back. "Generate"
 * gives the request its number and its PDF; nothing is issued while a blocker
 * is open.
 */

import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowDown, ArrowLeft, ArrowUp, Ban, RotateCw, Undo2 } from 'lucide-react';
import clsx from 'clsx';

import { AuthImage, Badge, Button, Card, ConfirmDialog } from '@/shared/ui';
import { useToastStore } from '@/stores/useToastStore';

import {
  errorCode,
  iskaniaApi,
  iskaniaUrls,
  type Adjustment,
  type BatchPage,
  type Disagreement,
  type IskaniaRequest,
  type MoneyField,
  type MoneyState,
  type RequestPage,
  type TextField,
} from './api';
import { MoneyRow, TextRow, TotalRow } from './components/FieldRows';
import { OutcomePanel } from './components/OutcomePanel';
import { PageViewer } from './components/PageViewer';
import { disagreementText, docTypeLabel, requestStatusLabel } from './components/labels';
import { formatDate, newIdempotencyKey, normaliseAmountInput } from './data/format';

const MONEY_INPUTS = ['work_gross', 'discount', 'work_amount', 'advance_applied', 'retention'] as const;
const PRINTED = ['printed_tax_base', 'printed_vat', 'printed_gross', 'printed_payable'] as const;

export function ReviewScreen({
  requestId,
  onBack,
  onOpenRequest,
}: {
  requestId: string;
  onBack: () => void;
  onOpenRequest: (id: string) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { addToast } = useToastStore();
  const query = useQuery({ queryKey: ['iskania', 'request', requestId], queryFn: () => iskaniaApi.request(requestId) });
  const req = query.data;
  const batch = useQuery({
    queryKey: ['iskania', 'batch', req?.batch_id],
    queryFn: () => iskaniaApi.batch(req!.batch_id!),
    enabled: !!req?.batch_id,
  });

  const [currentPage, setCurrentPage] = useState<string | null>(null);
  const [reopenOpen, setReopenOpen] = useState(false);

  useEffect(() => {
    if (!currentPage && req?.pages.length) setCurrentPage(req.pages[0]!.page_id);
  }, [req, currentPage]);

  // Every change to this request runs after the one before it, and quotes the
  // version the previous answer left in the cache, not the one this render saw:
  // a field saved on blur followed by a click on "Accept" no longer collide.
  const scope = { id: `iskania-request-${requestId}` };
  const latestVersion = () =>
    queryClient.getQueryData<IskaniaRequest>(['iskania', 'request', requestId])?.row_version ?? req!.row_version;

  const setRequest = (r: IskaniaRequest) => {
    queryClient.setQueryData(['iskania', 'request', requestId], r);
    queryClient.invalidateQueries({ queryKey: ['iskania', 'batch', r.batch_id] });
    queryClient.invalidateQueries({ queryKey: ['iskania', 'register'] });
  };
  const fail = (e: unknown) => {
    if (errorCode(e) === 'iskania_version_conflict') {
      addToast({
        type: 'warning',
        title: t('iskania.review.conflict_reloaded', {
          defaultValue: 'The request had changed in the meantime. The current version is shown now; please do that again.',
        }),
      });
      query.refetch();
      return;
    }
    addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) });
  };

  const save = useMutation({
    scope,
    mutationFn: (body: Record<string, unknown>) => iskaniaApi.updateRequest(requestId, { expected_version: latestVersion(), ...body }),
    onSuccess: setRequest,
    onError: fail,
  });
  const confirm = useMutation({
    scope,
    mutationFn: () => {
      const version = latestVersion();
      const storageKey = `iskania:confirm:${requestId}:${version}`;
      let key = sessionStorage.getItem(storageKey);
      if (!key) {
        key = newIdempotencyKey(requestId, version);
        sessionStorage.setItem(storageKey, key);
      }
      return iskaniaApi.confirm(requestId, { expected_version: version, idempotency_key: key });
    },
    onSuccess: (r) => {
      setRequest(r);
      // The finished PDF appears at the top of the panel.
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    onError: fail,
  });
  const reopen = useMutation({
    scope,
    mutationFn: () => iskaniaApi.reopen(requestId),
    onSuccess: (r) => {
      setReopenOpen(false);
      setRequest(r);
    },
    onError: fail,
  });
  const movePage = useMutation({
    scope,
    mutationFn: (args: { pageId: string; target: string | null }) =>
      iskaniaApi.assignPage(req!.batch_id!, args.pageId, {
        request_id: args.target,
        state: args.target ? 'included' : 'held',
        reason: args.target ? '' : 'moved_by_engineer',
      }),
    // Returned, so the next change in the scope waits for the new version.
    onSuccess: () => query.refetch(),
    onError: fail,
  });

  const batchPages: BatchPage[] = useMemo(() => {
    if (!req || !batch.data) return [];
    const byId = new Map(batch.data.pages.map((p) => [p.page_id, p]));
    return req.pages.map((p) => ({ ...(byId.get(p.page_id) as BatchPage), doc_type: p.doc_type || byId.get(p.page_id)?.doc_type || '' })).filter((p) => p.page_id);
  }, [req, batch.data]);

  if (!req) {
    return (
      <Button variant="ghost" size="sm" icon={<ArrowLeft size={15} />} onClick={onBack}>
        {t('iskania.back', { defaultValue: 'Back' })}
      </Button>
    );
  }

  const issued = req.status === 'issued';
  const locked = issued || req.status === 'cancelled' || save.isPending;
  const flaggedFields = new Set(req.blockers.map((b) => b.field).filter(Boolean));
  const money = (name: string) => req.fields[name] as MoneyField | undefined;
  const text = (name: string) => req.fields[name] as TextField | undefined;
  const adjustments = (req.fields.adjustments as Adjustment[] | undefined) ?? [];
  const showPage = (pageId: string) => setCurrentPage(pageId);
  const saveMoney = (name: string) => (edit: { value?: string; state?: MoneyState }) => save.mutate({ fields: { [name]: edit } });
  const saveText = (name: string) => (value: string) => save.mutate({ fields: { [name]: { value } } });
  const otherRequests = (batch.data?.requests ?? []).filter((r) => r.id !== req.id && r.status !== 'issued');

  const updatePages = (pages: RequestPage[]) =>
    save.mutate({ pages: pages.map((p) => ({ page_id: p.page_id, state: p.state, reason: p.reason, rotation: p.rotation })) });
  const swap = (i: number, j: number) => {
    const next = [...req.pages];
    const a = next[i]!;
    next[i] = next[j]!;
    next[j] = a;
    updatePages(next);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="ghost" size="sm" icon={<ArrowLeft size={15} />} onClick={onBack}>
          {t('iskania.back', { defaultValue: 'Back' })}
        </Button>
        <h2 className="text-lg font-semibold text-content-primary">
          {req.number_display || req.draft_reference} · {req.supplier_name || t('iskania.batch.unknown_supplier', { defaultValue: 'Supplier not read' })}
        </h2>
        <Badge variant={issued ? 'success' : req.blockers.length ? 'warning' : 'blue'}>{requestStatusLabel(t, req.status)}</Badge>
        <span className="text-xs text-content-tertiary">{req.project_name}</span>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        {/* Left: the original pages */}
        <Card className="flex h-[78vh] flex-col overflow-hidden">
          {req.batch_id && (
            <PageViewer
              batchId={req.batch_id}
              pages={batchPages}
              current={currentPage}
              onSelect={setCurrentPage}
              rotationFor={(pid) => req.pages.find((p) => p.page_id === pid)?.rotation ?? 0}
            />
          )}
          <div className="border-t border-border p-2">
            <div className="mb-1 text-xs font-medium text-content-secondary">
              {t('iskania.review.attachment_order', { defaultValue: 'Attachment order' })}
            </div>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {req.pages.map((p, i) => (
                <div
                  key={p.page_id}
                  className={clsx(
                    'w-28 shrink-0 rounded-md border p-1 text-[11px]',
                    currentPage === p.page_id ? 'border-oe-blue' : 'border-border',
                    p.state === 'excluded' && 'opacity-50',
                  )}
                >
                  <button type="button" className="block w-full" onClick={() => setCurrentPage(p.page_id)}>
                    {req.batch_id && (
                      <AuthImage
                        src={iskaniaUrls.pageImage(req.batch_id, p.page_id, 'thumb')}
                        alt={p.page_id}
                        className="mx-auto h-24 w-auto object-contain"
                        style={{ transform: `rotate(${p.rotation}deg)` }}
                      />
                    )}
                    <div className="mt-1 truncate">
                      {i + 1}. {docTypeLabel(t, p.doc_type)}
                    </div>
                    {p.state === 'excluded' && <div className="truncate text-red-600">{p.reason}</div>}
                  </button>
                  {!issued && (
                    <div className="mt-1 flex justify-between">
                      <IconBtn label={t('iskania.review.move_up', { defaultValue: 'Earlier' })} disabled={i === 0 || locked} onClick={() => swap(i, i - 1)}>
                        <ArrowUp size={12} />
                      </IconBtn>
                      <IconBtn label={t('iskania.review.move_down', { defaultValue: 'Later' })} disabled={i === req.pages.length - 1 || locked} onClick={() => swap(i, i + 1)}>
                        <ArrowDown size={12} />
                      </IconBtn>
                      <IconBtn
                        label={t('iskania.review.rotate', { defaultValue: 'Rotate in the PDF' })}
                        disabled={locked}
                        onClick={() => updatePages(req.pages.map((x) => (x.page_id === p.page_id ? { ...x, rotation: ((x.rotation + 90) % 360) as RequestPage['rotation'] } : x)))}
                      >
                        <RotateCw size={12} />
                      </IconBtn>
                      <IconBtn
                        label={p.state === 'excluded' ? t('iskania.review.include', { defaultValue: 'Include again' }) : t('iskania.review.exclude', { defaultValue: 'Exclude with a reason' })}
                        disabled={locked}
                        onClick={() => {
                          if (p.state === 'excluded') {
                            updatePages(req.pages.map((x) => (x.page_id === p.page_id ? { ...x, state: 'included', reason: '' } : x)));
                            return;
                          }
                          const reason = window.prompt(t('iskania.batch.exclude_reason', { defaultValue: 'Why is this page excluded?' }) ?? '');
                          if (reason && reason.trim().length >= 3) {
                            updatePages(req.pages.map((x) => (x.page_id === p.page_id ? { ...x, state: 'excluded', reason: reason.trim() } : x)));
                          }
                        }}
                      >
                        {p.state === 'excluded' ? <Undo2 size={12} /> : <Ban size={12} />}
                      </IconBtn>
                    </div>
                  )}
                  {!issued && req.batch_id && (
                    <select
                      className="mt-1 h-6 w-full rounded border border-border bg-surface-primary text-[10px]"
                      value=""
                      disabled={locked || movePage.isPending}
                      aria-label={t('iskania.review.reassign', { defaultValue: 'Move to another request' })}
                      onChange={(e) => movePage.mutate({ pageId: p.page_id, target: e.target.value === '__held__' ? null : e.target.value })}
                    >
                      <option value="">{t('iskania.review.reassign', { defaultValue: 'Move to another request' })}</option>
                      {otherRequests.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.supplier_name || r.draft_reference} {r.invoice_number}
                        </option>
                      ))}
                      <option value="__held__">{t('iskania.review.set_aside', { defaultValue: 'Set aside' })}</option>
                    </select>
                  )}
                </div>
              ))}
            </div>
          </div>
        </Card>

        {/* Right: values, sources, blockers, totals */}
        <div className="space-y-3">
          {issued ? (
            <OutcomePanel request={req} onChanged={setRequest} />
          ) : (
            <Blockers request={req} disabled={locked || save.isPending} onResolve={(id, note) => save.mutate({ resolutions: [{ id, note }] })} onShowField={(f) => document.getElementById(`iskania-field-${f}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })} />
          )}

          <Card className="space-y-1 p-3">
            <TotalRow name="tax_base" value={money('tax_base')?.value} currency={req.currency} />
            <TotalRow name="vat_amount" value={money('vat_amount')?.value} currency={req.currency} />
            <TotalRow name="invoice_gross" value={money('invoice_gross')?.value} currency={req.currency} />
            <TotalRow name="payable" value={money('payable')?.value} currency={req.currency} big />
          </Card>

          <Section title={t('iskania.review.document', { defaultValue: 'Document' })}>
            {(['supplier_name', 'supplier_eik', 'invoice_number'] as const).map((n) => (
              <TextRow key={n} name={n} field={text(n)} disabled={locked} flagged={flaggedFields.has(n)} onSave={saveText(n)} onShow={showPage} />
            ))}
            <TextRow name="invoice_date" type="date" field={text('invoice_date')} disabled={locked} flagged={flaggedFields.has('invoice_date')} onSave={saveText('invoice_date')} onShow={showPage} />
            <TextRow name="service_date" type="date" field={text('service_date')} disabled={locked} flagged={false} onSave={saveText('service_date')} onShow={showPage} />
            <TextRow name="act_numbers" field={text('act_numbers')} disabled={locked} flagged={flaggedFields.has('act_numbers')} onSave={saveText('act_numbers')} onShow={showPage} />
            <div className="sm:col-span-2">
              <TextRow name="description" field={text('description')} disabled={locked} flagged={false} onSave={saveText('description')} onShow={showPage} />
            </div>
          </Section>

          <Section title={t('iskania.review.project', { defaultValue: 'Project and budget' })}>
            <TextRow name="client_name" field={text('client_name')} disabled={locked} flagged={false} onSave={saveText('client_name')} onShow={showPage} />
            <TextRow name="client_eik" field={text('client_eik')} disabled={locked} flagged={flaggedFields.has('client_eik')} onSave={saveText('client_eik')} onShow={showPage} />
            <TextRow name="subproject" field={text('subproject')} disabled={locked} flagged={false} onSave={saveText('subproject')} onShow={showPage} />
            <TextRow name="requester" field={text('requester')} disabled={locked} flagged={flaggedFields.has('requester')} onSave={saveText('requester')} onShow={showPage} />
            <TextRow name="budget_article" field={text('budget_article')} disabled={locked} flagged={flaggedFields.has('budget_article')} onSave={saveText('budget_article')} onShow={showPage} />
            <TextRow name="payment_type" field={text('payment_type')} disabled={locked} flagged={flaggedFields.has('payment_type')} onSave={saveText('payment_type')} onShow={showPage} />
          </Section>

          <Section title={t('iskania.review.amounts', { defaultValue: 'Amounts' })}>
            {MONEY_INPUTS.map((n) => (
              <MoneyRow key={n} name={n} field={money(n)} disabled={locked} flagged={flaggedFields.has(n)} onSave={saveMoney(n)} onShow={showPage} />
            ))}
            <div className="sm:col-span-2">
              <Adjustments items={adjustments} disabled={locked} onSave={(items) => save.mutate({ adjustments: items })} />
            </div>
          </Section>

          <Section title={t('iskania.review.printed', { defaultValue: 'As printed on the documents' })}>
            {PRINTED.map((n) => (
              <MoneyRow key={n} name={n} field={money(n)} disabled={locked} flagged={flaggedFields.has(n.replace('printed_', '').replace('vat', 'vat_amount').replace('gross', 'invoice_gross'))} onSave={saveMoney(n)} onShow={showPage} />
            ))}
          </Section>

          <Card className="space-y-2 p-3">
            <label className="text-xs font-medium text-content-secondary" htmlFor="iskania-notes">
              {t('iskania.review.notes', { defaultValue: 'Notes' })}
            </label>
            <textarea
              id="iskania-notes"
              className="min-h-[60px] w-full rounded-md border border-border bg-surface-primary p-2 text-sm"
              defaultValue={req.notes}
              disabled={locked}
              onBlur={(e) => e.target.value !== req.notes && save.mutate({ notes: e.target.value })}
            />
          </Card>

          {!issued && (
            <Card className="space-y-2 p-3">
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="primary" size="lg" disabled={req.blockers.length > 0 || locked || save.isPending} loading={confirm.isPending} onClick={() => confirm.mutate()}>
                  {t('iskania.review.generate', { defaultValue: 'Generate the PDF' })}
                </Button>
                {req.blockers.length > 0 && (
                  <span className="text-xs text-content-secondary">
                    {t('iskania.review.blocked', { defaultValue: 'Resolve the open items first.' })}
                  </span>
                )}
              </div>
            </Card>
          )}

          {issued && (
            <Button variant="ghost" size="sm" onClick={() => setReopenOpen(true)}>
              {t('iskania.review.reopen', { defaultValue: 'Reopen for correction' })}
            </Button>
          )}

          {req.corrections.length > 0 && (
            <details className="rounded-lg border border-border p-3 text-xs">
              <summary className="cursor-pointer font-medium text-content-secondary">
                {t('iskania.review.history', { defaultValue: 'Corrections ({{count}})', count: req.corrections.length })}
              </summary>
              <ul className="mt-2 space-y-1">
                {[...req.corrections].reverse().map((c, i) => (
                  <li key={i} className="text-content-secondary">
                    {formatDate(c.at)} {c.at.slice(11, 16)} · {c.field}
                    {c.note ? ` · ${c.note}` : ''}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {otherRequests.length > 0 && (
            <div className="flex flex-wrap gap-2 text-xs">
              {otherRequests.map((r) => (
                <button key={r.id} type="button" className="text-oe-blue hover:underline" onClick={() => onOpenRequest(r.id)}>
                  {r.supplier_name || r.draft_reference} {r.invoice_number}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={reopenOpen}
        variant="warning"
        title={t('iskania.review.reopen_title', { defaultValue: 'Reopen this request?' })}
        message={t('iskania.review.reopen_message', {
          defaultValue: 'It keeps its number. After correction it is issued again as a new version, and any signed cover for the old version no longer applies.',
        })}
        confirmLabel={t('iskania.review.reopen', { defaultValue: 'Reopen for correction' })}
        loading={reopen.isPending}
        onConfirm={() => reopen.mutate()}
        onCancel={() => setReopenOpen(false)}
      />
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Card className="p-3">
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-content-tertiary">{title}</h3>
      <div className="grid gap-1 sm:grid-cols-2">{children}</div>
    </Card>
  );
}

function IconBtn({ label, disabled, onClick, children }: { label: string; disabled?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" title={label} aria-label={label} disabled={disabled} onClick={onClick} className="rounded p-1 text-content-secondary hover:bg-surface-secondary disabled:opacity-30">
      {children}
    </button>
  );
}

function Blockers({
  request,
  disabled,
  onResolve,
  onShowField,
}: {
  request: IskaniaRequest;
  disabled: boolean;
  onResolve: (id: string, note: string) => void;
  onShowField: (field: string) => void;
}) {
  const { t } = useTranslation();
  const [notes, setNotes] = useState<Record<string, string>>({});
  const accepted = request.disagreements.filter((d) => d.resolved && d.resolution && !d.resolution.auto);
  const warnings = request.warnings ?? [];
  const warningList =
    warnings.length > 0 ? (
      <div className="space-y-1">
        <div className="text-xs font-medium text-content-secondary">
          {t('iskania.review.warnings', { defaultValue: 'Worth a look before you generate' })}
        </div>
        <ul className="space-y-1">
          {warnings.map((d) => (
            <li key={d.id} className="rounded-md bg-sky-50 p-2 text-xs text-content-primary dark:bg-sky-950/30">
              {disagreementText(t, d.code, d.field, d.params)}
            </li>
          ))}
        </ul>
      </div>
    ) : null;
  if (request.blockers.length === 0) {
    return (
      <Card className="space-y-2 p-3">
        <div className="text-sm text-green-700 dark:text-green-400">
          {t('iskania.review.no_blockers_generate', { defaultValue: 'Nothing open. Check the values against the pages, then generate the PDF.' })}
        </div>
        {accepted.length > 0 && (
          <ul className="text-xs text-content-secondary">
            {accepted.map((d) => (
              <li key={d.id}>
                ✓ {disagreementText(t, d.code, d.field, d.params)} {d.resolution?.note ? `— ${d.resolution.note}` : ''}
              </li>
            ))}
          </ul>
        )}
        {warningList}
      </Card>
    );
  }
  return (
    <Card className="space-y-2 border-amber-300 p-3">
      <div className="text-sm font-semibold text-content-primary">
        {t('iskania.review.open_items', { defaultValue: 'To resolve before issuing ({{count}})', count: request.blockers.length })}
      </div>
      <ul className="space-y-2">
        {request.blockers.map((d: Disagreement) => (
          <li key={d.id} className="rounded-md bg-amber-50 p-2 text-sm dark:bg-amber-950/30">
            <div className="flex items-start justify-between gap-2">
              <span>{disagreementText(t, d.code, d.field, d.params)}</span>
              {d.field && d.field !== 'pages' && (
                <button type="button" className="shrink-0 text-xs text-oe-blue hover:underline" onClick={() => onShowField(d.field)}>
                  {t('iskania.review.go_to_field', { defaultValue: 'Go to field' })}
                </button>
              )}
            </div>
            {d.acknowledgeable && (
              <div className="mt-1.5 flex gap-1.5">
                <input
                  className="h-8 min-w-0 flex-1 rounded border border-border bg-surface-primary px-2 text-xs"
                  placeholder={t('iskania.review.ack_note', { defaultValue: 'Why this is acceptable (required)' })}
                  value={notes[d.id] ?? ''}
                  disabled={disabled}
                  onChange={(e) => setNotes((n) => ({ ...n, [d.id]: e.target.value }))}
                />
                <Button size="sm" variant="secondary" disabled={disabled || (notes[d.id] ?? '').trim().length < 3} onClick={() => onResolve(d.id, notes[d.id]!.trim())}>
                  {t('iskania.review.accept', { defaultValue: 'Accept' })}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {warningList}
    </Card>
  );
}

function Adjustments({ items, disabled, onSave }: { items: Adjustment[]; disabled: boolean; onSave: (items: { label: string; amount: string }[]) => void }) {
  const { t } = useTranslation();
  const [rows, setRows] = useState(items.map((a) => ({ label: a.label, amount: a.amount })));
  useEffect(() => setRows(items.map((a) => ({ label: a.label, amount: a.amount }))), [items]);
  const dirty = JSON.stringify(rows) !== JSON.stringify(items.map((a) => ({ label: a.label, amount: a.amount })));
  const valid = rows.every((r) => normaliseAmountInput(r.amount) !== null);
  return (
    <div className="space-y-1 p-2">
      <div className="text-xs font-medium text-content-secondary">{t('iskania.field.adjustments', { defaultValue: 'Bonuses and penalties' })}</div>
      {rows.map((r, i) => (
        <div key={i} className="flex gap-1.5">
          <input
            className="h-8 flex-1 rounded border border-border bg-surface-primary px-2 text-xs"
            value={r.label}
            disabled={disabled}
            placeholder={t('iskania.review.adjustment_label', { defaultValue: 'What it is' })}
            onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))}
          />
          <input
            className="h-8 w-32 rounded border border-border bg-surface-primary px-2 text-right text-xs"
            value={r.amount}
            disabled={disabled}
            placeholder="-100,00"
            onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))}
          />
          <button type="button" className="px-1 text-xs text-content-tertiary" disabled={disabled} onClick={() => setRows(rows.filter((_, j) => j !== i))}>
            ✕
          </button>
        </div>
      ))}
      <div className="flex gap-2">
        <Button size="sm" variant="ghost" disabled={disabled} onClick={() => setRows([...rows, { label: '', amount: '' }])}>
          {t('iskania.review.add_adjustment', { defaultValue: 'Add bonus or penalty' })}
        </Button>
        {dirty && (
          <Button size="sm" variant="secondary" disabled={disabled || !valid} onClick={() => onSave(rows.map((r) => ({ label: r.label, amount: normaliseAmountInput(r.amount)! })))}>
            {t('iskania.review.save_adjustments', { defaultValue: 'Save' })}
          </Button>
        )}
      </div>
    </div>
  );
}
