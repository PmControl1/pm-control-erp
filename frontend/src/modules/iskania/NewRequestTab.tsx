/**
 * "New request": pick any project you can open, drop in the documents (PDFs or
 * photos of pages, or paste them), process them. Beside that, the engineer's
 * unfinished uploads, so work survives a closed tab.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FileText, FolderOpen, Image as ImageIcon, Loader2, UploadCloud, X } from 'lucide-react';
import clsx from 'clsx';

import { Badge, Button, Card, EmptyState } from '@/shared/ui';
import { useProjectContextStore } from '@/stores/useProjectContextStore';
import { fmtList } from '@/shared/lib/formatters';
import { useToastStore } from '@/stores/useToastStore';

import { IskaniaError, iskaniaApi, type Status } from './api';
import { BatchView } from './BatchView';
import { ReviewScreen } from './ReviewScreen';
import { batchStatusLabel } from './components/labels';
import { formatDate } from './data/format';

const inputCls =
  'h-10 w-full rounded-lg border border-border bg-surface-primary px-3 text-sm focus:outline-none focus:ring-2 focus:ring-oe-blue/30 focus:border-oe-blue';

export function NewRequestTab({ status }: { status: Status | null }) {
  const [params, setParams] = useSearchParams();
  const batchId = params.get('batch');
  const requestId = params.get('request');

  const open = (batch: string | null, request: string | null = null) => {
    const p = new URLSearchParams();
    p.set('tab', 'new');
    if (batch) p.set('batch', batch);
    if (request) p.set('request', request);
    setParams(p);
  };

  if (requestId) {
    return <ReviewScreen requestId={requestId} onBack={() => open(batchId)} onOpenRequest={(id) => open(batchId, id)} />;
  }
  if (batchId) {
    return <BatchView batchId={batchId} onBack={() => open(null)} onOpenRequest={(id) => open(batchId, id)} />;
  }
  return <UploadPanel status={status} onCreated={(id) => open(id)} />;
}

/** PDFs and photos of pages. Anything else is left out with a warning. */
function isDocument(f: File): boolean {
  const name = f.name.toLowerCase();
  return (
    f.type === 'application/pdf' ||
    f.type.startsWith('image/') ||
    /\.(pdf|jpe?g|png|webp|tiff?|bmp|gif)$/.test(name)
  );
}

/** A pasted screenshot is always called "image.png": give each one its own name. */
function named(f: File, index: number): File {
  if (!/^image\.(png|jpe?g|gif|webp)$/i.test(f.name)) return f;
  const ext = f.name.split('.').pop() ?? 'png';
  const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
  return new File([f], `paste-${stamp}-${index + 1}.${ext}`, { type: f.type });
}

function UploadPanel({ status, onCreated }: { status: Status | null; onCreated: (batchId: string) => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { addToast } = useToastStore();
  const activeProjectId = useProjectContextStore((s) => s.activeProjectId);
  const projects = useQuery({ queryKey: ['iskania', 'projects'], queryFn: iskaniaApi.projects });
  const openBatches = useQuery({ queryKey: ['iskania', 'batches', 'open'], queryFn: () => iskaniaApi.batches(true), refetchInterval: 10_000 });

  const available = projects.data?.items ?? [];
  const [projectId, setProjectId] = useState('');
  const [search, setSearch] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (projectId || available.length === 0) return;
    const preferred = available.find((p) => p.project_id === activeProjectId);
    if (preferred) setProjectId(preferred.project_id);
    else if (available.length === 1) setProjectId(available[0]!.project_id);
  }, [available, activeProjectId, projectId]);

  const visibleProjects = available.filter((p) => p.project_name.toLowerCase().includes(search.trim().toLowerCase()));

  const addFiles = useCallback(
    (list: FileList | File[]) => {
      const all = Array.from(list);
      const docs = all.filter(isDocument).map(named);
      if (docs.length < all.length) {
        addToast({
          type: 'warning',
          title: t('iskania.upload.only_documents', { defaultValue: 'Only PDF files and photos of pages are accepted' }),
        });
      }
      setFiles((prev) => {
        const seen = new Set(prev.map((f) => `${f.name}:${f.size}`));
        return [...prev, ...docs.filter((f) => !seen.has(`${f.name}:${f.size}`))];
      });
    },
    [addToast, t],
  );

  // Ctrl+V anywhere on the page adds what was copied: a screenshot, a photo,
  // or files copied in the file manager. Text pasted into a field is left alone.
  useEffect(() => {
    if (!projectId) return;
    const onPaste = (e: ClipboardEvent) => {
      const pasted = Array.from(e.clipboardData?.files ?? []);
      if (pasted.length === 0) return;
      e.preventDefault();
      addFiles(pasted);
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [projectId, addFiles]);

  const upload = useMutation({
    mutationFn: () => iskaniaApi.createBatch(projectId, files),
    onSuccess: (batch) => {
      setFiles([]);
      queryClient.invalidateQueries({ queryKey: ['iskania', 'batches'] });
      onCreated(batch.id);
    },
    onError: (e: unknown) => {
      if (e instanceof IskaniaError && e.code === 'iskania_duplicate_upload' && e.params.batch_id) {
        addToast({
          type: 'info',
          title: t('iskania.upload.duplicate', { defaultValue: 'These files were already uploaded. Opening that upload.' }),
        });
        onCreated(e.params.batch_id);
        return;
      }
      addToast({
        type: 'error',
        title: t('iskania.upload.failed', { defaultValue: 'The upload was not accepted' }),
        message: e instanceof Error ? e.message : String(e),
      });
    },
  });

  const tooMany = status ? files.length > status.max_files : false;

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <Card className="space-y-4 p-5">
        <div>
          <label className="mb-1 block text-sm font-medium text-content-primary">
            {t('iskania.upload.project', { defaultValue: 'Project' })}
          </label>
          {projects.isLoading ? (
            <div className="text-sm text-content-secondary">
              <Loader2 className="mr-2 inline animate-spin" size={14} />
              {t('iskania.loading', { defaultValue: 'Loading…' })}
            </div>
          ) : available.length === 0 ? (
            <p className="text-sm text-content-secondary">
              {t('iskania.upload.no_projects_yet', {
                defaultValue: 'You have no projects yet. Create a project, or ask to be added to one, and it appears here.',
              })}
            </p>
          ) : (
            <div className="space-y-2">
              {available.length > 6 && (
                <input
                  className={inputCls}
                  placeholder={t('iskania.upload.search_project', { defaultValue: 'Search projects' })}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              )}
              <select
                className={inputCls}
                value={projectId}
                onChange={(e) => {
                  setProjectId(e.target.value);
                  setFiles([]);
                }}
                aria-label={t('iskania.upload.project', { defaultValue: 'Project' })}
              >
                <option value="">{t('iskania.upload.choose_project', { defaultValue: 'Choose a project' })}</option>
                {visibleProjects.map((p) => (
                  <option key={p.project_id} value={p.project_id}>
                    {p.project_name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            if (projectId) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (projectId) addFiles(e.dataTransfer.files);
          }}
          onClick={() => projectId && inputRef.current?.click()}
          className={clsx(
            'flex min-h-[180px] cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-6 text-center transition-colors',
            !projectId && 'cursor-not-allowed opacity-50',
            dragging ? 'border-oe-blue bg-oe-blue/5' : 'border-border hover:border-oe-blue/60',
          )}
        >
          <UploadCloud size={32} className="text-content-tertiary" />
          <div className="text-sm font-medium text-content-primary">
            {t('iskania.upload.drop_documents', { defaultValue: 'Drop the documents here, in any order: PDFs or photos of the pages' })}
          </div>
          <div className="text-xs text-content-secondary">
            {t('iskania.upload.drop_hint_paste', {
              defaultValue: 'Or click to choose them, or paste with Ctrl+V. Invoices, protocols, settlement sheets; up to {{files}} files and {{pages}} pages.',
              files: status?.max_files ?? 20,
              pages: status?.max_pages ?? 150,
            })}
          </div>
          <input
            ref={inputRef}
            type="file"
            accept="application/pdf,.pdf,image/*"
            multiple
            hidden
            onChange={(e) => {
              if (e.target.files) addFiles(e.target.files);
              e.target.value = '';
            }}
          />
        </div>

        {files.length > 0 && (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {files.map((f) => (
              <li key={`${f.name}:${f.size}`} className="flex items-center gap-2 px-3 py-2 text-sm">
                {f.type.startsWith('image/') ? (
                  <ImageIcon size={15} className="text-content-tertiary" />
                ) : (
                  <FileText size={15} className="text-content-tertiary" />
                )}
                <span className="flex-1 truncate">{f.name}</span>
                <span className="text-xs text-content-tertiary">{Math.max(1, Math.round(f.size / 1024))} KB</span>
                <button
                  type="button"
                  className="rounded p-1 text-content-tertiary hover:bg-surface-secondary hover:text-content-primary"
                  onClick={() => setFiles((prev) => prev.filter((x) => x !== f))}
                  aria-label={t('iskania.upload.remove', { defaultValue: 'Remove' })}
                >
                  <X size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="flex items-center justify-end gap-3">
          <Button
            variant="primary"
            disabled={!projectId || files.length === 0 || tooMany}
            loading={upload.isPending}
            onClick={() => upload.mutate()}
          >
            {t('iskania.upload.process', { defaultValue: 'Process the documents' })}
          </Button>
        </div>
      </Card>

      <Card className="space-y-3 p-5">
        <h2 className="text-sm font-semibold text-content-primary">
          {t('iskania.upload.open_batches', { defaultValue: 'Your unfinished uploads' })}
        </h2>
        {(openBatches.data?.items ?? []).length === 0 ? (
          <EmptyState
            icon={<FolderOpen size={24} />}
            title={t('iskania.upload.no_open', { defaultValue: 'Nothing unfinished' })}
          />
        ) : (
          <ul className="space-y-2">
            {(openBatches.data?.items ?? []).map((b) => (
              <li key={b.id}>
                <button
                  type="button"
                  onClick={() => onCreated(b.id)}
                  className="w-full rounded-lg border border-border p-3 text-left text-sm hover:border-oe-blue/60 hover:bg-surface-secondary/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium text-content-primary">{b.project_name}</span>
                    <Badge variant={b.status === 'failed' ? 'error' : b.status === 'review' ? 'blue' : 'neutral'} size="sm">
                      {batchStatusLabel(t, b.status)}
                    </Badge>
                  </div>
                  <div className="mt-1 truncate text-xs text-content-secondary">{fmtList(b.file_names)}</div>
                  <div className="mt-1 text-xs text-content-tertiary">{formatDate(b.created_at)}</div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
