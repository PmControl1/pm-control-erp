// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// Acceptance tests for the four tabbed PM Control pages, four placeholder pages,
// and the project-scoped tabbed view (T03b).

import type { ReactNode } from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: { defaultValue?: unknown }) =>
      typeof opts?.defaultValue === 'string' ? opts.defaultValue : key,
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
  Trans: ({ children }: { children: ReactNode }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

// Lightweight stubs proving each tab renders the real existing page module without copying it.
vi.mock('@/features/bim/BIMPage', () => ({ BIMPage: () => <div data-testid="existing-bim-page" /> }));
vi.mock('@/features/dwg-takeoff/DwgTakeoffPage', () => ({
  DwgTakeoffPage: () => <div data-testid="existing-dwg-page" />,
}));
vi.mock('@/features/takeoff/TakeoffPage', () => ({
  TakeoffPage: () => <div data-testid="existing-takeoff-page" />,
}));
vi.mock('@/features/file-manager/SheetsIndexPage', () => ({
  SheetsIndexPage: () => <div data-testid="existing-sheets-page" />,
}));
vi.mock('@/features/issues/IssuesHubPage', () => ({
  IssuesHubPage: () => <div data-testid="existing-issues-hub-page" />,
}));
vi.mock('@/features/inspections/InspectionsPage', () => ({
  InspectionsPage: () => <div data-testid="existing-inspections-page" />,
}));
vi.mock('@/features/punchlist/PunchListPage', () => ({
  PunchListPage: () => <div data-testid="existing-punchlist-page" />,
}));
vi.mock('@/features/ncr/NCRPage', () => ({ NCRPage: () => <div data-testid="existing-ncr-page" /> }));
vi.mock('@/features/site-supervision/SiteSupervisionPage', () => ({
  SiteSupervisionPage: () => <div data-testid="existing-site-supervision-page" />,
}));
vi.mock('@/features/schedule/SchedulePage', () => ({
  SchedulePage: () => <div data-testid="existing-schedule-page" />,
}));
vi.mock('@/features/tasks/TasksPage', () => ({
  TasksPage: () => <div data-testid="existing-tasks-page" />,
}));
vi.mock('@/features/deadlines/DeadlinesPage', () => ({
  DeadlinesPage: () => <div data-testid="existing-deadlines-page" />,
}));
vi.mock('@/features/documents/PhotoGalleryPage', () => ({
  PhotoGalleryPage: () => <div data-testid="existing-photos-page" />,
}));
vi.mock('@/features/daily-diary', () => ({
  DailyDiaryPage: () => <div data-testid="existing-diary-page" />,
}));
vi.mock('@/features/file-manager/FileManagerPage', () => ({
  FileManagerPage: () => <div data-testid="existing-files-page" />,
}));
vi.mock('@/features/contacts/ContactsPage', () => ({
  ContactsPage: () => <div data-testid="existing-contacts-page" />,
}));
vi.mock('@/features/meetings/MeetingsPage', () => ({
  MeetingsPage: () => <div data-testid="existing-meetings-page" />,
}));
vi.mock('@/features/boq/BOQListPage', () => ({
  BOQListPage: () => <div data-testid="existing-boq-page" />,
}));

import { PMDrawingsPage } from './PMDrawingsPage';
import { PMSupervisionPage } from './PMSupervisionPage';
import { PMPlanningPage } from './PMPlanningPage';
import { PMSiteDiaryPage } from './PMSiteDiaryPage';
import { PMProjectView } from './PMProjectView';
import { PMSearchPage } from '@/features/pm_search/PMSearchPage';
import { PMBudgetPage } from '@/features/pm_budget/PMBudgetPage';
import { PMContractsPage } from '@/features/pm_contracts/PMContractsPage';
import { PMReviewPage } from '@/features/pm_review/PMReviewPage';

function LocationProbe() {
  const loc = useLocation();
  return <span data-testid="location-search">{loc.pathname + loc.search}</span>;
}

function renderInRouter(element: ReactNode, initialEntry: string) {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <LocationProbe />
      {element}
    </MemoryRouter>,
  );
}

afterEach(() => cleanup());

describe('Consolidated tabbed PM Control pages', () => {
  it('PMDrawingsPage renders BIM, DWG, PDF measurements and drawing sheets tabs and keeps ?tab= in URL', async () => {
    renderInRouter(<PMDrawingsPage />, '/drawings');
    expect(await screen.findByTestId('existing-bim-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-dwg'));
    expect(await screen.findByTestId('existing-dwg-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/drawings?tab=dwg');

    fireEvent.click(screen.getByTestId('pm-tab-pdf'));
    expect(await screen.findByTestId('existing-takeoff-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/drawings?tab=pdf');

    fireEvent.click(screen.getByTestId('pm-tab-sheets'));
    expect(await screen.findByTestId('existing-sheets-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/drawings?tab=sheets');
  });

  it('PMSupervisionPage opens directly on ?tab=ncr and switches across all 5 supervision tabs', async () => {
    renderInRouter(<PMSupervisionPage />, '/supervision?tab=ncr');
    expect(await screen.findByTestId('existing-ncr-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-all'));
    expect(await screen.findByTestId('existing-issues-hub-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/supervision?tab=all');

    fireEvent.click(screen.getByTestId('pm-tab-inspections'));
    expect(await screen.findByTestId('existing-inspections-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-punchlist'));
    expect(await screen.findByTestId('existing-punchlist-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-visits'));
    expect(await screen.findByTestId('existing-site-supervision-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/supervision?tab=visits');
  });

  it('PMPlanningPage renders schedule, tasks and deadlines tabs', async () => {
    renderInRouter(<PMPlanningPage />, '/planning');
    expect(await screen.findByTestId('existing-schedule-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-tasks'));
    expect(await screen.findByTestId('existing-tasks-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-deadlines'));
    expect(await screen.findByTestId('existing-deadlines-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/planning?tab=deadlines');
  });

  it('PMSiteDiaryPage renders photos and site diary tabs', async () => {
    renderInRouter(<PMSiteDiaryPage />, '/site-diary');
    expect(await screen.findByTestId('existing-photos-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-diary'));
    expect(await screen.findByTestId('existing-diary-page')).toBeTruthy();
    expect(screen.getByTestId('location-search').textContent).toBe('/site-diary?tab=diary');
  });
});

describe('Placeholder pages and PMProjectView', () => {
  it('renders all four placeholder pages cleanly', () => {
    renderInRouter(
      <>
        <PMSearchPage />
        <PMBudgetPage />
        <PMContractsPage />
        <PMReviewPage />
      </>,
      '/pm-search',
    );
    expect(screen.getByTestId('pm-search-page')).toBeTruthy();
    expect(screen.getByTestId('pm-budget-page')).toBeTruthy();
    expect(screen.getByTestId('pm-contracts-page')).toBeTruthy();
    expect(screen.getByTestId('pm-review-page')).toBeTruthy();
  });

  it('PMProjectView renders project-scoped tabs for the PM Control items', async () => {
    const project = {
      id: 'proj-1',
      name: 'Synthetic Supervision Tower',
      description: 'Test project',
      status: 'active',
      region: 'BG',
      currency: 'EUR',
      classification_standard: 'bg',
      locale: 'bg-BG',
      validation_rule_sets: [],
      metadata: {},
      owner_id: 'owner-1',
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    };

    renderInRouter(<PMProjectView project={project} />, '/projects/proj-1');
    expect(await screen.findByTestId('existing-files-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-boq'));
    expect(await screen.findByTestId('existing-boq-page')).toBeTruthy();

    fireEvent.click(screen.getByTestId('pm-tab-supervision'));
    await waitFor(() => expect(screen.getByTestId('existing-issues-hub-page')).toBeTruthy());
  });
});
