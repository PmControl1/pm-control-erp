// The review screen and the request's version: every change quotes the
// version the previous answer left, changes made in quick succession run one
// after another, and a refusal for a changed request reloads it instead of
// leaving the screen stuck on an old copy.
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

import { ApiError } from '@/shared/lib/api';
import { useToastStore } from '@/stores/useToastStore';

import { errorCode, IskaniaError, type IskaniaRequest } from './api';
import { ReviewScreen } from './ReviewScreen';

const server = vi.hoisted(() => ({
  version: 3,
  request: vi.fn(),
  updateRequest: vi.fn(),
}));

vi.mock('./api', async (importOriginal) => {
  const real = await importOriginal<typeof import('./api')>();
  return {
    ...real,
    iskaniaApi: {
      ...real.iskaniaApi,
      request: (...args: unknown[]) => server.request(...args),
      updateRequest: (...args: unknown[]) => server.updateRequest(...args),
    },
  };
});

const CONCERN = {
  id: 'reading_concern',
  code: 'reading_concern',
  field: '',
  blocking: true,
  params: { text: 'Фактурата се позовава на протокол, който не е приложен.' },
  acknowledgeable: true,
  resolved: false,
  resolution: null,
  origin: 'reading',
};

function request(version: number, notes = ''): IskaniaRequest {
  return {
    id: 'r1',
    project_id: 'p1',
    project_name: 'Обект Пример',
    batch_id: null,
    status: 'needs_review',
    review_flags: [],
    number: null,
    number_display: null,
    draft_reference: 'ЧЕРНОВА-1',
    supplier_name: 'Изпълнител Пример ЕООД',
    invoice_number: '0000000001',
    invoice_date: '2026-03-05',
    currency: 'EUR',
    payable: '1200.00',
    fields: {},
    disagreements: [CONCERN],
    blockers: [CONCERN],
    warnings: [],
    corrections: [],
    pages: [],
    notes,
    row_version: version,
    issue_version: 0,
    issued_at: null,
    outputs: {},
    signed_covers: [],
  };
}

function conflict(): ApiError {
  return new ApiError(409, 'Conflict', {
    detail: { code: 'iskania_version_conflict', message: 'The request changed since you opened it' },
  });
}

function renderScreen() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ReviewScreen requestId="r1" onBack={() => undefined} onOpenRequest={() => undefined} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('errorCode', () => {
  it('reads the code from either client', () => {
    expect(errorCode(conflict())).toBe('iskania_version_conflict');
    expect(errorCode(new IskaniaError('x', 'iskania_duplicate_upload', {}, 409))).toBe('iskania_duplicate_upload');
    expect(errorCode(new Error('x'))).toBeNull();
  });
});

describe('ReviewScreen versions', () => {
  beforeEach(() => {
    server.version = 3;
    server.request.mockReset();
    server.updateRequest.mockReset();
    server.request.mockImplementation(() => Promise.resolve(request(server.version)));
    useToastStore.setState({ toasts: [] });
  });

  it('runs two quick saves one after the other, each with the newest version', async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.updateRequest.mockImplementation(async (_id: string, body: { expected_version: number; notes?: string }) => {
      if (body.expected_version !== server.version) throw conflict();
      if (server.version === 3) await gate;
      server.version += 1;
      return request(server.version, body.notes ?? '');
    });
    renderScreen();
    const notes = (await screen.findByLabelText('Notes')) as HTMLTextAreaElement;

    fireEvent.change(notes, { target: { value: 'първа бележка' } });
    fireEvent.blur(notes);
    fireEvent.change(notes, { target: { value: 'втора бележка' } });
    fireEvent.blur(notes);
    release();

    await waitFor(() => expect(server.updateRequest).toHaveBeenCalledTimes(2));
    const versions = server.updateRequest.mock.calls.map((c) => (c[1] as { expected_version: number }).expected_version);
    expect(versions).toEqual([3, 4]);
    expect(useToastStore.getState().toasts).toHaveLength(0);
  });

  it('reloads the request when the server says it changed, so the next try works', async () => {
    server.updateRequest.mockImplementationOnce(() => {
      server.version = 5; // changed elsewhere meanwhile
      return Promise.reject(conflict());
    });
    renderScreen();
    const note = await screen.findByPlaceholderText('Why this is acceptable (required)');
    fireEvent.change(note, { target: { value: 'протоколът не е нужен' } });
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }));

    await waitFor(() => expect(server.request).toHaveBeenCalledTimes(2));
    const toasts = useToastStore.getState().toasts;
    expect(toasts.map((t) => t.type)).toEqual(['warning']);
    expect(toasts[0]!.title).toMatch(/current version is shown/);

    server.updateRequest.mockImplementationOnce((_id: string, body: { expected_version: number }) =>
      Promise.resolve({ ...request(body.expected_version + 1), blockers: [] }),
    );
    fireEvent.change(note, { target: { value: 'протоколът не е нужен' } });
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(server.updateRequest).toHaveBeenCalledTimes(2));
    expect((server.updateRequest.mock.calls[1]![1] as { expected_version: number }).expected_version).toBe(5);
  });

  it('shows what the reading noticed as a warning, with Generate available', async () => {
    server.request.mockImplementation(() =>
      Promise.resolve({ ...request(3), blockers: [], warnings: [{ ...CONCERN, blocking: false }] }),
    );
    renderScreen();
    expect(await screen.findByText('Worth a look before you generate')).toBeInTheDocument();
    expect(screen.getByText(/не е приложен/)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Why this is acceptable (required)')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generate the PDF' })).toBeEnabled();
  });
});
