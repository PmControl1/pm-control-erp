/**
 * One upload: progress while it is read, then the proposed requests and every
 * page that was held aside, each with the reason it was not attached. An
 * upload that became one request with every page in it opens that request's
 * review straight away.
 */

import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, ArrowLeft, Download, FilePlus2, RefreshCw } from 'lucide-react';

import { AuthImage, Badge, Button, Card } from '@/shared/ui';
import { fmtList } from '@/shared/lib/formatters';
import { useToastStore } from '@/stores/useToastStore';

import { iskaniaApi, iskaniaUrls, type Batch, type BatchPage } from './api';
import { batchErrorText, batchStatusLabel, docTypeLabel, pageReasonLabel, requestStatusLabel } from './components/labels';
import { download } from './components/files';
import { formatAmount } from './data/format';

export function BatchView({
  batchId,
  onBack,
  onOpenRequest,
}: {
  batchId: string;
  onBack: () => void;
  onOpenRequest: (id: string) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { addToast } = useToastStore();
  const batch = useQuery({
    queryKey: ['iskania', 'batch', batchId],
    queryFn: () => iskaniaApi.batch(batchId),
    refetchInterval: (q) => {
      const s = (q.state.data as Batch | undefined)?.status;
      return s === 'queued' || s === 'processing' ? 2000 : false;
    },
  });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['iskania', 'batch', batchId] });
    queryClient.invalidateQueries({ queryKey: ['iskania', 'batches'] });
    // Moving a page changes the requests it leaves and joins.
    queryClient.invalidateQueries({ queryKey: ['iskania', 'request'] });
  };
  const onError = (e: unknown) =>
    addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) });

  const retry = useMutation({ mutationFn: () => iskaniaApi.retryBatch(batchId), onSuccess: refresh, onError });
  const addRequest = useMutation({
    mutationFn: () => iskaniaApi.addRequest(batchId),
    onSuccess: (req) => {
      refresh();
      onOpenRequest(req.id);
    },
    onError,
  });
  // Straight to the review when there is nothing to choose here. Once per
  // upload, so "Back" from the review stays on this page.
  useEffect(() => {
    const d = batch.data;
    if (!d || d.status !== 'review' || d.requests.length !== 1) return;
    const only = d.requests[0]!;
    if (only.status === 'issued' || d.pages.some((p) => p.request_id === null)) return;
    const key = `iskania:auto-open:${d.id}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, '1');
    } catch {
      return;
    }
    onOpenRequest(only.id);
  }, [batch.data, onOpenRequest]);

  const exportBatch = useMutation({
    mutationFn: () => iskaniaApi.exportBatch(batchId),
    onSuccess: (res) => {
      refresh();
      addToast({
        type: 'success',
        title: t('iskania.batch.exported', { defaultValue: 'Prepared {{count}} PDF(s) for download', count: res.requests }),
      });
    },
    onError,
  });

  const data = batch.data;
  if (!data) {
    return (
      <Button variant="ghost" icon={<ArrowLeft size={15} />} onClick={onBack}>
        {t('iskania.back', { defaultValue: 'Back' })}
      </Button>
    );
  }
  const busy = data.status === 'queued' || data.status === 'processing';
  const held = data.pages.filter((p) => p.request_id === null);
  const issued = data.requests.filter((r) => r.status === 'issued');

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="ghost" size="sm" icon={<ArrowLeft size={15} />} onClick={onBack}>
          {t('iskania.back', { defaultValue: 'Back' })}
        </Button>
        <h2 className="text-lg font-semibold text-content-primary">{data.project_name}</h2>
        <Badge variant={data.status === 'failed' ? 'error' : data.status === 'review' ? 'blue' : 'neutral'}>
          {batchStatusLabel(t, data.status)}
        </Badge>
        <span className="text-xs text-content-tertiary">
          {fmtList(data.files.map((f) => f.name))} · {t('iskania.batch.pages', { defaultValue: '{{count}} pages', count: data.pages.length })}
        </span>
      </div>

      {busy && (
        <Card className="space-y-2 p-4">
          <div className="text-sm text-content-secondary">
            {t('iskania.batch.reading', { defaultValue: 'Reading the documents. You can leave this page; the work continues on the server.' })}
          </div>
          <div className="h-2 overflow-hidden rounded bg-surface-secondary">
            <div className="h-full bg-oe-blue transition-all" style={{ width: `${Math.max(5, data.progress)}%` }} />
          </div>
        </Card>
      )}

      {data.status === 'failed' && (
        <Card className="flex flex-wrap items-center gap-3 border-red-300 p-4">
          <AlertTriangle className="text-red-600" size={18} />
          <span className="flex-1 text-sm">{batchErrorText(t, data.error_code)}</span>
          <Button variant="secondary" icon={<RefreshCw size={14} />} loading={retry.isPending} onClick={() => retry.mutate()}>
            {t('iskania.batch.retry', { defaultValue: 'Try again' })}
          </Button>
        </Card>
      )}

      {data.extraction !== 'ok' && data.status === 'review' && (
        <div className="rounded-lg border border-border bg-surface-secondary p-3 text-sm text-content-secondary">
          {t('iskania.batch.manual', {
            defaultValue: 'These documents were not read automatically. All pages are in one request for manual entry; add requests and move pages to split them.',
          })}
        </div>
      )}

      {data.warnings.map((w, i) => (
        <div key={i} className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          {w.code === 'file_seen_before'
            ? t('iskania.batch.file_seen_before', { defaultValue: 'File {{file}} was uploaded before in this project.', file: w.params.file })
            : w.code}
        </div>
      ))}

      {data.requests.length > 0 && (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.requests.map((r) => (
            <Card key={r.id} className="flex flex-col gap-2 p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="font-medium text-content-primary">
                    {r.supplier_name || t('iskania.batch.unknown_supplier', { defaultValue: 'Supplier not read' })}
                  </div>
                  <div className="text-xs text-content-secondary">
                    {t('iskania.batch.invoice', { defaultValue: 'Invoice' })} {r.invoice_number || '—'} · {r.number_display || r.draft_reference}
                  </div>
                </div>
                <Badge variant={r.status === 'issued' ? 'success' : r.blockers ? 'warning' : 'blue'} size="sm">
                  {requestStatusLabel(t, r.status)}
                </Badge>
              </div>
              <div className="text-lg font-semibold text-content-primary">
                {formatAmount(r.payable)} {r.currency}
              </div>
              {r.status !== 'issued' && r.blockers > 0 && (
                <div className="text-xs text-amber-700 dark:text-amber-300">
                  {t('iskania.batch.open_items', { defaultValue: '{{count}} item(s) to resolve', count: r.blockers })}
                </div>
              )}
              <div className="mt-auto">
                <Button size="sm" variant={r.status === 'issued' ? 'secondary' : 'primary'} onClick={() => onOpenRequest(r.id)}>
                  {r.status === 'issued' ? t('iskania.batch.open', { defaultValue: 'Open' }) : t('iskania.batch.review', { defaultValue: 'Review' })}
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}

      {data.status === 'review' && (
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" icon={<FilePlus2 size={14} />} loading={addRequest.isPending} onClick={() => addRequest.mutate()}>
            {t('iskania.batch.add_request', { defaultValue: 'Add a request for manual entry' })}
          </Button>
          {issued.length > 0 && (
            <>
              <Button variant="secondary" size="sm" loading={exportBatch.isPending} onClick={() => exportBatch.mutate()}>
                {t('iskania.batch.prepare_zip', { defaultValue: 'Prepare a ZIP of the PDFs' })}
              </Button>
              {data.export.at && (
                <Button variant="ghost" size="sm" icon={<Download size={14} />} onClick={() => download(iskaniaUrls.exportZip(batchId), 'iskania.zip').catch(onError)}>
                  {t('iskania.batch.download_zip', { defaultValue: 'ZIP of PDFs' })}
                </Button>
              )}
            </>
          )}
        </div>
      )}

      {held.length > 0 && data.status === 'review' && (
        <Card className="space-y-3 p-4">
          <h3 className="text-sm font-semibold text-content-primary">
            {t('iskania.batch.held', { defaultValue: 'Pages kept aside' })}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {held.map((p) => (
              <HeldPage key={p.page_id} batch={data} page={p} onChanged={refresh} />
            ))}
          </div>
        </Card>
      )}

      {data.usage.calls ? (
        <div className="text-xs text-content-tertiary">
          {t('iskania.batch.usage', {
            defaultValue: '{{calls}} reading call(s), {{input}} input and {{output}} output tokens.',
            calls: data.usage.calls,
            input: data.usage.input_tokens ?? 0,
            output: data.usage.output_tokens ?? 0,
          })}
        </div>
      ) : null}
    </div>
  );
}

function HeldPage({ batch, page, onChanged }: { batch: Batch; page: BatchPage; onChanged: () => void }) {
  const { t } = useTranslation();
  const { addToast } = useToastStore();
  const [target, setTarget] = useState<string>(page.candidates[0] ?? '');
  const assign = useMutation({
    mutationFn: (body: { request_id: string | null; state: string; reason: string }) => iskaniaApi.assignPage(batch.id, page.page_id, body),
    onSuccess: onChanged,
    onError: (e: unknown) =>
      addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) }),
  });
  const open = batch.requests.filter((r) => r.status !== 'issued');
  return (
    <div className="space-y-2 rounded-lg border border-border p-2">
      {page.has_preview && (
        <AuthImage
          src={iskaniaUrls.pageImage(batch.id, page.page_id, 'thumb')}
          alt={page.page_id}
          className="mx-auto h-40 w-auto rounded border border-border object-contain"
        />
      )}
      <div className="text-xs">
        <div className="font-medium text-content-primary">
          {page.file_name}, {t('iskania.page', { defaultValue: 'page' })} {page.page_index} · {docTypeLabel(t, page.doc_type)}
        </div>
        <div className="text-content-secondary">
          {page.state === 'excluded' ? `${t('iskania.excluded', { defaultValue: 'Excluded' })}: ` : ''}
          {pageReasonLabel(t, page.reason)}
        </div>
      </div>
      {open.length > 0 && (
        <div className="flex gap-1">
          <select className="h-8 min-w-0 flex-1 rounded border border-border bg-surface-primary px-2 text-xs" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">{t('iskania.batch.choose_request', { defaultValue: 'Attach to…' })}</option>
            {open.map((r) => (
              <option key={r.id} value={r.id}>
                {r.supplier_name || r.draft_reference} {r.invoice_number}
              </option>
            ))}
          </select>
          <Button size="sm" variant="secondary" disabled={!target} loading={assign.isPending} onClick={() => assign.mutate({ request_id: target, state: 'included', reason: '' })}>
            {t('iskania.batch.attach', { defaultValue: 'Attach' })}
          </Button>
        </div>
      )}
      {page.state !== 'excluded' && (
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            const reason = window.prompt(t('iskania.batch.exclude_reason', { defaultValue: 'Why is this page excluded?' }) ?? '');
            if (reason && reason.trim().length >= 3) assign.mutate({ request_id: null, state: 'excluded', reason: reason.trim() });
          }}
        >
          {t('iskania.batch.exclude', { defaultValue: 'Exclude with a reason' })}
        </Button>
      )}
    </div>
  );
}
