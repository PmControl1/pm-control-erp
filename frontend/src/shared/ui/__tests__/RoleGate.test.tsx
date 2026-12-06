// @vitest-environment jsdom
/** AUD-022: admin pages opened for any member behind an auth-only wrapper. */
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { useAuthStore } from '@/stores/useAuthStore';
import { RoleGate, roleAtLeast } from '../RoleGate';

describe('RoleGate', () => {
  beforeEach(() => useAuthStore.setState({ userRole: null }));

  it('orders the roles', () => {
    expect(roleAtLeast('admin', 'admin')).toBe(true);
    expect(roleAtLeast('manager', 'manager')).toBe(true);
    expect(roleAtLeast('manager', 'admin')).toBe(false);
    expect(roleAtLeast('editor', 'manager')).toBe(false);
    expect(roleAtLeast(null, 'manager')).toBe(false);
    expect(roleAtLeast('someone-made-this-up', 'manager')).toBe(false);
  });

  it.each([
    ['editor', 'admin', false],
    ['manager', 'admin', false],
    ['admin', 'admin', true],
    ['manager', 'manager', true],
    ['editor', 'manager', false],
  ] as const)('%s on a %s page sees it: %s', (role, minRole, shown) => {
    useAuthStore.setState({ userRole: role });
    render(
      <RoleGate minRole={minRole}>
        <p>legal entities</p>
      </RoleGate>,
    );
    expect(screen.queryByText('legal entities') !== null).toBe(shown);
  });
});
