// The upload panel of "New request": every project the user can open is
// offered without setup, PDFs and photos are accepted, Ctrl+V adds a pasted
// screenshot under a name of its own, and anything else is left out.
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

import type { Status } from './api';
import { NewRequestTab } from './NewRequestTab';

const createBatch = vi.hoisted(() => vi.fn());

vi.mock('./api', async (importOriginal) => {
  const real = await importOriginal<typeof import('./api')>();
  return {
    ...real,
    iskaniaApi: {
      ...real.iskaniaApi,
      projects: vi.fn(() => Promise.resolve({ items: [{ project_id: 'p1', project_name: 'Обект Пример' }], total: 1 })),
      batches: vi.fn(() => Promise.resolve({ items: [], total: 0, offset: 0, limit: 20 })),
      createBatch: (...args: unknown[]) => createBatch(...args),
    },
  };
});

const STATUS: Status = {
  enabled: true,
  extraction_available: true,
  extraction_reason: '',
  external_processing: true,
  key_configured: true,
  model: 'claude-opus-5-5',
  is_admin: false,
  max_files: 20,
  max_pages: 150,
  max_file_mb: 40,
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <NewRequestTab status={STATUS} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function paste(files: File[]) {
  const event = new Event('paste', { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clipboardData', { value: { files } });
  act(() => {
    window.dispatchEvent(event);
  });
}

describe('NewRequestTab upload panel', () => {
  beforeEach(() => {
    createBatch.mockReset();
    createBatch.mockResolvedValue({ id: 'b1' });
  });

  it('offers the project without any setup and picks the only one', async () => {
    renderPanel();
    const select = (await screen.findByRole('combobox')) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe('p1'));
    expect(screen.getByRole('option', { name: 'Обект Пример' })).toBeInTheDocument();
    expect(screen.queryByText(/administrator/i)).not.toBeInTheDocument();
  });

  it('takes PDFs and photos from the file chooser and leaves other files out', async () => {
    const { container } = renderPanel();
    const select = (await screen.findByRole('combobox')) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe('p1'));
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input.accept).toContain('image/*');
    const pdf = new File(['%PDF-1.4'], 'faktura.pdf', { type: 'application/pdf' });
    const photo = new File(['jpeg'], 'protokol.jpg', { type: 'image/jpeg' });
    const text = new File(['hi'], 'notes.txt', { type: 'text/plain' });
    fireEvent.change(input, { target: { files: [pdf, photo, text] } });
    expect(screen.getByText('faktura.pdf')).toBeInTheDocument();
    expect(screen.getByText('protokol.jpg')).toBeInTheDocument();
    expect(screen.queryByText('notes.txt')).not.toBeInTheDocument();
  });

  it('adds a pasted screenshot under its own name and uploads it', async () => {
    renderPanel();
    const select = (await screen.findByRole('combobox')) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe('p1'));
    paste([new File(['png'], 'image.png', { type: 'image/png' })]);
    const listed = await screen.findByText(/^paste-\d{14}-1\.png$/);
    expect(listed).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Process the documents/ }));
    await waitFor(() => expect(createBatch).toHaveBeenCalledTimes(1));
    const [projectId, files] = createBatch.mock.calls[0] as [string, File[]];
    expect(projectId).toBe('p1');
    expect(files.map((f) => f.name)).toEqual([listed.textContent]);
  });
});
