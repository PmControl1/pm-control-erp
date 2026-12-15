// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// Acceptance tests for:
// - Надзор "All open items" tab: queries ONLY enabled sources under
//   `pm_supervision`, shows no rows from hidden modules and no warning banners,
//   includes open inspections & supervision visits, and never deep-links to a
//   hidden screen.
// - КСС (/boq) without financials permission: shows a clean no-access message
//   rather than an error banner when the backend returns HTTP 403.

import type { ReactNode } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';

const mocks = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPost: vi.fn(),
  fetchMarkups: vi.fn(),
  fetchPunchItems: vi.fn(),
  fetchNCRs: vi.fn(),
  clashIssues: vi.fn(),
  fetchNeighbourIssues: vi.fn(),
  fetchBcfTopicsSafe: vi.fn(),
  fetchInspections: vi.fn(),
  fetchVisits: vi.fn(),
  listForProjects: vi.fn(),
}));

vi.mock('@/shared/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/shared/lib/api')>('@/shared/lib/api');
  return { ...actual, apiGet: mocks.apiGet, apiPost: mocks.apiPost };
});

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: { defaultValue?: unknown }) =>
      typeof opts?.defaultValue === 'string' ? opts.defaultValue : key,
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
  Trans: ({ children }: { children: ReactNode }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

vi.mock('@/features/markups/api', () => ({ fetchMarkups: mocks.fetchMarkups }));
vi.mock('@/features/punchlist/api', () => ({ fetchPunchItems: mocks.fetchPunchItems }));
vi.mock('@/features/ncr/api', () => ({ fetchNCRs: mocks.fetchNCRs }));
vi.mock('@/features/clash/api', () => ({ clashApi: { issues: mocks.clashIssues } }));
vi.mock('@/features/site-logistics/api', () => ({ fetchNeighbourIssues: mocks.fetchNeighbourIssues }));
vi.mock('@/features/issues/bcfSource', () => ({
  bcfSourceAvailable: true,
  fetchBcfTopicsSafe: mocks.fetchBcfTopicsSafe,
}));
vi.mock('@/features/inspections/api', () => ({ fetchInspections: mocks.fetchInspections }));
vi.mock('@/features/site-supervision/api', () => ({ fetchVisits: mocks.fetchVisits }));

vi.mock('@/features/boq/api', async () => {
  const actual = await vi.importActual<typeof import('@/features/boq/api')>('@/features/boq/api');
  return {
    ...actual,
    boqApi: {
      ...actual.boqApi,
      listForProjects: mocks.listForProjects,
    },
  };
});

import { ApiError } from '@/shared/lib/api';
import { IssuesHubPage } from '@/features/issues/IssuesHubPage';
import { BOQListPage } from '@/features/boq/BOQListPage';
import { PM_SUPERVISION_PROFILE } from '@/app/layout/workspaces';
import { useAuthStore } from '@/stores/useAuthStore';
import { useModuleStore } from '@/stores/useModuleStore';
import { useProjectContextStore } from '@/stores/useProjectContextStore';

function LocationReadout() {
  const loc = useLocation();
  return <span data-testid="nav-location">{loc.pathname + loc.search}</span>;
}

function renderPage(node: ReactNode, initialEntry = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <LocationReadout />
        {node}
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
  useAuthStore.setState({ isAuthenticated: true, userRole: 'editor', userId: 'staff-1', accessToken: null });
  useModuleStore.setState({ enabledModules: {}, hiddenGroups: [] });
  useProjectContextStore.setState({ activeProjectId: 'proj-a', activeProjectName: 'Project Alpha' });

  mocks.fetchPunchItems.mockResolvedValue({
    items: [
      {
        id: 'p-1',
        title: 'Plaster crack corridor 2',
        status: 'open',
        priority: 'high',
        assigned_to: null,
        assigned_to_name: 'Ivan',
        due_date: '2026-12-20',
        created_at: '2026-12-01T08:00:00Z',
      },
    ],
    total: 1,
  });
  mocks.fetchNCRs.mockResolvedValue({
    items: [
      {
        id: 'ncr-1',
        ncr_number: 7,
        title: 'Rebar cover below spec',
        status: 'identified',
        severity: 'major',
        created_at: '2026-12-02T09:00:00Z',
      },
    ],
    total: 1,
  });
  mocks.fetchInspections.mockResolvedValue({
    items: [
      {
        id: 'ins-open',
        project_id: 'proj-a',
        inspection_number: 'INS-001',
        title: 'Waterproofing check',
        inspection_type: 'waterproofing',
        inspector: 'Elena',
        date: '2026-12-18',
        location: 'Roof',
        result: null,
        status: 'scheduled',
        checklist: [],
        notes: '',
        created_by: null,
        created_at: '2026-12-03T10:00:00Z',
        updated_at: '2026-12-03T10:00:00Z',
      },
      {
        id: 'ins-closed',
        project_id: 'proj-a',
        inspection_number: 'INS-002',
        title: 'Closed inspection should not appear',
        inspection_type: 'structural',
        inspector: 'Elena',
        date: '2026-12-01',
        location: 'Slab',
        result: 'pass',
        status: 'completed',
        checklist: [],
        notes: '',
        created_by: null,
        created_at: '2026-12-01T10:00:00Z',
        updated_at: '2026-12-01T10:00:00Z',
      },
    ],
    total: 2,
  });
  mocks.fetchVisits.mockResolvedValue([
    {
      id: 'vis-open',
      project_id: 'proj-a',
      planned_date: '2026-12-22',
      actual_date: null,
      visitor: 'Georgi',
      discipline: 'structure',
      status: 'planned',
      summary: 'Column pour supervision',
      photo_refs: [],
      metadata: {},
      created_by: null,
      created_at: '2026-12-04T11:00:00Z',
      updated_at: '2026-12-04T11:00:00Z',
    },
    {
      id: 'vis-reported',
      project_id: 'proj-a',
      planned_date: '2026-12-01',
      actual_date: '2026-12-01',
      visitor: 'Georgi',
      discipline: 'architecture',
      status: 'reported',
      summary: 'Completed visit should not appear',
      photo_refs: [],
      metadata: {},
      created_by: null,
      created_at: '2026-12-01T11:00:00Z',
      updated_at: '2026-12-01T11:00:00Z',
    },
  ]);
  mocks.fetchMarkups.mockRejectedValue(new ApiError(403, 'Forbidden', { detail: 'Hidden module' }));
  mocks.clashIssues.mockRejectedValue(new ApiError(403, 'Forbidden', { detail: 'Hidden module' }));
  mocks.fetchNeighbourIssues.mockRejectedValue(new ApiError(403, 'Forbidden', { detail: 'Hidden module' }));
  mocks.fetchBcfTopicsSafe.mockRejectedValue(new ApiError(403, 'Forbidden', { detail: 'Hidden module' }));
});

afterEach(() => cleanup());

describe('Надзор all-open-items tab (IssuesHubPage) under pm_supervision', () => {
  it('queries only enabled sources, raises zero warning banners, and deep-links only to /supervision tabs', async () => {
    mocks.apiGet.mockImplementation((path: string) => {
      if (path === '/v1/deployment-workspace/') {
        return Promise.resolve({
          configured: true,
          active_profile: PM_SUPERVISION_PROFILE,
          enabled_extra_screens: [],
          overrides_user_profile: true,
        });
      }
      if (path.startsWith('/v1/projects/')) {
        return Promise.resolve([{ id: 'proj-a', name: 'Project Alpha' }]);
      }
      return Promise.resolve([]);
    });

    renderPage(<IssuesHubPage />, '/supervision?tab=all');

    // Open rows from all four enabled supervision sources render.
    expect(await screen.findByText('Plaster crack corridor 2')).toBeTruthy();
    expect(screen.getByText('Rebar cover below spec')).toBeTruthy();
    expect(screen.getByText('Waterproofing check')).toBeTruthy();
    expect(screen.getByText('Column pour supervision')).toBeTruthy();

    // Closed/terminal rows are excluded.
    expect(screen.queryByText('Closed inspection should not appear')).toBeNull();
    expect(screen.queryByText('Completed visit should not appear')).toBeNull();

    // Hidden modules were NEVER queried (zero 403s, zero partial-failure warning banner).
    expect(mocks.fetchMarkups).not.toHaveBeenCalled();
    expect(mocks.clashIssues).not.toHaveBeenCalled();
    expect(mocks.fetchNeighbourIssues).not.toHaveBeenCalled();
    expect(mocks.fetchBcfTopicsSafe).not.toHaveBeenCalled();
    expect(screen.queryByText(/Some sources could not be loaded/i)).toBeNull();

    // Clicking a row deep-links into the consolidated /supervision tab, never a hidden route.
    fireEvent.click(screen.getByText('Rebar cover below spec'));
    await waitFor(() =>
      expect(screen.getByTestId('nav-location').textContent).toBe('/supervision?tab=ncr&highlight=ncr-1'),
    );
  });

  it('negative control: queries all standard sources when deployment is not pm_supervision', async () => {
    mocks.apiGet.mockImplementation((path: string) => {
      if (path === '/v1/deployment-workspace/') {
        return Promise.resolve({
          configured: false,
          active_profile: null,
          enabled_extra_screens: [],
          overrides_user_profile: false,
        });
      }
      if (path.startsWith('/v1/projects/')) {
        return Promise.resolve([{ id: 'proj-a', name: 'Project Alpha' }]);
      }
      return Promise.resolve([]);
    });
    mocks.fetchMarkups.mockResolvedValue([]);
    mocks.clashIssues.mockResolvedValue({ items: [] });
    mocks.fetchNeighbourIssues.mockResolvedValue({ items: [] });
    mocks.fetchBcfTopicsSafe.mockResolvedValue([]);

    renderPage(<IssuesHubPage />, '/issues');

    expect(await screen.findByText('Plaster crack corridor 2')).toBeTruthy();
    expect(mocks.fetchMarkups).toHaveBeenCalled();
    expect(mocks.clashIssues).toHaveBeenCalled();
    expect(mocks.fetchNeighbourIssues).toHaveBeenCalled();
    expect(mocks.fetchInspections).not.toHaveBeenCalled();
    expect(mocks.fetchVisits).not.toHaveBeenCalled();
  });
});

describe('КСС (BOQListPage) 403 no-access handling', () => {
  it('shows the calm no-access message (not an error banner) when BOQ returns 403 without financials', async () => {
    mocks.apiGet.mockImplementation((path: string) => {
      if (path.startsWith('/v1/projects/')) {
        return Promise.resolve([
          { id: 'proj-a', name: 'Project Alpha', currency: 'EUR', classification_standard: 'bg' },
        ]);
      }
      return Promise.resolve({});
    });
    mocks.listForProjects.mockRejectedValue(
      new ApiError(403, 'Forbidden', { detail: 'Financials permission required to access BOQ endpoints' }),
    );

    renderPage(<BOQListPage />, '/boq');

    const noAccess = await screen.findByTestId('no-access-message');
    expect(noAccess.textContent).toContain('No access');
    expect(noAccess.textContent).toContain('BOQ and financial data');
    // No generic "Couldn't load this" error banner or Retry error button, and no New Estimate CTA.
    expect(screen.queryByText(/Couldn’t load this/i)).toBeNull();
    expect(screen.queryByText('New Estimate')).toBeNull();
  });

  it('negative control: renders BOQ list normally when financials access is granted', async () => {
    mocks.apiGet.mockImplementation((path: string) => {
      if (path.startsWith('/v1/projects/')) {
        return Promise.resolve([
          { id: 'proj-a', name: 'Project Alpha', currency: 'EUR', classification_standard: 'bg' },
        ]);
      }
      return Promise.resolve({});
    });
    mocks.listForProjects.mockResolvedValue({
      'proj-a': [
        {
          id: 'boq-1',
          project_id: 'proj-a',
          name: 'Synthetic Structural BOQ',
          description: '',
          status: 'draft',
          created_at: '2026-12-01T00:00:00Z',
          position_count: 10,
          grand_total: '25000.00',
        },
      ],
    });

    renderPage(<BOQListPage />, '/boq');

    expect(await screen.findByText('Synthetic Structural BOQ')).toBeTruthy();
    expect(screen.queryByTestId('no-access-message')).toBeNull();
  });
});
