// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Typed API client for the PM Control firm-wide catalogues (T04b):
 * - Activity catalogue (`/api/v1/pm-cost/activities/*`)
 * - Area kinds (`/api/v1/pm-cost/area-kinds/*`)
 */

import { apiGet, apiPatch, apiPost } from '@/shared/lib/api';

export const PM_ACTIVITIES_QUERY_KEY = ['pm-cost', 'activities'] as const;
export const PM_AREA_KINDS_QUERY_KEY = ['pm-cost', 'area-kinds'] as const;

export interface PMActivity {
  id: string;
  code: string;
  name: string;
  parent_id: string | null;
  sort_order: number;
  is_active: boolean;
  replaced_by: string[] | null;
  created_at: string;
  updated_at: string;
}

export interface PMActivityListResponse {
  items: PMActivity[];
  total: number;
}

export interface PMActivityCreate {
  code: string;
  name: string;
  parent_id?: string | null;
  sort_order?: number;
  is_active?: boolean;
}

export interface PMActivityRename {
  code?: string;
  name?: string;
  parent_id?: string | null;
  update_parent?: boolean;
  sort_order?: number;
  is_active?: boolean;
}

export interface PMActivitySplitTarget {
  code: string;
  name: string;
  parent_id?: string | null;
  sort_order?: number | null;
}

export interface PMActivitySplitResponse {
  replaced: PMActivity;
  created: PMActivity[];
}

export type ActivityPasteIssueKind =
  | 'blank_code'
  | 'blank_name'
  | 'invalid_columns'
  | 'duplicate_in_paste'
  | 'exists_active'
  | 'unknown_parent'
  | 'parent_cycle'
  | 'parent_has_error';

export interface ActivityPasteIssue {
  kind: ActivityPasteIssueKind;
  message: string;
  related_code?: string | null;
}

export interface ActivityPastePreviewRow {
  row_index: number;
  code: string;
  name: string;
  parent_code: string | null;
  depth: number;
  valid: boolean;
  issues: ActivityPasteIssue[];
}

export interface ActivityPasteRowInput {
  row_index?: number;
  code: string;
  name: string;
  parent_code?: string | null;
}

export interface ActivityPasteRequest {
  text?: string;
  rows?: ActivityPasteRowInput[];
  has_header?: boolean;
}

export interface ActivityPastePreviewResponse {
  rows: ActivityPastePreviewRow[];
  total_rows: number;
  valid_count: number;
  error_count: number;
  can_commit: boolean;
}

export interface ActivityPasteCommitResponse {
  items: PMActivity[];
  total: number;
}

export interface PMAreaKind {
  id: string;
  code: string;
  name: string;
  name_en: string | null;
  sort_order: number;
  is_active: boolean;
  is_default_rzp: boolean;
  created_at: string;
  updated_at: string;
}

export interface PMAreaKindListResponse {
  items: PMAreaKind[];
  total: number;
}

export interface PMAreaKindCreate {
  code: string;
  name: string;
  name_en?: string | null;
  sort_order?: number;
  is_active?: boolean;
  is_default_rzp?: boolean;
}

export interface PMAreaKindUpdate {
  code?: string;
  name?: string;
  name_en?: string | null;
  sort_order?: number;
  is_active?: boolean;
  is_default_rzp?: boolean;
}

export async function listActivities(activeOnly: boolean): Promise<PMActivityListResponse> {
  return apiGet<PMActivityListResponse>(`/v1/pm-cost/activities/?active_only=${activeOnly}`);
}

export async function createActivity(body: PMActivityCreate): Promise<PMActivity> {
  return apiPost<PMActivity, PMActivityCreate>('/v1/pm-cost/activities/', body);
}

export async function updateActivity(
  activityId: string,
  body: PMActivityRename,
): Promise<PMActivity> {
  return apiPatch<PMActivity, PMActivityRename>(`/v1/pm-cost/activities/${activityId}`, body);
}

export async function splitActivity(
  activityId: string,
  targets: PMActivitySplitTarget[],
): Promise<PMActivitySplitResponse> {
  return apiPost<PMActivitySplitResponse, { targets: PMActivitySplitTarget[] }>(
    `/v1/pm-cost/activities/${activityId}/split`,
    { targets },
  );
}

export async function reorderActivities(orderedIds: string[]): Promise<PMActivityListResponse> {
  return apiPost<PMActivityListResponse, { ordered_ids: string[] }>(
    '/v1/pm-cost/activities/reorder',
    { ordered_ids: orderedIds },
  );
}

export async function previewActivityPaste(
  body: ActivityPasteRequest,
): Promise<ActivityPastePreviewResponse> {
  return apiPost<ActivityPastePreviewResponse, ActivityPasteRequest>(
    '/v1/pm-cost/activities/paste/preview',
    body,
  );
}

export async function commitActivityPaste(
  body: ActivityPasteRequest,
): Promise<ActivityPasteCommitResponse> {
  return apiPost<ActivityPasteCommitResponse, ActivityPasteRequest>(
    '/v1/pm-cost/activities/paste/commit',
    body,
  );
}

export async function listAreaKinds(activeOnly: boolean): Promise<PMAreaKindListResponse> {
  return apiGet<PMAreaKindListResponse>(`/v1/pm-cost/area-kinds/?active_only=${activeOnly}`);
}

export async function createAreaKind(body: PMAreaKindCreate): Promise<PMAreaKind> {
  return apiPost<PMAreaKind, PMAreaKindCreate>('/v1/pm-cost/area-kinds/', body);
}

export async function updateAreaKind(
  areaKindId: string,
  body: PMAreaKindUpdate,
): Promise<PMAreaKind> {
  return apiPatch<PMAreaKind, PMAreaKindUpdate>(`/v1/pm-cost/area-kinds/${areaKindId}`, body);
}

export async function reorderAreaKinds(orderedIds: string[]): Promise<PMAreaKindListResponse> {
  return apiPost<PMAreaKindListResponse, { ordered_ids: string[] }>(
    '/v1/pm-cost/area-kinds/reorder',
    { ordered_ids: orderedIds },
  );
}
