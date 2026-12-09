// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction

/** API client for the W4 file-tags module. */

import { apiDelete, apiGet, apiPatch, apiPost } from '@/shared/lib/api';
import type {
  BulkAssignPayload,
  BulkAssignResult,
  CreateTagPayload,
  FileKind,
  SeedDefaultsResult,
  TagRecord,
  UpdateTagPayload,
} from './types';

const BASE = '/v1/file-tags';

export async function fetchTags(
  projectId: string,
  category?: string,
): Promise<TagRecord[]> {
  const params = new URLSearchParams({ project_id: projectId });
  if (category) params.set('category', category);
  return apiGet<TagRecord[]>(`${BASE}/?${params.toString()}`);
}

export async function createTag(payload: CreateTagPayload): Promise<TagRecord> {
  return apiPost<TagRecord, CreateTagPayload>(`${BASE}/`, payload);
}

export async function updateTag(
  tagId: string,
  projectId: string,
  payload: UpdateTagPayload,
): Promise<TagRecord> {
  const params = new URLSearchParams({ project_id: projectId });
  return apiPatch<TagRecord, UpdateTagPayload>(
    `${BASE}/${encodeURIComponent(tagId)}/?${params.toString()}`,
    payload,
  );
}

export async function deleteTag(tagId: string, projectId: string): Promise<void> {
  const params = new URLSearchParams({ project_id: projectId });
  return apiDelete<void>(
    `${BASE}/${encodeURIComponent(tagId)}/?${params.toString()}`,
  );
}

export async function assignTag(
  tagId: string,
  projectId: string,
  payload: BulkAssignPayload,
): Promise<BulkAssignResult> {
  const params = new URLSearchParams({ project_id: projectId });
  return apiPost<BulkAssignResult, BulkAssignPayload>(
    `${BASE}/${encodeURIComponent(tagId)}/assign/?${params.toString()}`,
    payload,
  );
}

export async function unassignTag(
  tagId: string,
  projectId: string,
  payload: BulkAssignPayload,
): Promise<BulkAssignResult> {
  const params = new URLSearchParams({ project_id: projectId });
  return apiPost<BulkAssignResult, BulkAssignPayload>(
    `${BASE}/${encodeURIComponent(tagId)}/unassign/?${params.toString()}`,
    payload,
  );
}

/** Files per `/by-files/` call; the server refuses more (BY_FILES_MAX). */
const BY_FILES_MAX = 100;

type PendingTags = {
  key: string;
  resolve: (tags: TagRecord[]) => void;
  reject: (error: unknown) => void;
};
const pendingByProject = new Map<string, PendingTags[]>();

async function flushTagsFor(projectId: string): Promise<void> {
  const pending = pendingByProject.get(projectId) ?? [];
  pendingByProject.delete(projectId);
  for (let start = 0; start < pending.length; start += BY_FILES_MAX) {
    const chunk = pending.slice(start, start + BY_FILES_MAX);
    const files = [...new Set(chunk.map((p) => p.key))].join(',');
    const params = new URLSearchParams({ project_id: projectId, files });
    try {
      const byFile = await apiGet<Record<string, TagRecord[]>>(`${BASE}/by-files/?${params.toString()}`);
      for (const p of chunk) p.resolve(byFile[p.key] ?? []);
    } catch (error) {
      for (const p of chunk) p.reject(error);
    }
  }
}

/**
 * The tags on one file. Calls made in the same tick are sent together, as one
 * `/by-files/` request per hundred files (AUD-091): every visible row of the
 * file list asks for its own tags, and a 71-file folder sent 60 requests at
 * once. Callers and their query keys are unchanged.
 */
export function fetchTagsForFile(projectId: string, kind: FileKind, fileId: string): Promise<TagRecord[]> {
  return new Promise<TagRecord[]>((resolve, reject) => {
    let pending = pendingByProject.get(projectId);
    if (!pending) {
      pending = [];
      pendingByProject.set(projectId, pending);
      setTimeout(() => void flushTagsFor(projectId), 0);
    }
    pending.push({ key: `${kind}:${fileId}`, resolve, reject });
  });
}

export async function seedDefaultTags(projectId: string): Promise<SeedDefaultsResult> {
  const params = new URLSearchParams({ project_id: projectId });
  return apiPost<SeedDefaultsResult, undefined>(
    `${BASE}/seed-defaults/?${params.toString()}`,
  );
}
