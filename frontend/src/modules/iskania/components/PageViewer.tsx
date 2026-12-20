import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronLeft, ChevronRight, RotateCw, ZoomIn, ZoomOut } from 'lucide-react';

import { AuthImage } from '@/shared/ui';

import { iskaniaUrls, type BatchPage } from '../api';
import { docTypeLabel } from './labels';

/** The original page, as uploaded, with zoom, view rotation and page navigation. */
export function PageViewer({
  batchId,
  pages,
  current,
  onSelect,
  rotationFor,
}: {
  batchId: string;
  pages: BatchPage[];
  current: string | null;
  onSelect: (pageId: string) => void;
  rotationFor: (pageId: string) => number;
}) {
  const { t } = useTranslation();
  const [zoom, setZoom] = useState(1);
  const [extraRotation, setExtraRotation] = useState(0);
  const index = Math.max(0, pages.findIndex((p) => p.page_id === current));
  const page = pages[index];

  useEffect(() => setExtraRotation(0), [current]);

  if (!page) {
    return (
      <div className="flex h-full min-h-[400px] items-center justify-center text-sm text-content-tertiary">
        {t('iskania.viewer.no_page', { defaultValue: 'No page to show' })}
      </div>
    );
  }
  const rotation = (rotationFor(page.page_id) + extraRotation) % 360;
  const go = (delta: number) => {
    const next = pages[(index + delta + pages.length) % pages.length];
    if (next) onSelect(next.page_id);
  };
  const btn = 'rounded p-1.5 text-content-secondary hover:bg-surface-secondary hover:text-content-primary';

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-1 border-b border-border px-2 py-1.5 text-xs">
        <button type="button" className={btn} onClick={() => go(-1)} aria-label={t('iskania.viewer.previous', { defaultValue: 'Previous page' })}>
          <ChevronLeft size={16} />
        </button>
        <span className="min-w-0 flex-1 truncate text-center text-content-secondary">
          {index + 1} / {pages.length} · {page.file_name}, {t('iskania.page', { defaultValue: 'page' })} {page.page_index} ·{' '}
          {docTypeLabel(t, page.doc_type)}
        </span>
        <button type="button" className={btn} onClick={() => go(1)} aria-label={t('iskania.viewer.next', { defaultValue: 'Next page' })}>
          <ChevronRight size={16} />
        </button>
        <span className="mx-1 h-4 w-px bg-border" />
        <button type="button" className={btn} onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))} aria-label={t('iskania.viewer.zoom_out', { defaultValue: 'Zoom out' })}>
          <ZoomOut size={16} />
        </button>
        <span className="w-10 text-center text-content-tertiary">{Math.round(zoom * 100)}%</span>
        <button type="button" className={btn} onClick={() => setZoom((z) => Math.min(4, z + 0.25))} aria-label={t('iskania.viewer.zoom_in', { defaultValue: 'Zoom in' })}>
          <ZoomIn size={16} />
        </button>
        <button type="button" className={btn} onClick={() => setExtraRotation((r) => (r + 90) % 360)} aria-label={t('iskania.viewer.rotate', { defaultValue: 'Rotate the view' })}>
          <RotateCw size={16} />
        </button>
      </div>
      <div className="flex-1 overflow-auto bg-surface-secondary/50 p-3">
        <div className="flex min-h-full items-start justify-center" style={{ width: `${zoom * 100}%` }}>
          <AuthImage
            key={page.page_id}
            src={iskaniaUrls.pageImage(batchId, page.page_id, 'preview')}
            alt={`${page.file_name} ${page.page_index}`}
            className="max-w-full rounded bg-white shadow-sm transition-transform"
            style={{ transform: `rotate(${rotation}deg)` }}
          />
        </div>
      </div>
    </div>
  );
}
