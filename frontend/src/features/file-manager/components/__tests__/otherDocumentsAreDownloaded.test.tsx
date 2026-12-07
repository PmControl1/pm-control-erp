// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/** Opening a spreadsheet or a mesh from /files downloads it (AUD-036).
 *
 *  Every `document` without a viewer of its own used to open in PDF Takeoff,
 *  the document kind's first module. Takeoff refused it with a 400 and the
 *  user was left on an empty PDF upload screen. The routing rules are covered
 *  in ``kindModule.test.ts``; this covers the two surfaces that act on them
 *  without going through the page: the preview pane's primary button and the
 *  right-click menu.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';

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
  return { ...actual, downloadProtectedFile: vi.fn(async () => undefined) };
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
import { FileContextMenu } from '../FileContextMenu';
import { downloadProtectedFile } from '@/features/file-manager/api';
import type { FileRow } from '../../types';

function row(name: string, extension: string): FileRow {
  return {
    id: `doc-${extension}`,
    kind: 'document',
    name,
    project_id: 'proj-1',
    size_bytes: 2048,
    mime_type: 'application/octet-stream',
    extension,
    modified_at: '2026-05-20T08:00:00Z',
    physical_path: `/uploads/${name}`,
    relative_path: name,
    storage_backend: 'local',
    download_url: `/api/v1/documents/doc-${extension}/download/`,
    preview_url: null,
    thumbnail_url: null,
    discipline: null,
    category: null,
    extra: {},
  };
}

let where = '';
function Where() {
  where = useLocation().pathname;
  return null;
}

function inFiles(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter initialEntries={['/files']}>
      <QueryClientProvider client={client}>
        {node}
        <Where />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  cleanup();
  vi.mocked(downloadProtectedFile).mockClear();
});

describe.each([
  ['количествена-сметка.xlsx', '.xlsx'],
  ['tower-shell.obj', '.obj'],
])('%s', (name, extension) => {
  it('downloads from the preview pane instead of leaving /files', async () => {
    const file = row(name, extension);
    inFiles(<FilePreviewPane row={file} onClose={() => {}} onEmail={() => {}} />);

    fireEvent.click(screen.getByTitle('Download this file to open it in its own program'));

    await waitFor(() => expect(downloadProtectedFile).toHaveBeenCalledWith(file.download_url, name));
    expect(where).toBe('/files');
  });

  it('offers no "Open in" item in the menu, only Download', () => {
    inFiles(
      <FileContextMenu row={row(name, extension)} x={10} y={10} onClose={() => {}} onRename={() => {}} onDelete={() => {}} />,
    );

    expect(screen.queryByText(/Open in/)).not.toBeInTheDocument();
    expect(screen.getByText('Download')).toBeInTheDocument();
  });
});
