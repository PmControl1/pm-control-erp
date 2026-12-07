// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/** Escape in the PDF reader closes the reader, and only the reader (AUD-035).
 *
 *  On /files the page listens for Escape too: it clears the preview. It used
 *  to hear the key first, and in a browser React re-renders between two
 *  listeners of one event, so the pane emptied and unmounted the reader before
 *  the reader's own listener ran. The pane's "reader open" flag stayed set,
 *  and the next file clicked, a PNG or a spreadsheet, opened in the PDF reader.
 *
 *  jsdom does not re-render between listeners on its own, so the stand-in page
 *  below clears its preview with ``flushSync``, which is what the browser did.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import { render, screen, cleanup, fireEvent, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

vi.mock('@/shared/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/shared/lib/api')>('@/shared/lib/api');
  const empty = () => Object.assign([], { items: [], total: 0 });
  return {
    ...actual,
    apiGet: vi.fn(async () => empty()),
    apiPost: vi.fn(async () => empty()),
    apiPatch: vi.fn(async () => empty()),
    apiDelete: vi.fn(async () => empty()),
  };
});

vi.mock('@/features/file-manager/api', async () => {
  const actual = await vi.importActual<typeof import('@/features/file-manager/api')>(
    '@/features/file-manager/api',
  );
  return { ...actual, fetchProtectedObjectUrl: vi.fn(async () => 'blob:pdf') };
});

vi.mock('@/features/file-versions/api', async () => {
  const actual = await vi.importActual<typeof import('@/features/file-versions/api')>(
    '@/features/file-versions/api',
  );
  return { ...actual, listVersions: vi.fn(async () => []) };
});

vi.mock('@/features/file-comments/api', async () => {
  const actual = await vi.importActual<typeof import('@/features/file-comments/api')>(
    '@/features/file-comments/api',
  );
  return {
    ...actual,
    listThreads: vi.fn(async () => ({ file_kind: 'document', file_id: 'x', threads: [], total: 0 })),
  };
});

import { FilePreviewPane } from '../FilePreviewPane';
import type { FileRow } from '../../types';

function row(id: string, name: string, extension: string, mime: string): FileRow {
  return {
    id,
    kind: 'document',
    name,
    project_id: 'proj-1',
    size_bytes: 2048,
    mime_type: mime,
    extension,
    modified_at: '2026-05-20T08:00:00Z',
    physical_path: `/uploads/${name}`,
    relative_path: name,
    storage_backend: 'local',
    download_url: `/api/v1/documents/${id}/download/`,
    preview_url: null,
    thumbnail_url: null,
    discipline: null,
    category: null,
    extra: {},
  };
}

const PDF = row('pdf-1', 'contract.pdf', '.pdf', 'application/pdf');
const SHEET = row('xlsx-1', 'bill.xlsx', '.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');

/** The File Manager around the pane: it clears the preview on Escape. */
function Page({ capture }: { capture: boolean }) {
  const [current, setCurrent] = useState<FileRow | null>(PDF);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') flushSync(() => setCurrent(null));
    };
    window.addEventListener('keydown', onKey, capture);
    return () => window.removeEventListener('keydown', onKey, capture);
  }, [capture]);
  return (
    <>
      <button type="button" onClick={() => setCurrent(SHEET)}>
        pick the spreadsheet
      </button>
      <button type="button" onClick={() => setCurrent(PDF)}>
        pick the pdf
      </button>
      <FilePreviewPane row={current} onClose={() => setCurrent(null)} onEmail={() => {}} />
    </>
  );
}

function renderPage(capture: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter initialEntries={['/files']}>
      <QueryClientProvider client={client}>
        <Page capture={capture} />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

async function openTheReader() {
  fireEvent.click(screen.getByTitle('Read this PDF here without leaving the page'));
  expect(await screen.findByTestId('inline-pdf-preview')).toBeInTheDocument();
}

function pressEscape() {
  act(() => {
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  });
}

beforeEach(() => cleanup());

describe('Escape in the PDF reader', () => {
  it('closes the reader and keeps the file selected', async () => {
    renderPage(false);
    await openTheReader();

    pressEscape();

    expect(screen.queryByTestId('inline-pdf-preview')).not.toBeInTheDocument();
    // The page never heard it, so the preview is still the PDF.
    expect(screen.getByTitle('Read this PDF here without leaving the page')).toBeInTheDocument();
  });

  it('does not open the next file in the reader, even when the page hears Escape first', async () => {
    // A page listener that runs before the reader's, whatever the reader does.
    renderPage(true);
    await openTheReader();

    pressEscape();
    fireEvent.click(screen.getByText('pick the spreadsheet'));

    expect(screen.queryByTestId('inline-pdf-preview')).not.toBeInTheDocument();

    // And the PDF itself comes back closed: the reader opens when asked.
    fireEvent.click(screen.getByText('pick the pdf'));
    expect(screen.queryByTestId('inline-pdf-preview')).not.toBeInTheDocument();
  });
});
