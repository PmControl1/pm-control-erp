// @vitest-environment jsdom
/**
 * AUD-023: opening a methodology that doesn't exist showed a grey skeleton
 * forever. The skeleton was returned while `!draft`, and a failed fetch never
 * fills the draft, so the error branch below it could not be reached.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('../api', () => ({
  toNum: (v: unknown) => (typeof v === 'number' ? v : Number(v) || 0),
  methodologyApi: {
    get: vi.fn(),
    update: vi.fn(),
    listTemplates: vi.fn().mockResolvedValue([]),
    list: vi.fn().mockResolvedValue([]),
    getActive: vi.fn().mockResolvedValue(null),
  },
}));

import { methodologyApi } from '../api';
import { MethodologyEditorPage } from '../MethodologyEditorPage';
import { useProjectContextStore } from '@/stores/useProjectContextStore';

describe('MethodologyEditorPage', () => {
  beforeEach(() => {
    useProjectContextStore.setState({ activeProjectId: 'p-1' } as never);
  });

  it('says it could not load a methodology that is not there', async () => {
    vi.mocked(methodologyApi.get).mockRejectedValue(Object.assign(new Error('Not Found'), { status: 404 }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/methodologies/does-not-exist']}>
          <Routes>
            <Route path="/methodologies/:methodologyId" element={<MethodologyEditorPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Could not load this methodology.')).toBeTruthy();
  });
});
