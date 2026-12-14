// DDC-CWICR-OE: DataDrivenConstruction - OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// Unified Issue Hub - aggregation hook.
//
// Fetches every available issue source for a project in parallel, normalizes
// and merges them, and returns the sorted list plus per-source counts and
// per-source warnings. One source failing never blanks the page: its slot
// becomes a small warning and the other sources still render.
//
// Only sources whose backing module is enabled are queried: under the
// `pm_supervision` deployment profile, hidden modules (markups, clash, BCF,
// site_logistics) are not queried so they raise no 403 banners and never
// produce deep links to hidden screens, while inspections and site-supervision
// visits (which expose open/closed statuses) join punch list and NCR.

import { useMemo } from 'react';
import { useQueries } from '@tanstack/react-query';

import { useDeploymentWorkspace } from '@/app/layout/useCompanyWorkspace';
import { PM_SUPERVISION_PROFILE } from '@/app/layout/workspaces';
import { useModuleStore } from '@/stores/useModuleStore';

import { fetchMarkups } from '../markups/api';
import { fetchPunchItems } from '../punchlist/api';
import { fetchNCRs } from '../ncr/api';
import { clashApi } from '../clash/api';
import { fetchNeighbourIssues } from '../site-logistics/api';
import { fetchInspections } from '../inspections/api';
import { fetchVisits } from '../site-supervision/api';

import { bcfSourceAvailable, fetchBcfTopicsSafe } from './bcfSource';
import {
  mapMarkup,
  mapPunch,
  mapNcr,
  mapClashIssue,
  mapBcfTopic,
  mapNeighbourIssue,
  mapInspection,
  mapSupervisionVisit,
  supervisionDeepLink,
  mapEach,
  sortIssues,
  type AllIssueSource,
  type IssueSortKey,
  type UnifiedIssue,
} from './issueSources';

/* --- Return shape --------------------------------------------------------- */

export type SourceStatus = 'ok' | 'error' | 'disabled';

export interface SourceState {
  source: AllIssueSource;
  /** Count of open issues this source contributed. */
  count: number;
  status: SourceStatus;
  /** Error message when `status === 'error'`. */
  error?: string;
}

export interface SourceWarning {
  source: AllIssueSource;
  message: string;
}

export interface UseAllIssuesResult {
  /** Normalized, merged, sorted list of open issues. */
  issues: UnifiedIssue[];
  /** Open-issue count per source (0 for a failed or disabled source). */
  bySource: Record<AllIssueSource, number>;
  /** Per-source status. */
  sources: SourceState[];
  /** Non-fatal per-source failures (the page still renders the rest). */
  warnings: SourceWarning[];
  /** True while any enabled source is doing its first load. */
  isLoading: boolean;
  /** True only when every enabled source failed (nothing to show). */
  isError: boolean;
  /** Refetch every enabled source. */
  refetch: () => void;
}

/** Display order for the per-source chips + state list. */
export const SOURCE_ORDER: AllIssueSource[] = [
  'punch',
  'ncr',
  'inspection',
  'supervision',
  'clash',
  'neighbour',
  'markup',
  'bcf',
];

/* --- Constants ------------------------------------------------------------ */

// Generous page sizes so the hub shows the real backlog, not the first screen.
const MARKUP_LIMIT = 200;
const CLASH_LIMIT = 200;
// The punch list route caps `limit` at 100 and rejects anything above it, so
// this one cannot match its siblings. It used to send no limit at all and
// silently took the server default of 50.
const PUNCH_LIMIT = 100;
// The NCR route has the same 100 ceiling, and this slot was the one still
// sending no limit at all: the hub's "ncr" chip counted the server default
// of 50 and called it the backlog.
const NCR_LIMIT = 100;

/** Minimal read view of a react-query result, enough to build source state. */
interface ResultLike {
  isError?: boolean;
  error?: unknown;
}

function errMessage(e: unknown): string {
  if (e instanceof Error && e.message) return e.message;
  return 'Could not load this source';
}

function buildSourceState(
  source: AllIssueSource,
  count: number,
  res: ResultLike | undefined,
  disabled = false,
): SourceState {
  if (disabled) return { source, count: 0, status: 'disabled' };
  if (res?.isError) return { source, count, status: 'error', error: errMessage(res.error) };
  return { source, count, status: 'ok' };
}

/* --- Hook ----------------------------------------------------------------- */

/**
 * Aggregate all enabled issue sources for a project.
 *
 * @param projectId Active project id (empty string disables all queries).
 * @param sortKey   How to order the merged list. Defaults to `priority`.
 */
export function useAllIssues(
  projectId: string,
  sortKey: IssueSortKey = 'priority',
): UseAllIssuesResult {
  const { data: deployment, isLoading: deploymentLoading } = useDeploymentWorkspace();
  const isModuleEnabled = useModuleStore((s) => s.isModuleEnabled);

  const isPmSupervision = deployment?.active_profile === PM_SUPERVISION_PROFILE;
  const extraScreens = useMemo(
    () => new Set(deployment?.enabled_extra_screens ?? []),
    [deployment?.enabled_extra_screens],
  );

  // Under pm_supervision only modules in the preset (or switched on by an
  // admin via enabled_extra_screens) may be queried; hidden ones stay off so
  // they raise no 403 banners and never produce deep links to hidden screens.
  const canQueryModule = (moduleKey: string, inPmSupervisionPreset: boolean): boolean => {
    if (!isModuleEnabled(moduleKey)) return false;
    if (!isPmSupervision) return true;
    return inPmSupervisionPreset || extraScreens.has(moduleKey);
  };

  const baseEnabled = !!projectId && !deploymentLoading;

  const markupAllowed = canQueryModule('markups', false);
  const punchAllowed = canQueryModule('punchlist', true);
  const ncrAllowed = canQueryModule('ncr', true);
  const clashAllowed = canQueryModule('clash', false);
  const neighbourAllowed = canQueryModule('site_logistics', false);
  const bcfAllowed = bcfSourceAvailable && canQueryModule('bcf', false);
  const inspectionAllowed = isPmSupervision && canQueryModule('inspections', true);
  const supervisionAllowed = isPmSupervision && canQueryModule('site_supervision', true);

  const results = useQueries({
    queries: [
      {
        queryKey: ['issues-hub', 'markups', projectId],
        queryFn: () => fetchMarkups(projectId, { status: 'active', limit: MARKUP_LIMIT }),
        enabled: baseEnabled && markupAllowed,
        staleTime: 30_000,
      },
      {
        queryKey: ['issues-hub', 'punch', projectId],
        queryFn: () => fetchPunchItems(projectId, { limit: PUNCH_LIMIT }),
        enabled: baseEnabled && punchAllowed,
        staleTime: 30_000,
      },
      {
        queryKey: ['issues-hub', 'ncr', projectId],
        queryFn: () => fetchNCRs({ project_id: projectId, limit: NCR_LIMIT }),
        enabled: baseEnabled && ncrAllowed,
        staleTime: 30_000,
      },
      {
        queryKey: ['issues-hub', 'clash', projectId],
        queryFn: () => clashApi.issues(projectId, { limit: CLASH_LIMIT }),
        enabled: baseEnabled && clashAllowed,
        staleTime: 30_000,
      },
      {
        // The neighbour-issues route returns the whole register (no paging), so
        // the hub sees every open complaint, not a first page.
        queryKey: ['issues-hub', 'neighbour', projectId],
        queryFn: () => fetchNeighbourIssues(projectId),
        enabled: baseEnabled && neighbourAllowed,
        staleTime: 30_000,
      },
      {
        queryKey: ['issues-hub', 'bcf', projectId],
        queryFn: () => fetchBcfTopicsSafe(projectId),
        enabled: baseEnabled && bcfAllowed,
        staleTime: 30_000,
      },
      {
        queryKey: ['issues-hub', 'inspections', projectId],
        queryFn: () => fetchInspections({ project_id: projectId }),
        enabled: baseEnabled && inspectionAllowed,
        staleTime: 30_000,
      },
      {
        queryKey: ['issues-hub', 'supervision', projectId],
        queryFn: () => fetchVisits({ project_id: projectId }),
        enabled: baseEnabled && supervisionAllowed,
        staleTime: 30_000,
      },
    ],
  });

  const markupRes = results[0];
  const punchRes = results[1];
  const ncrRes = results[2];
  const clashRes = results[3];
  const neighbourRes = results[4];
  const bcfRes = results[5];
  const inspectionRes = results[6];
  const supervisionRes = results[7];

  const derived = useMemo(() => {
    const rewrite = (list: UnifiedIssue[]): UnifiedIssue[] =>
      isPmSupervision ? list.map((item) => ({ ...item, deepLink: supervisionDeepLink(item) })) : list;

    // Each mapEach isolates per-item failures; a bad row is dropped alone.
    // Disabled sources always yield [] even if an older cache entry exists.
    const markups = markupAllowed ? rewrite(mapEach(markupRes?.data, mapMarkup)) : [];
    const punch = punchAllowed ? rewrite(mapEach(punchRes?.data?.items, mapPunch)) : [];
    const ncr = ncrAllowed ? rewrite(mapEach(ncrRes?.data?.items, mapNcr)) : [];
    const clash = clashAllowed ? rewrite(mapEach(clashRes?.data?.items, mapClashIssue)) : [];
    const neighbour = neighbourAllowed
      ? rewrite(mapEach(neighbourRes?.data?.items, mapNeighbourIssue))
      : [];
    const bcf = bcfAllowed ? rewrite(mapEach(bcfRes?.data, mapBcfTopic)) : [];
    const inspection = inspectionAllowed
      ? rewrite(mapEach(inspectionRes?.data?.items, mapInspection))
      : [];
    const supervision = supervisionAllowed
      ? rewrite(mapEach(supervisionRes?.data, mapSupervisionVisit))
      : [];

    const bySource: Record<AllIssueSource, number> = {
      markup: markups.length,
      punch: punch.length,
      ncr: ncr.length,
      clash: clash.length,
      neighbour: neighbour.length,
      bcf: bcf.length,
      inspection: inspection.length,
      supervision: supervision.length,
    };

    const merged = sortIssues(
      [...punch, ...ncr, ...inspection, ...supervision, ...clash, ...neighbour, ...markups, ...bcf],
      sortKey,
    );

    const sources: SourceState[] = [
      buildSourceState('punch', bySource.punch, punchRes, !punchAllowed),
      buildSourceState('ncr', bySource.ncr, ncrRes, !ncrAllowed),
      buildSourceState('inspection', bySource.inspection, inspectionRes, !inspectionAllowed),
      buildSourceState('supervision', bySource.supervision, supervisionRes, !supervisionAllowed),
      buildSourceState('clash', bySource.clash, clashRes, !clashAllowed),
      buildSourceState('neighbour', bySource.neighbour, neighbourRes, !neighbourAllowed),
      buildSourceState('markup', bySource.markup, markupRes, !markupAllowed),
      buildSourceState('bcf', bySource.bcf, bcfRes, !bcfAllowed),
    ];

    const warnings: SourceWarning[] = sources
      .filter((s) => s.status === 'error')
      .map((s) => ({ source: s.source, message: s.error ?? 'Could not load this source' }));

    return { issues: merged, bySource, sources, warnings };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    isPmSupervision,
    markupAllowed,
    punchAllowed,
    ncrAllowed,
    clashAllowed,
    neighbourAllowed,
    bcfAllowed,
    inspectionAllowed,
    supervisionAllowed,
    markupRes?.data,
    punchRes?.data,
    ncrRes?.data,
    clashRes?.data,
    neighbourRes?.data,
    bcfRes?.data,
    inspectionRes?.data,
    supervisionRes?.data,
    markupRes?.isError,
    punchRes?.isError,
    ncrRes?.isError,
    clashRes?.isError,
    neighbourRes?.isError,
    bcfRes?.isError,
    inspectionRes?.isError,
    supervisionRes?.isError,
    sortKey,
  ]);

  const allowedFlags = [
    markupAllowed,
    punchAllowed,
    ncrAllowed,
    clashAllowed,
    neighbourAllowed,
    bcfAllowed,
    inspectionAllowed,
    supervisionAllowed,
  ];
  const enabledResults = results.filter((_, idx) => allowedFlags[idx]);

  const isLoading = deploymentLoading || enabledResults.some((r) => r?.isLoading === true);
  // Page-level error only when every enabled source failed: there is genuinely
  // nothing to show. A partial failure stays a per-source warning.
  const isError =
    enabledResults.length > 0 && enabledResults.every((r) => r?.isError === true);

  const refetch = () => {
    for (const r of enabledResults) r?.refetch?.();
  };

  return {
    issues: derived.issues,
    bySource: derived.bySource,
    sources: derived.sources,
    warnings: derived.warnings,
    isLoading,
    isError,
    refetch,
  };
}
