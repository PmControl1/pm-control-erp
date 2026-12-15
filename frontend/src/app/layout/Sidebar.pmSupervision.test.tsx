// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// Acceptance tests for the 13-item PM Control sidebar, admin-only "More modules"
// screen switches, profile restoration, and route/locale completeness (T03b).

import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { ReactNode } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, within, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

const api = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPut: vi.fn(),
  apiPost: vi.fn(),
  apiPatch: vi.fn(),
  apiDelete: vi.fn(),
}));

vi.mock('@/shared/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/shared/lib/api')>('@/shared/lib/api');
  return { ...actual, ...api };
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

vi.mock('@/shared/lib/useI18nReady', () => ({ useI18nReady: () => 0 }));
vi.mock('./CustomBranding', () => ({ CustomBranding: () => null }));
vi.mock('@/shared/ui/UpdateChecker', () => ({ UpdateNotification: () => null, UpdateBadge: () => null }));
vi.mock('@/features/modules/RequestCustomModuleDialog', () => ({
  RequestCustomModuleDialog: () => null,
}));
vi.mock('@/shared/hooks/useSidebarBadges', () => ({
  useSidebarBadges: () => ({ tasks: 0, rfi: 0, safety: 0 }),
}));
vi.mock('@/shared/hooks/useHiddenModules', () => ({
  useHiddenModules: () => ({ hiddenModules: ['/projects', '/files'], setHiddenModules: vi.fn() }),
}));
vi.mock('@/features/projects/useProjectProfile', () => ({
  useActiveProjectProfile: () => ({ projectId: null, profile: undefined, isLoading: false }),
  buildModuleGate: () => ({ active: false, byRoute: () => null }),
}));

import { Sidebar } from './Sidebar';
import {
  PM_SUPERVISION_PROFILE,
  PM_SUPERVISION_WORKSPACE,
  resolveWorkspace,
} from './workspaces';
import { getRouteIcon } from './routeIcons';
import { useAuthStore } from '@/stores/useAuthStore';
import { useModuleStore } from '@/stores/useModuleStore';
import { useViewModeStore } from '@/stores/useViewModeStore';

const EXPECTED_13_ROUTES = [
  '/pm-search',
  '/projects',
  '/files',
  '/pm-budget',
  '/pm-contracts',
  '/contacts',
  '/drawings',
  '/boq',
  '/supervision',
  '/planning',
  '/site-diary',
  '/meetings',
  '/pm-review',
];

function readRepoFile(fromFrontend: string): string {
  const candidates = [
    resolve(process.cwd(), fromFrontend),
    resolve(process.cwd(), 'frontend', fromFrontend),
  ];
  const found = candidates.find(existsSync);
  if (!found) throw new Error(`cannot find ${fromFrontend}`);
  return readFileSync(found, 'utf8');
}

function mockDeployment(
  activeProfile: string | null,
  extraScreens: string[] = [],
  userProfile: string | null = 'general_contractor',
) {
  api.apiGet.mockImplementation((path: string) => {
    if (path === '/v1/deployment-workspace/') {
      return Promise.resolve({
        configured: activeProfile !== null,
        active_profile: activeProfile,
        enabled_extra_screens: extraScreens,
        overrides_user_profile: activeProfile === PM_SUPERVISION_PROFILE,
        updated_at: activeProfile ? '2026-12-14T10:00:00+00:00' : null,
      });
    }
    if (path === '/v1/users/me/onboarding/') {
      return Promise.resolve({ completed: true, company_type: userProfile });
    }
    return Promise.resolve([]);
  });
}

function renderSidebar(entry = '/pm-search') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <Sidebar />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const nav = () => screen.getByRole('navigation', { name: 'Main navigation' });

function navHrefs(root: HTMLElement = nav()): string[] {
  return within(root)
    .getAllByRole('link')
    .map((a) => a.getAttribute('href') ?? '')
    .filter((href) => href !== '/modules' && href !== '/modules/developer-guide');
}

beforeEach(() => {
  localStorage.clear();
  api.apiGet.mockReset();
  api.apiPut.mockReset();
  useAuthStore.setState({ isAuthenticated: true, userRole: 'editor', userId: 'staff-1', accessToken: null });
  useModuleStore.setState({ enabledModules: {}, hiddenGroups: [] });
  useViewModeStore.getState().setMode('simple');
});

afterEach(() => cleanup());

describe('PM_SUPERVISION_WORKSPACE contract', () => {
  it('defines the exact 13 routes in T03b order and mounts every route in App.tsx', () => {
    const resolved = resolveWorkspace(PM_SUPERVISION_WORKSPACE);
    expect(resolved.map((item) => item.to)).toEqual(EXPECTED_13_ROUTES);

    const appSource = readRepoFile('src/app/App.tsx');
    for (const item of resolved) {
      expect(appSource.includes(`path="${item.to}"`), `${item.to} missing in App.tsx`).toBe(true);
      expect(getRouteIcon(item.to), `${item.to} missing icon in routeIcons.ts`).toBeTruthy();
    }
  });
});

describe('Sidebar under pm_supervision', () => {
  it('shows staff strictly the 13 items in order with no More modules and preserves About/licence links', async () => {
    // Even if the staff user had Advanced mode and general_contractor saved,
    // pm_supervision overrides both and enforces the 13-item sidebar.
    useViewModeStore.getState().setMode('advanced');
    mockDeployment(PM_SUPERVISION_PROFILE, [], 'general_contractor');
    renderSidebar('/supervision?tab=ncr');

    const workspace = await screen.findByTestId('sidebar-workspace');
    await waitFor(() => expect(navHrefs(workspace)).toEqual(EXPECTED_13_ROUTES));

    // Entire <nav> for staff contains ONLY those 13 links (no Learn card, no More modules, no Add module).
    expect(within(nav()).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(EXPECTED_13_ROUTES);
    expect(screen.queryByTestId('sidebar-more-modules')).toBeNull();

    // Active highlight stays on /supervision across its sub-tabs.
    const supervisionLink = within(workspace)
      .getAllByRole('link')
      .find((a) => a.getAttribute('href') === '/supervision')!;
    expect(supervisionLink.className).toContain('font-semibold');

    // R13: About tile stays untouched in the sidebar footer for staff, and
    // the AGPL-3.0 / source link markup remains intact in Sidebar.tsx.
    const aside = screen.getByTestId('app-sidebar');
    expect(within(aside).getByRole('button', { name: 'sidebar.admin_grid.about' })).toBeTruthy();
    const sidebarSource = readRepoFile('src/app/layout/Sidebar.tsx');
    expect(sidebarSource).toContain('href="/api/source"');
    expect(sidebarSource).toContain('AGPL-3.0');
  });

  it('shows More modules only to ADMIN and switching a hidden screen on makes it appear for staff', async () => {
    useAuthStore.setState({ isAuthenticated: true, userRole: 'admin', userId: 'admin-1', accessToken: null });
    mockDeployment(PM_SUPERVISION_PROFILE, []);
    api.apiPut.mockResolvedValue({
      configured: true,
      active_profile: PM_SUPERVISION_PROFILE,
      enabled_extra_screens: ['costs'],
      overrides_user_profile: true,
      updated_at: '2026-12-14T10:05:00+00:00',
    });

    renderSidebar('/pm-search');

    const moreBtn = await screen.findByTestId('sidebar-more-modules');
    fireEvent.click(moreBtn);

    const toggleCosts = await screen.findByTestId('pm-toggle-screen-costs');
    fireEvent.click(toggleCosts);

    await waitFor(() =>
      expect(api.apiPut).toHaveBeenCalledWith('/v1/deployment-workspace/screens/costs', { enabled: true }),
    );

    const workspace = screen.getByTestId('sidebar-workspace');
    await waitFor(() => expect(navHrefs(workspace)).toEqual([...EXPECTED_13_ROUTES, '/costs']));

    // Now render as a staff user with the updated deployment setting: /costs appears for staff too.
    cleanup();
    useAuthStore.setState({ isAuthenticated: true, userRole: 'editor', userId: 'staff-1', accessToken: null });
    mockDeployment(PM_SUPERVISION_PROFILE, ['costs']);
    renderSidebar('/pm-search');

    const staffWorkspace = await screen.findByTestId('sidebar-workspace');
    await waitFor(() => expect(navHrefs(staffWorkspace)).toEqual([...EXPECTED_13_ROUTES, '/costs']));
    expect(screen.queryByTestId('sidebar-more-modules')).toBeNull();
  });

  it('restores the old navigation when deployment switches away from pm_supervision', async () => {
    mockDeployment(null, [], 'general_contractor');
    renderSidebar('/');

    const workspace = await screen.findByTestId('sidebar-workspace');
    await waitFor(() => expect(navHrefs(workspace)).toContain('/finance?tab=budgets'));
    expect(navHrefs(workspace)).not.toContain('/pm-search');
    // Under general_contractor, More modules is back for non-admin users too.
    expect(screen.getByTestId('sidebar-more-modules')).toBeTruthy();
  });
});
