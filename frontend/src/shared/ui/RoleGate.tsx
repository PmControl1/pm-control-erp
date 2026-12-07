// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
import type { ReactNode } from 'react';
import { useAuthStore } from '@/stores/useAuthStore';
import { NoAccessState } from './NoAccessState';

const ROLE_RANK = { viewer: 0, editor: 1, manager: 2, admin: 3 } as const;

export type GatedRole = 'manager' | 'admin';

/** Whether `role` is at least `minRole` in the viewer < editor < manager < admin order. */
export function roleAtLeast(role: string | null | undefined, minRole: GatedRole): boolean {
  const rank = (ROLE_RANK as Record<string, number | undefined>)[role ?? ''] ?? -1;
  return rank >= ROLE_RANK[minRole];
}

/**
 * Show `children` to `minRole` and up, a plain "no access" page to everyone
 * else. For whole admin pages whose API refuses lower roles anyway: opening
 * one used to render the page and fire a burst of 403s (AUD-022). The server
 * still guards every call; this is only what the page shows.
 */
export function RoleGate({ minRole, children }: { minRole: GatedRole; children: ReactNode }) {
  const userRole = useAuthStore((s) => s.userRole);
  return roleAtLeast(userRole, minRole) ? <>{children}</> : <NoAccessState />;
}
