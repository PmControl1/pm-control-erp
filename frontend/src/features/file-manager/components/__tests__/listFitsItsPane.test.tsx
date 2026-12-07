// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * The list fits the pane it is given, not the window (AUD-037).
 *
 * At 1440x900 the list sits between the sidebar, the folder tree and the
 * preview pane in about 615 px. Nine columns at their natural width took all
 * of it, so every name showed one letter ("v…", "Ч…") and "Open in" was cut
 * off. The list now measures its pane and lets the least useful columns go.
 *
 * jsdom lays nothing out, so the pane's width is reported by a stand-in
 * ResizeObserver. That the result reads well at 1440 was checked in a browser.
 */

import type { ReactElement } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: { defaultValue?: string }) => opts?.defaultValue ?? key,
    i18n: { language: 'en' },
  }),
}));
vi.mock('@/shared/ui/DateDisplay', () => ({
  DateDisplay: ({ value }: { value: string }) => <span>{value}</span>,
}));

import { FileList } from '../FileList';
import type { FileRow } from '../../types';

const NAME = 'Количествена сметка - Етаж 3 - ревизия Б.xlsx';
const ROWS = [
  {
    id: 'f1',
    name: NAME,
    kind: 'document',
    size_bytes: 91_000,
    modified_at: '2026-07-02T10:00:00Z',
    discipline: 'Architectural',
    extension: '.pdf',
    extra: { cde_state: 'wip', version: 1 },
  },
] as unknown as FileRow[];

/** A ResizeObserver that reports one width for whatever it watches. */
let reportedWidth = 0;
class FixedWidthObserver {
  constructor(private readonly callback: ResizeObserverCallback) {}
  observe(target: Element) {
    this.callback([{ target, contentRect: { width: reportedWidth } } as unknown as ResizeObserverEntry], this as never);
  }
  unobserve() {}
  disconnect() {}
}

function withClient(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{ui}</QueryClientProvider>;
}

function listAt(width: number) {
  reportedWidth = width;
  act(() => {
    render(
      withClient(
        <FileList
          items={ROWS}
          selectedIds={new Set()}
          onSelect={() => undefined}
          onOpen={() => undefined}
          sort="name"
          onSortChange={() => undefined}
          onToggleFavorite={() => undefined}
        />,
      ),
    );
  });
  const headers = [...document.querySelectorAll('thead th')].map((th) => th.textContent?.trim() ?? '');
  const cells = document.querySelectorAll('tbody tr:first-child td').length;
  return { headers, cells };
}

beforeEach(() => vi.stubGlobal('ResizeObserver', FixedWidthObserver));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the file list in a 615 px pane, as at 1440x900', () => {
  it('drops discipline, status, version and type, and keeps name, size and date', () => {
    const { headers } = listAt(615);

    expect(headers).toEqual(expect.arrayContaining(['Name', 'Size', 'Modified']));
    for (const gone of ['Discipline', 'Status', 'Ver.', 'Type']) expect(headers).not.toContain(gone);
  });

  it('keeps the open action as an icon that still says what it does', () => {
    listAt(615);

    const open = screen.getByRole('button', { name: 'View' });
    expect(open).toHaveTextContent('');
  });

  it('gives the name a floor instead of a letter', () => {
    listAt(615);

    expect(screen.getByTitle(NAME).parentElement).toHaveClass('min-w-[12rem]');
  });

  it('draws one cell per header', () => {
    const { headers, cells } = listAt(615);
    expect(cells).toBe(headers.length);
  });
});

describe('the file list with room to spare', () => {
  it('shows every column, labelled', () => {
    const { headers, cells } = listAt(1200);

    expect(headers).toEqual(
      expect.arrayContaining(['Name', 'Type', 'Status', 'Ver.', 'Size', 'Modified', 'Discipline', 'Open in']),
    );
    expect(cells).toBe(headers.length);
    expect(screen.getByRole('button', { name: 'View' })).toHaveTextContent('View');
  });
});
