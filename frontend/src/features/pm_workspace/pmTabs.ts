// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Tab id constants for the four consolidated PM Control tabbed pages.
 * Kept free of React / page imports so `workspaces.ts` and unit tests can
 * import them without pulling heavy page bundles.
 */

export const DRAWINGS_TABS = ['bim', 'dwg', 'pdf', 'sheets'] as const;
export const DEFAULT_DRAWINGS_TAB = 'bim';

export const SUPERVISION_TABS = ['all', 'inspections', 'punchlist', 'ncr', 'visits'] as const;
export const DEFAULT_SUPERVISION_TAB = 'all';

export const PLANNING_TABS = ['schedule', 'tasks', 'deadlines'] as const;
export const DEFAULT_PLANNING_TAB = 'schedule';

export const SITE_DIARY_TABS = ['photos', 'diary'] as const;
export const DEFAULT_SITE_DIARY_TAB = 'photos';
