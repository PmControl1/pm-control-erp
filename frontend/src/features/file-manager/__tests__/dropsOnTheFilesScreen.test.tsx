// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// Dropping onto /files, as a person does it.
//
// AUD-033: the landing view, before any folder is opened, took no drops at
// all. The handlers lived on the file list, which the landing view does not
// show, so a drawing dropped there was opened by the browser instead.
//
// AUD-032: a folder dragged from the desktop arrives as one empty entry named
// after the folder. That entry was uploaded, as a 0-byte file, and nothing
// inside the folder was.
//
// What the server receives is read off the upload requests themselves.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

import { FileManagerPage } from '../FileManagerPage';
import { useProjectContextStore } from '@/stores/useProjectContextStore';
import { useUploadQueueStore } from '@/stores/useUploadQueueStore';
import { useAuthStore } from '@/stores/useAuthStore';

vi.mock('@/shared/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/shared/lib/api')>('@/shared/lib/api');
  return { ...actual, apiGet: vi.fn(), apiPost: vi.fn(), apiPatch: vi.fn(), apiDelete: vi.fn() };
});
vi.mock('react-router-dom', async () => vi.importActual('react-router-dom'));

import { apiGet } from '@/shared/lib/api';

const PROJECT_ID = 'p1';
const CATEGORY = 'Documents';
const LISTED = 'Foundation plan.pdf';

function serveApi() {
  vi.mocked(apiGet).mockImplementation((path: string) => {
    if (path.includes('/files/tree/')) {
      return Promise.resolve([{ id: 'document', label: CATEGORY, kind: 'category', file_count: 1, total_bytes: 2048 }]);
    }
    if (path.includes('/files/locations/')) return Promise.resolve({ locations: [] });
    if (path.includes('/v1/file-tags') || path.includes('/v1/file-favorites')) return Promise.resolve([]);
    if (path.includes('/files/')) {
      return Promise.resolve({
        items: [
          {
            id: 'f1',
            kind: 'document',
            name: LISTED,
            project_id: PROJECT_ID,
            size_bytes: 2048,
            mime_type: 'application/pdf',
            extension: '.pdf',
            modified_at: '2026-08-20T10:00:00Z',
            physical_path: '/files/f1.pdf',
            relative_path: 'f1.pdf',
            storage_backend: 'local',
            download_url: null,
            preview_url: null,
            thumbnail_url: null,
            discipline: null,
            category: null,
            extra: {},
          },
        ],
        total: 1,
      });
    }
    return Promise.resolve({ items: [], total: 0 });
  });
}

/** The name and size of every file that reached an upload endpoint. */
const uploaded: Array<{ name: string; size: number }> = [];

function fakeServer() {
  return vi.fn(async (_url: string, init?: RequestInit) => {
    const file = init?.body instanceof FormData ? init.body.get('file') : null;
    if (file instanceof File) uploaded.push({ name: file.name, size: file.size });
    return new Response('{}', { status: 201 });
  });
}

type Entry = {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  fullPath: string;
  file?: (ok: (f: File) => void) => void;
  createReader?: () => { readEntries: (ok: (e: Entry[]) => void) => void };
};

const fileEntry = (path: string): Entry => ({
  isFile: true,
  isDirectory: false,
  name: path.split('/').pop()!,
  fullPath: path,
  file: (ok) => ok(new File(['%PDF-1.4 drawing'], path.split('/').pop()!, { type: 'application/pdf' })),
});

const folderEntry = (path: string, children: Entry[]): Entry => ({
  isFile: false,
  isDirectory: true,
  name: path.split('/').pop()!,
  fullPath: path,
  createReader: () => {
    let done = false;
    return {
      readEntries: (ok) => {
        ok(done ? [] : children);
        done = true;
      },
    };
  },
});

/** A drop as the browser builds it: the folder is also in ``files``, as an empty File. */
function dataTransfer(entries: Entry[]) {
  return {
    types: ['Files'],
    items: entries.map((entry) => ({ kind: 'file', type: '', webkitGetAsEntry: () => entry })),
    files: entries.map((entry) => new File(entry.isDirectory ? [] : ['%PDF-1.4 drawing'], entry.name)),
    dropEffect: 'copy',
    effectAllowed: 'all',
  };
}

function dropOn(target: Element, entries: Entry[]) {
  const transfer = dataTransfer(entries);
  fireEvent.dragEnter(target, { dataTransfer: transfer });
  fireEvent.dragOver(target, { dataTransfer: transfer });
  fireEvent.drop(target, { dataTransfer: transfer });
}

function renderFileManager() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <FileManagerPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  uploaded.length = 0;
  vi.mocked(apiGet).mockReset();
  serveApi();
  vi.stubGlobal('fetch', fakeServer());
  useProjectContextStore.setState({ activeProjectId: PROJECT_ID, activeProjectName: 'Riverside' });
  useUploadQueueStore.setState({ tasks: [] } as never);
  // An editor drops the files: a viewer gets no drop zone (AUD-088).
  useAuthStore.setState({ userRole: 'editor' });
  localStorage.clear();
});

afterEach(() => vi.unstubAllGlobals());

describe('the landing view of /files', () => {
  it('takes a dropped file and uploads it', async () => {
    renderFileManager();
    // The folder card in the middle of the screen, not the tree at the side.
    const main = document.querySelector('main')!;
    const card = (await within(main).findAllByRole('button', { name: new RegExp(CATEGORY) }))[0]!;

    dropOn(card, [fileEntry('/Протокол от оглед.pdf')]);

    await waitFor(() => expect(uploaded.map((u) => u.name)).toEqual(['Протокол от оглед.pdf']));
  });
});

describe('a folder dropped on an open category', () => {
  it('uploads what is inside it, every sub-folder down, and not the folder', async () => {
    const user = userEvent.setup();
    renderFileManager();
    await user.click((await screen.findAllByRole('button', { name: new RegExp(CATEGORY) }))[0]!);
    const listed = await screen.findByTitle(LISTED);

    dropOn(listed, [
      folderEntry('/Чертежи', [
        fileEntry('/Чертежи/Ситуация.pdf'),
        folderEntry('/Чертежи/Етаж 1', [fileEntry('/Чертежи/Етаж 1/Разрез.pdf')]),
      ]),
    ]);

    await waitFor(() => expect(uploaded.map((u) => u.name).sort()).toEqual(['Ситуация.pdf', 'Разрез.pdf'].sort()));
    expect(uploaded.some((u) => u.name === 'Чертежи' || u.size === 0)).toBe(false);
  });
});

describe('a viewer on /files (AUD-088)', () => {
  it('is offered no upload and a dropped file goes nowhere', async () => {
    useAuthStore.setState({ userRole: 'viewer' });
    renderFileManager();
    const main = document.querySelector('main')!;
    const card = (await within(main).findAllByRole('button', { name: new RegExp(CATEGORY) }))[0]!;

    expect(screen.queryByRole('button', { name: /upload files/i })).toBeNull();
    dropOn(card, [fileEntry('/Протокол от оглед.pdf')]);

    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(uploaded).toEqual([]);
  });
});

describe('the upload dialog', () => {
  it('offers a folder picker whose files are uploaded', async () => {
    const { UploadDialog } = await import('../components/UploadDialog');
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <UploadDialog open projectId={PROJECT_ID} defaultKind="document" onClose={() => {}} />
      </QueryClientProvider>,
    );
    const input = screen.getByTestId('upload-folder-input');
    expect(input).toHaveAttribute('webkitdirectory');

    const picked = ['Обект/Етаж 1/План.pdf', 'Обект/Етаж 2/План.pdf'].map((path) => {
      const file = new File(['%PDF-1.4 drawing'], path.split('/').pop()!, { type: 'application/pdf' });
      Object.defineProperty(file, 'webkitRelativePath', { value: path });
      return file;
    });
    fireEvent.change(input, { target: { files: picked } });

    await waitFor(() =>
      expect(uploaded.map((u) => u.name).sort()).toEqual(['Обект - Етаж 1 - План.pdf', 'Обект - Етаж 2 - План.pdf']),
    );
  });
});
