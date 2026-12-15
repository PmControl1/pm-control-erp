// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Unit and component tests for PM Control Nomenclatures (T04b).
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api');
  return {
    ...actual,
    listActivities: vi.fn(),
    createActivity: vi.fn(),
    updateActivity: vi.fn(),
    splitActivity: vi.fn(),
    reorderActivities: vi.fn(),
    previewActivityPaste: vi.fn(),
    commitActivityPaste: vi.fn(),
    listAreaKinds: vi.fn(),
    createAreaKind: vi.fn(),
    updateAreaKind: vi.fn(),
    reorderAreaKinds: vi.fn(),
  };
});

import * as api from './api';
import { PMNomenclaturesPage } from './PMNomenclaturesPage';
import {
  buildActivityTree,
  collectDescendantIds,
  flattenActivityTree,
  formatReplacedBy,
  swapAdjacentIds,
} from './tree';
import { useAuthStore } from '@/stores/useAuthStore';
import { useToastStore } from '@/stores/useToastStore';

const listActivitiesMock = vi.mocked(api.listActivities);
const createActivityMock = vi.mocked(api.createActivity);
const updateActivityMock = vi.mocked(api.updateActivity);
const splitActivityMock = vi.mocked(api.splitActivity);
const reorderActivitiesMock = vi.mocked(api.reorderActivities);
const previewPasteMock = vi.mocked(api.previewActivityPaste);
const commitPasteMock = vi.mocked(api.commitActivityPaste);
const listAreaKindsMock = vi.mocked(api.listAreaKinds);
const createAreaKindMock = vi.mocked(api.createAreaKind);
const updateAreaKindMock = vi.mocked(api.updateAreaKind);
const reorderAreaKindsMock = vi.mocked(api.reorderAreaKinds);

const NOW = '2026-12-15T10:00:00Z';

const SAMPLE_ACTIVITIES: api.PMActivity[] = [
  {
    id: 'act-root-1',
    code: 'S01',
    name: 'Synthetic Group One',
    parent_id: null,
    sort_order: 0,
    is_active: true,
    replaced_by: null,
    created_at: NOW,
    updated_at: NOW,
  },
  {
    id: 'act-child-1',
    code: 'S01.01',
    name: 'Synthetic Subactivity',
    parent_id: 'act-root-1',
    sort_order: 0,
    is_active: true,
    replaced_by: null,
    created_at: NOW,
    updated_at: NOW,
  },
  {
    id: 'act-leaf-1',
    code: 'S01.01.01',
    name: 'Synthetic Leaf',
    parent_id: 'act-child-1',
    sort_order: 0,
    is_active: true,
    replaced_by: null,
    created_at: NOW,
    updated_at: NOW,
  },
  {
    id: 'act-root-2',
    code: 'S02',
    name: 'Synthetic Group Two',
    parent_id: null,
    sort_order: 1,
    is_active: true,
    replaced_by: null,
    created_at: NOW,
    updated_at: NOW,
  },
];

const SAMPLE_INACTIVE_SPLIT: api.PMActivity = {
  id: 'act-old',
  code: 'S99',
  name: 'Legacy Combined Code',
  parent_id: null,
  sort_order: 2,
  is_active: false,
  replaced_by: ['act-root-1', 'act-root-2'],
  created_at: NOW,
  updated_at: NOW,
};

const SAMPLE_AREA_KINDS: api.PMAreaKind[] = [
  {
    id: 'ak-1',
    code: 'rzp_nadzemno',
    name: 'РЗП надземно',
    name_en: 'Above-ground GFA',
    sort_order: 1,
    is_active: true,
    is_default_rzp: true,
    created_at: NOW,
    updated_at: NOW,
  },
  {
    id: 'ak-2',
    code: 'rzp_podzemno',
    name: 'РЗП подземно',
    name_en: 'Underground GFA',
    sort_order: 2,
    is_active: true,
    is_default_rzp: true,
    created_at: NOW,
    updated_at: NOW,
  },
];

function renderPage(props: { embedded?: boolean; initialSection?: 'activities' | 'area-kinds' } = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <PMNomenclaturesPage {...props} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('activity tree helpers', () => {
  it('builds a 3-level tree, collects descendants, swaps siblings, and formats replaced_by', () => {
    const roots = buildActivityTree(SAMPLE_ACTIVITIES);
    expect(roots).toHaveLength(2);
    expect(roots[0]!.activity.code).toBe('S01');
    expect(roots[0]!.children[0]!.activity.code).toBe('S01.01');
    expect(roots[0]!.children[0]!.children[0]!.depth).toBe(2);

    const flat = flattenActivityTree(roots, new Set(['act-child-1']), '');
    expect(flat.map((r) => r.node.activity.code)).toEqual(['S01', 'S01.01', 'S02']);

    const filtered = flattenActivityTree(roots, new Set(['act-child-1']), 'Leaf');
    expect(filtered.map((r) => r.node.activity.code)).toEqual(['S01', 'S01.01', 'S01.01.01']);

    const blocked = collectDescendantIds(SAMPLE_ACTIVITIES, 'act-root-1');
    expect(blocked).toEqual(new Set(['act-root-1', 'act-child-1', 'act-leaf-1']));

    expect(swapAdjacentIds(['a', 'b', 'c'], 0, 'down')).toEqual(['b', 'a', 'c']);
    expect(swapAdjacentIds(['a', 'b', 'c'], 0, 'up')).toBeNull();

    const byId = new Map(SAMPLE_ACTIVITIES.map((a) => [a.id, a]));
    expect(formatReplacedBy(['act-root-1', 'act-root-2'], byId)).toBe(
      'S01 (Synthetic Group One), S02 (Synthetic Group Two)',
    );
  });
});

describe('PMNomenclaturesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useToastStore.setState({ toasts: [], history: [] });
    useAuthStore.setState({ userRole: 'admin' });
    listActivitiesMock.mockImplementation(async (activeOnly) => ({
      items: activeOnly ? SAMPLE_ACTIVITIES : [...SAMPLE_ACTIVITIES, SAMPLE_INACTIVE_SPLIT],
      total: activeOnly ? SAMPLE_ACTIVITIES.length : SAMPLE_ACTIVITIES.length + 1,
    }));
    listAreaKindsMock.mockResolvedValue({
      items: SAMPLE_AREA_KINDS,
      total: SAMPLE_AREA_KINDS.length,
    });
  });

  it('shows read-only view with no edit controls for non-admin users', async () => {
    useAuthStore.setState({ userRole: 'viewer' });
    renderPage();

    expect(await screen.findByTestId('activity-row-S01')).toBeInTheDocument();
    expect(screen.getByTestId('pm-nomenclatures-readonly-banner')).toBeInTheDocument();
    expect(screen.queryByTestId('activity-add-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('activity-paste-open-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('activity-edit-S01')).not.toBeInTheDocument();
    expect(screen.queryByTestId('activity-split-S01')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Area kinds/i }));
    expect(await screen.findByTestId('area-kind-row-rzp_nadzemno')).toBeInTheDocument();
    expect(screen.queryByTestId('area-kind-add-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('area-kind-edit-rzp_nadzemno')).not.toBeInTheDocument();
  });

  it('holds duplicate and unknown-parent paste rows for inline correction before saving', async () => {
    previewPasteMock
      .mockResolvedValueOnce({
        rows: [
          {
            row_index: 1,
            code: 'P01',
            name: 'Root Paste',
            parent_code: null,
            depth: 0,
            valid: true,
            issues: [],
          },
          {
            row_index: 2,
            code: 'P01',
            name: 'Duplicate Code',
            parent_code: null,
            depth: 0,
            valid: false,
            issues: [
              {
                kind: 'duplicate_in_paste',
                message: 'Code appears more than once',
                related_code: 'P01',
              },
            ],
          },
          {
            row_index: 3,
            code: 'P02',
            name: 'Orphan Row',
            parent_code: 'NOPE',
            depth: 0,
            valid: false,
            issues: [
              {
                kind: 'unknown_parent',
                message: 'Parent not found',
                related_code: 'NOPE',
              },
            ],
          },
        ],
        total_rows: 3,
        valid_count: 1,
        error_count: 2,
        can_commit: false,
      })
      .mockResolvedValueOnce({
        rows: [
          {
            row_index: 1,
            code: 'P01',
            name: 'Root Paste',
            parent_code: null,
            depth: 0,
            valid: true,
            issues: [],
          },
          {
            row_index: 2,
            code: 'P01.1',
            name: 'Duplicate Code',
            parent_code: 'P01',
            depth: 1,
            valid: true,
            issues: [],
          },
          {
            row_index: 3,
            code: 'P02',
            name: 'Orphan Row',
            parent_code: 'P01',
            depth: 1,
            valid: true,
            issues: [],
          },
        ],
        total_rows: 3,
        valid_count: 3,
        error_count: 0,
        can_commit: true,
      });

    commitPasteMock.mockResolvedValueOnce({ items: [], total: 3 });

    renderPage();
    await screen.findByTestId('activity-row-S01');

    fireEvent.click(screen.getByTestId('activity-paste-open-btn'));
    const modal = screen.getByTestId('activity-paste-modal');

    fireEvent.change(within(modal).getByTestId('activity-paste-textarea'), {
      target: { value: 'P01\tRoot Paste\nP01\tDuplicate Code\nP02\tOrphan Row\tNOPE' },
    });
    fireEvent.click(within(modal).getByTestId('activity-paste-preview-btn'));

    // All 3 rows are rendered (none dropped), commit is disabled while errors remain.
    expect(await within(modal).findByTestId('paste-preview-row-1')).toBeInTheDocument();
    expect(within(modal).getByTestId('paste-preview-row-2')).toBeInTheDocument();
    expect(within(modal).getByTestId('paste-preview-row-3')).toBeInTheDocument();
    expect(within(modal).getByText(/Duplicate code in pasted rows/i)).toBeInTheDocument();
    expect(within(modal).getByText(/Unknown parent code/i)).toBeInTheDocument();
    expect(within(modal).getByTestId('activity-paste-commit-btn')).toBeDisabled();

    // Fix rows 2 and 3 inline, re-validate, then commit.
    fireEvent.change(within(modal).getByLabelText('Code for row 2'), {
      target: { value: 'P01.1' },
    });
    fireEvent.change(within(modal).getByLabelText('Parent code for row 2'), {
      target: { value: 'P01' },
    });
    fireEvent.change(within(modal).getByLabelText('Parent code for row 3'), {
      target: { value: 'P01' },
    });
    fireEvent.click(within(modal).getByTestId('activity-paste-recheck-btn'));

    await waitFor(() => {
      expect(within(modal).getByTestId('activity-paste-commit-btn')).not.toBeDisabled();
    });

    fireEvent.click(within(modal).getByTestId('activity-paste-commit-btn'));

    await waitFor(() => {
      expect(commitPasteMock).toHaveBeenCalledWith({
        rows: [
          { row_index: 1, code: 'P01', name: 'Root Paste', parent_code: null },
          { row_index: 2, code: 'P01.1', name: 'Duplicate Code', parent_code: 'P01' },
          { row_index: 3, code: 'P02', name: 'Orphan Row', parent_code: 'P01' },
        ],
      });
    });
  });

  it('supports rename, move parent, reorder, split, and displaying replaced_by on inactive rows', async () => {
    updateActivityMock.mockResolvedValue({ ...SAMPLE_ACTIVITIES[1]!, name: 'Renamed Sub' });
    reorderActivitiesMock.mockResolvedValue({ items: SAMPLE_ACTIVITIES, total: 4 });
    splitActivityMock.mockResolvedValue({
      replaced: { ...SAMPLE_ACTIVITIES[3]!, is_active: false, replaced_by: ['n1', 'n2'] },
      created: [],
    });
    createActivityMock.mockResolvedValue(SAMPLE_ACTIVITIES[0]!);

    renderPage();
    await screen.findByTestId('activity-row-S01');

    // Reorder first root down.
    fireEvent.click(screen.getByTestId('activity-down-S01'));
    await waitFor(() => {
      expect(reorderActivitiesMock).toHaveBeenCalledWith(['act-root-2', 'act-root-1']);
    });

    // Edit S01.01: rename and move under S02; S01.01 and its child S01.01.01 must be excluded from parent choices.
    fireEvent.click(screen.getByTestId('activity-edit-S01.01'));
    const editModal = screen.getByTestId('activity-edit-modal');
    const parentSelect = within(editModal).getByLabelText('Parent activity') as HTMLSelectElement;
    const optionValues = Array.from(parentSelect.options).map((o) => o.value);
    expect(optionValues).not.toContain('act-child-1');
    expect(optionValues).not.toContain('act-leaf-1');
    expect(optionValues).toContain('act-root-2');

    fireEvent.change(within(editModal).getByLabelText('Name'), {
      target: { value: 'Renamed Sub' },
    });
    fireEvent.change(parentSelect, { target: { value: 'act-root-2' } });
    fireEvent.click(within(editModal).getByTestId('activity-save-btn'));

    await waitFor(() => {
      expect(updateActivityMock).toHaveBeenCalledWith('act-child-1', {
        code: 'S01.01',
        name: 'Renamed Sub',
        parent_id: 'act-root-2',
        update_parent: true,
      });
    });

    // Split S02 into two targets.
    fireEvent.click(screen.getByTestId('activity-split-S02'));
    const splitModal = screen.getByTestId('activity-split-modal');
    fireEvent.change(within(splitModal).getByLabelText('Name for row 1'), {
      target: { value: 'Part One' },
    });
    fireEvent.change(within(splitModal).getByLabelText('Name for row 2'), {
      target: { value: 'Part Two' },
    });
    fireEvent.click(within(splitModal).getByTestId('activity-split-confirm-btn'));

    await waitFor(() => {
      expect(splitActivityMock).toHaveBeenCalledWith('act-root-2', [
        { code: 'S02.1', name: 'Part One', parent_id: null, sort_order: 1 },
        { code: 'S02.2', name: 'Part Two', parent_id: null, sort_order: 2 },
      ]);
    });

    // Toggle Show inactive -> displays replaced_by trail on legacy split activity.
    fireEvent.click(screen.getByTestId('activities-show-inactive'));
    expect(await screen.findByTestId('activity-replaced-by-S99')).toHaveTextContent(
      'S01 (Synthetic Group One), S02 (Synthetic Group Two)',
    );
  });

  it('supports creating, editing, reordering, and deactivating area kinds', async () => {
    createAreaKindMock.mockResolvedValue({
      id: 'ak-3',
      code: 'terasa',
      name: 'Тераса',
      name_en: 'Terrace',
      sort_order: 2,
      is_active: true,
      is_default_rzp: false,
      created_at: NOW,
      updated_at: NOW,
    });
    updateAreaKindMock.mockResolvedValue({ ...SAMPLE_AREA_KINDS[0]!, is_active: false });
    reorderAreaKindsMock.mockResolvedValue({ items: SAMPLE_AREA_KINDS, total: 2 });

    renderPage({ initialSection: 'area-kinds' });
    expect(await screen.findByTestId('area-kind-row-rzp_nadzemno')).toBeInTheDocument();

    // Reorder first area kind down.
    fireEvent.click(screen.getByTestId('area-kind-down-rzp_nadzemno'));
    await waitFor(() => {
      expect(reorderAreaKindsMock).toHaveBeenCalledWith(['ak-2', 'ak-1']);
    });

    // Deactivate first area kind.
    fireEvent.click(screen.getByTestId('area-kind-toggle-rzp_nadzemno'));
    await waitFor(() => {
      expect(updateAreaKindMock).toHaveBeenCalledWith('ak-1', { is_active: false });
    });

    // Create new area kind.
    fireEvent.click(screen.getByTestId('area-kind-add-btn'));
    const modal = screen.getByTestId('area-kind-modal');
    fireEvent.change(within(modal).getByLabelText('Code'), { target: { value: 'terasa' } });
    fireEvent.change(within(modal).getByLabelText('Name (Bulgarian)'), {
      target: { value: 'Тераса' },
    });
    fireEvent.change(within(modal).getByLabelText('Name (English, optional)'), {
      target: { value: 'Terrace' },
    });
    fireEvent.click(within(modal).getByTestId('area-kind-save-btn'));

    await waitFor(() => {
      expect(createAreaKindMock).toHaveBeenCalledWith({
        code: 'terasa',
        name: 'Тераса',
        name_en: 'Terrace',
        is_default_rzp: false,
        sort_order: 2,
      });
    });
  });
});
