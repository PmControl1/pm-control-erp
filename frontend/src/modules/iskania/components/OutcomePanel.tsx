import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation } from '@tanstack/react-query';
import { CheckCircle2, Download, FileSignature, Printer, RefreshCw, Upload, XCircle } from 'lucide-react';

import { Badge, Button, Card } from '@/shared/ui';
import { useToastStore } from '@/stores/useToastStore';

import { iskaniaApi, iskaniaUrls, type IskaniaRequest, type OutputState, type SignedCover } from '../api';
import { formatAmount } from '../data/format';
import { download, openPdf } from './files';
import { outputErrorText, outputStatusLabel } from './labels';

/**
 * What confirmation produced, one line per output, each with its own state.
 * In copy mode the workbook is labelled as a test copy; the official register
 * is never said to have changed unless publication reports it.
 */
export function OutcomePanel({ request, onChanged }: { request: IskaniaRequest; onChanged: (r: IskaniaRequest) => void }) {
  const { t } = useTranslation();
  const { addToast } = useToastStore();
  const onError = (e: unknown) =>
    addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) });
  const retry = useMutation({ mutationFn: () => iskaniaApi.retryOutputs(request.id), onSuccess: onChanged, onError });
  const publish = useMutation({ mutationFn: () => iskaniaApi.publish(request.id), onSuccess: onChanged, onError });
  const outputs = request.outputs;
  const anyFailed = ['pdf', 'excel'].some((k) => outputs[k]?.status === 'failed');
  const canPublish = ['awaiting', 'failed', 'blocked'].includes(outputs.publish?.status ?? '');
  const name = request.number_display || request.draft_reference;

  const line = (label: string, o: OutputState | undefined, action?: React.ReactNode) => {
    if (!o || o.status === 'disabled') return null;
    return (
      <div className="flex flex-wrap items-center gap-2 py-1.5">
        {o.status === 'done' ? (
          <CheckCircle2 size={16} className="text-green-600" />
        ) : o.status === 'failed' || o.status === 'blocked' ? (
          <XCircle size={16} className="text-red-600" />
        ) : o.status === 'awaiting' ? (
          <Upload size={16} className="text-content-tertiary" />
        ) : (
          <RefreshCw size={16} className="animate-spin text-content-tertiary" />
        )}
        <span className="min-w-[10rem] text-sm font-medium text-content-primary">{label}</span>
        <Badge size="sm" variant={o.status === 'done' ? 'success' : o.status === 'pending' || o.status === 'awaiting' ? 'neutral' : 'error'}>
          {outputStatusLabel(t, o.status)}
        </Badge>
        {(o.status === 'failed' || o.status === 'blocked') && <span className="text-xs text-content-secondary">{outputErrorText(t, o.error_code)}</span>}
        <span className="ml-auto">{o.status === 'done' && action}</span>
      </div>
    );
  };

  return (
    <div className="space-y-3">
      <Card className="space-y-1 p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="text-sm text-content-secondary">
            {t('iskania.outcome.issued', { defaultValue: 'Request {{number}} issued', number: name })}
            {request.issue_version > 1 ? ` · ${t('iskania.outcome.version', { defaultValue: 'version {{v}}', v: request.issue_version })}` : ''}
          </div>
          <div className="text-xl font-bold tabular-nums text-content-primary">
            {formatAmount(request.payable)} {request.currency}
          </div>
        </div>
        {line(
          t('iskania.outcome.pdf', { defaultValue: 'PDF: cover and original pages' }),
          outputs.pdf,
          <Button size="sm" variant="secondary" icon={<Download size={14} />} onClick={() => openPdf(iskaniaUrls.requestFile(request.id, 'pdf')).catch(onError)}>
            {t('iskania.outcome.open_pdf', { defaultValue: 'Open PDF' })}
          </Button>,
        )}
        {line(
          outputs.excel?.label || t('iskania.outcome.excel', { defaultValue: 'Register copy' }),
          outputs.excel,
          <Button size="sm" variant="secondary" icon={<Download size={14} />} onClick={() => download(iskaniaUrls.requestFile(request.id, 'xlsx'), 'register.xlsx').catch(onError)}>
            {t('iskania.outcome.download_excel', { defaultValue: 'Download (row {{row}})', row: request.register_row ?? '' })}
          </Button>,
        )}
        {line(t('iskania.outcome.publish', { defaultValue: 'Publication to the official register' }), outputs.publish)}
        {canPublish && (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Button size="sm" variant="primary" icon={<Upload size={14} />} loading={publish.isPending} onClick={() => publish.mutate()}>
              {t('iskania.outcome.publish_now', { defaultValue: 'Publish to the official register' })}
            </Button>
            <span className="text-xs text-content-tertiary">
              {t('iskania.outcome.publish_note', { defaultValue: 'A manager’s step. The row is written into the register as it is now; a newer version is never overwritten.' })}
            </span>
          </div>
        )}
        {request.register_mode === 'copy' && (
          <p className="pt-1 text-xs text-content-tertiary">
            {t('iskania.outcome.copy_note', { defaultValue: 'Test mode: the official register was not changed.' })}
          </p>
        )}
        {anyFailed && (
          <div className="pt-2">
            <Button size="sm" variant="primary" icon={<RefreshCw size={14} />} loading={retry.isPending} onClick={() => retry.mutate()}>
              {t('iskania.outcome.retry', { defaultValue: 'Retry the failed outputs' })}
            </Button>
          </div>
        )}
      </Card>
      {outputs.pdf?.status === 'done' && <SignedCoverPanel request={request} onChanged={onChanged} />}
    </div>
  );
}

function SignedCoverPanel({ request, onChanged }: { request: IskaniaRequest; onChanged: (r: IskaniaRequest) => void }) {
  const { t } = useTranslation();
  const { addToast } = useToastStore();
  const fileRef = useRef<HTMLInputElement>(null);
  const [confirmMatch, setConfirmMatch] = useState(false);
  const onError = (e: unknown) =>
    addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) });
  const pending = [...request.signed_covers].reverse().find((c) => c.status === 'pending');
  const accepted = request.signed_covers.find((c) => c.status === 'accepted');

  const upload = useMutation({
    mutationFn: (file: File) => iskaniaApi.uploadSignedCover(request.id, file),
    onSuccess: () => iskaniaApi.request(request.id).then(onChanged),
    onError,
  });
  const accept = useMutation({
    mutationFn: (c: SignedCover) => iskaniaApi.acceptSignedCover(request.id, c.id),
    onSuccess: (r) => {
      setConfirmMatch(false);
      onChanged(r);
      addToast({ type: 'success', title: t('iskania.signed.accepted', { defaultValue: 'The signed cover replaced page one of the PDF' }) });
    },
    onError,
  });

  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <FileSignature size={16} className="text-content-secondary" />
        <span className="text-sm font-semibold text-content-primary">{t('iskania.signed.title', { defaultValue: 'Signature on the new cover' })}</span>
        {accepted && <Badge size="sm" variant="success">{t('iskania.signed.has_signed', { defaultValue: 'Signed cover attached' })}</Badge>}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" icon={<Printer size={14} />} onClick={() => openPdf(iskaniaUrls.requestFile(request.id, 'cover')).catch(onError)}>
          {t('iskania.signed.print_cover', { defaultValue: 'Print the first page only' })}
        </Button>
        <Button size="sm" variant="secondary" loading={upload.isPending} onClick={() => fileRef.current?.click()}>
          {t('iskania.signed.attach', { defaultValue: 'Attach the signed request' })}
        </Button>
        <input
          ref={fileRef}
          type="file"
          accept="application/pdf,image/jpeg,image/png"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) upload.mutate(f);
            e.target.value = '';
          }}
        />
      </div>
      {pending && (
        <div className="space-y-2 rounded-lg border border-border p-3 text-sm">
          <div className="font-medium text-content-primary">
            {t('iskania.signed.compare', { defaultValue: 'Compare the signed page with this request' })}
          </div>
          {pending.reading_error && (
            <div className="text-xs text-content-secondary">
              {t('iskania.signed.not_read', { defaultValue: 'The page was not read automatically. Compare it yourself.' })}
            </div>
          )}
          <table className="w-full text-xs">
            <tbody>
              {pending.checks.map((c) => (
                <tr key={c.field} className="border-b border-border/60 last:border-0">
                  <td className="py-1 pr-2 text-content-secondary">{c.field}</td>
                  <td className="py-1 pr-2 font-medium">{c.expected}</td>
                  <td className="py-1 pr-2">{c.found ?? '—'}</td>
                  <td className="py-1">{c.ok === true ? '✓' : c.ok === false ? '✗' : '?'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={confirmMatch} onChange={(e) => setConfirmMatch(e.target.checked)} />
            {t('iskania.signed.confirm', {
              defaultValue: 'The signed page is this request: project, number, invoice, amount, currency and version match.',
            })}
          </label>
          <Button
            size="sm"
            variant="primary"
            disabled={!confirmMatch || pending.checks.some((c) => c.ok === false)}
            loading={accept.isPending}
            onClick={() => accept.mutate(pending)}
          >
            {t('iskania.signed.replace', { defaultValue: 'Replace the cover with the signed page' })}
          </Button>
        </div>
      )}
      {request.signed_covers.some((c) => c.status === 'stale') && (
        <p className="text-xs text-content-tertiary">
          {t('iskania.signed.stale', { defaultValue: 'A signed page for an earlier version is no longer valid and was not used.' })}
        </p>
      )}
    </Card>
  );
}
