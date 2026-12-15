// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// Deployment-wide workspace profile hook and override precedence (T03a).

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const api = vi.hoisted(() => ({
  apiGet: vi.fn(),
}));

vi.mock('@/shared/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/shared/lib/api')>('@/shared/lib/api');
  return { ...actual, ...api };
});

import { PM_SUPERVISION_PROFILE, effectiveCompanyPresetKey } from './workspaces';
import { useCompanyPresetKey, useDeploymentWorkspace } from './useCompanyWorkspace';
import { useAuthStore } from '@/stores/useAuthStore';

function Probe() {
  const presetKey = useCompanyPresetKey();
  const { data: deployment } = useDeploymentWorkspace();
  return (
    <div>
      <span data-testid="preset-key">{presetKey ?? 'none'}</span>
      <span data-testid="deployment-configured">{String(Boolean(deployment?.configured))}</span>
      <span data-testid="extra-screens">{(deployment?.enabled_extra_screens ?? []).join(',')}</span>
    </div>
  );
}

function renderProbe() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Probe />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  api.apiGet.mockReset();
  useAuthStore.setState({ isAuthenticated: true, userRole: 'editor', userId: 'user-a', accessToken: null });
});

afterEach(() => cleanup());

describe('effectiveCompanyPresetKey deployment override', () => {
  it('overrides the user profile and partner pack default when deployment is on pm_supervision', () => {
    expect(effectiveCompanyPresetKey('general_contractor', 'mep_contractor', PM_SUPERVISION_PROFILE)).toBe(
      PM_SUPERVISION_PROFILE,
    );
    expect(effectiveCompanyPresetKey(null, 'site_records', PM_SUPERVISION_PROFILE)).toBe(PM_SUPERVISION_PROFILE);
  });

  it('preserves existing precedence when no deployment workspace setting is stored', () => {
    expect(effectiveCompanyPresetKey('general_contractor', 'mep_contractor', null)).toBe('general_contractor');
    expect(effectiveCompanyPresetKey(null, 'mep_contractor', null)).toBe('mep_contractor');
    expect(effectiveCompanyPresetKey(null, null, undefined)).toBeNull();
  });
});

describe('useCompanyPresetKey with deployment workspace setting', () => {
  it('returns pm_supervision even when the user chose general_contractor', async () => {
    api.apiGet.mockImplementation((path: string) => {
      if (path === '/v1/deployment-workspace/') {
        return Promise.resolve({
          configured: true,
          active_profile: PM_SUPERVISION_PROFILE,
          enabled_extra_screens: ['costs'],
          overrides_user_profile: true,
          updated_at: '2026-01-01T00:00:00+00:00',
        });
      }
      if (path === '/v1/users/me/onboarding/') {
        return Promise.resolve({ completed: true, company_type: 'general_contractor' });
      }
      return Promise.resolve(null);
    });

    renderProbe();

    await waitFor(() => {
      expect(screen.getByTestId('preset-key').textContent).toBe(PM_SUPERVISION_PROFILE);
      expect(screen.getByTestId('deployment-configured').textContent).toBe('true');
      expect(screen.getByTestId('extra-screens').textContent).toBe('costs');
    });
  });

  it('falls back to the user profile when no deployment workspace setting is configured', async () => {
    api.apiGet.mockImplementation((path: string) => {
      if (path === '/v1/deployment-workspace/') {
        return Promise.resolve({
          configured: false,
          active_profile: null,
          enabled_extra_screens: [],
          overrides_user_profile: false,
          updated_at: null,
        });
      }
      if (path === '/v1/users/me/onboarding/') {
        return Promise.resolve({ completed: true, company_type: 'general_contractor' });
      }
      return Promise.resolve(null);
    });

    renderProbe();

    await waitFor(() => {
      expect(screen.getByTestId('preset-key').textContent).toBe('general_contractor');
      expect(screen.getByTestId('deployment-configured').textContent).toBe('false');
    });
  });

  it('treats legacy array responses or network errors as unset without breaking user profiles', async () => {
    api.apiGet.mockImplementation((path: string) => {
      if (path === '/v1/deployment-workspace/') {
        return Promise.resolve([]);
      }
      if (path === '/v1/users/me/onboarding/') {
        return Promise.resolve({ completed: true, company_type: 'mep_contractor' });
      }
      return Promise.resolve(null);
    });

    renderProbe();

    await waitFor(() => {
      expect(screen.getByTestId('preset-key').textContent).toBe('mep_contractor');
      expect(screen.getByTestId('deployment-configured').textContent).toBe('false');
    });
  });
});
