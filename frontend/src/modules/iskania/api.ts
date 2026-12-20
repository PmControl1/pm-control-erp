/**
 * Payment requests (искания за плащане): API types and calls.
 *
 * The server owns every rule: totals, blockers, numbering and file output. The
 * screen only shows what the server returns and sends edits back with the
 * version it was looking at.
 */

import { API_BASE, apiGet, apiPatch, apiPost, apiPut, extractErrorMessageFromBody, fetchWithAuth } from '@/shared/lib/api';

export const ISKANIA_BASE = '/v1/iskania';

export type MoneyState = 'known' | 'absent' | 'unknown';

export interface FieldSource {
  kind: string;
  page_id?: string;
  location?: string;
}

export interface MoneyCandidate {
  state: MoneyState;
  value: string | null;
  page_id?: string;
  location?: string;
  raw?: string;
}

export interface MoneyField {
  state: MoneyState;
  value: string | null;
  source?: FieldSource;
  candidates?: { a?: MoneyCandidate | null; b?: MoneyCandidate | null };
}

export interface TextField {
  value: string;
  source?: FieldSource;
  candidates?: Record<string, string>;
}

export interface Adjustment {
  label: string;
  amount: string;
  source?: FieldSource;
}

export interface Disagreement {
  id: string;
  code: string;
  field: string;
  blocking: boolean;
  params: Record<string, string>;
  acknowledgeable: boolean;
  resolved: boolean;
  resolution: { by?: string; at?: string; note?: string; auto?: boolean } | null;
  origin: string;
}

export interface RequestPage {
  page_id: string;
  doc_type: string;
  state: 'included' | 'excluded';
  reason: string;
  rotation: 0 | 90 | 180 | 270;
}

export interface OutputState {
  status: 'pending' | 'done' | 'failed' | 'blocked' | 'disabled' | 'awaiting';
  error?: string | null;
  error_code?: string | null;
  at?: string | null;
  label?: string | null;
}

export interface SignedCover {
  id: string;
  file_name: string;
  at: string;
  issue_version: number;
  status: 'pending' | 'accepted' | 'stale' | 'superseded';
  reading_error: string | null;
  signature_seen: boolean | null;
  checks: { field: string; expected: string; found: string | null; ok: boolean | null }[];
}

export interface IskaniaRequest {
  id: string;
  project_id: string;
  project_name: string;
  batch_id: string | null;
  status: 'draft' | 'needs_review' | 'ready' | 'issued' | 'reopened' | 'cancelled';
  review_flags: string[];
  number: number | null;
  number_display: string | null;
  draft_reference: string;
  supplier_name: string;
  invoice_number: string;
  invoice_date: string;
  currency: string;
  payable: string | null;
  fields: Record<string, MoneyField | TextField | Adjustment[] | undefined>;
  disagreements: Disagreement[];
  blockers: Disagreement[];
  corrections: { at: string; by: string; field: string; note: string }[];
  pages: RequestPage[];
  notes: string;
  row_version: number;
  issue_version: number;
  issued_at: string | null;
  outputs: Record<string, OutputState>;
  signed_covers: SignedCover[];
  register_row: number | null;
  register_revision: number | null;
  register_mode: 'copy' | 'live';
}

export interface BatchPage {
  page_id: string;
  file_index: number;
  page_index: number;
  file_name: string;
  width: number;
  height: number;
  doc_type: string;
  rotation_suggested: number;
  request_id: string | null;
  state: 'included' | 'held' | 'excluded';
  reason: string;
  candidates: string[];
  has_preview: boolean;
}

export interface RequestSummary {
  id: string;
  packet_index: number;
  status: IskaniaRequest['status'];
  supplier_name: string;
  invoice_number: string;
  payable: string | null;
  currency: string;
  number_display: string | null;
  draft_reference: string;
  blockers: number;
  review_flags: string[];
}

export interface Batch {
  id: string;
  project_id: string;
  project_name: string;
  status: 'queued' | 'processing' | 'review' | 'failed' | 'cancelled';
  stage: string;
  progress: number;
  attempt: number;
  extraction: string;
  error_code: string | null;
  safe_error: string | null;
  files: { file_index: number; name: string; page_count: number; size: number }[];
  pages: BatchPage[];
  requests: RequestSummary[];
  warnings: { code: string; params: Record<string, string> }[];
  usage: { calls?: number; input_tokens?: number; output_tokens?: number };
  export: { at?: string; requests?: number; workbook_revision?: number };
  created_at: string;
}

export interface BatchListItem {
  id: string;
  project_id: string;
  project_name: string;
  status: Batch['status'];
  stage: string;
  progress: number;
  file_names: string[];
  requests: number;
  created_at: string;
}

export interface Status {
  enabled: boolean;
  extraction_available: boolean;
  extraction_reason: string;
  external_processing: boolean;
  key_configured: boolean;
  model: string;
  register_mode: 'copy' | 'live';
  is_admin: boolean;
  max_files: number;
  max_pages: number;
  max_file_mb: number;
}

export interface ProfileConfig {
  display_name: string;
  clients: { name: string; eik: string }[];
  subprojects: string[];
  manager: string;
  requesters: string[];
  default_requester: string;
  approvers: { role: 'prepared' | 'checked' | 'approved'; name: string; title: string }[];
  budget_codes: { code: string; activity: string }[];
  supplier_contracts: { supplier_eik: string; supplier_name: string; contract: string; budget_code: string; payment_type: string }[];
  payment_types: { code: string; label: string; vat_exempt: boolean; verified: boolean }[];
  money: { currency: 'EUR'; vat_rate: string; rounding_places: number; tolerance: string };
  documents: { cover_template: string; title: string; attachment_order: string[]; output_name: string };
  register: {
    worksheet: string;
    header_row: number;
    header_fingerprint: Record<string, string>;
    first_row: number;
    last_row: number;
    columns: Record<string, string>;
    formula_columns: string[];
    signs: Record<string, number>;
    work_amount_multiplier: string;
    mapping_verified: boolean;
    live_approved: boolean;
    publish_path: string;
  };
  numbering: { mode: 'test' | 'erp' | 'manual'; series: string; prefix: string; test_prefix: string; start_at: number; width: number };
}

export interface Profile {
  project_id: string;
  project_name: string;
  version: number;
  enabled: boolean;
  verified: boolean;
  usable: boolean;
  config: ProfileConfig;
  template_filename: string | null;
  has_template: boolean;
  has_logo: boolean;
  verification: {
    report?: { workbook?: boolean; template?: { ok?: boolean; next_row?: number; problems?: Record<string, string>[] } | null; sample_row?: number; sample_payable?: string };
    has_sample_cover?: boolean;
    has_sample_workbook?: boolean;
    excel_checked?: boolean;
    note?: string;
  };
  verified_at: string | null;
  readiness: string[];
}

export interface RegisterItem {
  id: string;
  project_id: string;
  project_name: string;
  number_display: string | null;
  draft_reference: string;
  invoice_number: string;
  invoice_date: string;
  supplier_name: string;
  payable: string | null;
  currency: string;
  status: IskaniaRequest['status'];
  issued_at: string | null;
  created_at: string;
  created_by_name: string;
  has_pdf: boolean;
  has_excel: boolean;
}

export interface Page<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
}

/** A refused request with the server's code, so the screen can say why. */
export class IskaniaError extends Error {
  constructor(
    message: string,
    public readonly code: string | null,
    public readonly params: Record<string, string>,
    public readonly status: number,
  ) {
    super(message);
  }
}

async function send<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetchWithAuth(`${API_BASE}${path}`, init);
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      /* not JSON */
    }
    const detail = (body as { detail?: { code?: string; params?: Record<string, string> } } | null)?.detail;
    throw new IskaniaError(
      extractErrorMessageFromBody(body) ?? `HTTP ${response.status}`,
      typeof detail === 'object' && detail ? (detail.code ?? null) : null,
      (typeof detail === 'object' && detail?.params) || {},
      response.status,
    );
  }
  return (await response.json()) as T;
}

export const iskaniaApi = {
  status: () => apiGet<Status>(`${ISKANIA_BASE}/status`),
  projects: () => apiGet<Page<Profile>>(`${ISKANIA_BASE}/projects`),
  profile: (projectId: string) => apiGet<Profile>(`${ISKANIA_BASE}/projects/${projectId}/settings`),
  saveProfile: (projectId: string, config: ProfileConfig) =>
    apiPut<Profile>(`${ISKANIA_BASE}/projects/${projectId}/settings`, { config }),
  uploadTemplate: (projectId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return send<Profile>(`${ISKANIA_BASE}/projects/${projectId}/template`, { method: 'POST', body: fd });
  },
  uploadLogo: (projectId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return send<Profile>(`${ISKANIA_BASE}/projects/${projectId}/logo`, { method: 'POST', body: fd });
  },
  sample: (projectId: string) => apiPost<Record<string, unknown>>(`${ISKANIA_BASE}/projects/${projectId}/sample`),
  verify: (projectId: string, body: { note: string; excel_checked: boolean; mapping_verified: boolean }) =>
    apiPost<Profile>(`${ISKANIA_BASE}/projects/${projectId}/verify`, body),
  enable: (projectId: string, enabled: boolean) =>
    apiPost<Profile>(`${ISKANIA_BASE}/projects/${projectId}/enable`, { enabled }),
  selfTest: () =>
    apiPost<{ ok: boolean; model: string; duration_ms: number; error_code: string | null; message: string }>(
      `${ISKANIA_BASE}/self-test`,
    ),

  createBatch: (projectId: string, files: File[]) => {
    const fd = new FormData();
    fd.append('project_id', projectId);
    for (const f of files) fd.append('files', f);
    return send<Batch>(`${ISKANIA_BASE}/batches`, { method: 'POST', body: fd });
  },
  batches: (open = true) => apiGet<Page<BatchListItem>>(`${ISKANIA_BASE}/batches?open=${open}&mine=true`),
  batch: (id: string) => apiGet<Batch>(`${ISKANIA_BASE}/batches/${id}`),
  retryBatch: (id: string) => apiPost<Batch>(`${ISKANIA_BASE}/batches/${id}/retry`),
  cancelBatch: (id: string) => apiPost<Batch>(`${ISKANIA_BASE}/batches/${id}/cancel`),
  assignPage: (batchId: string, pageId: string, body: { request_id: string | null; state: string; reason: string }) =>
    apiPost<Batch>(`${ISKANIA_BASE}/batches/${batchId}/pages/${pageId}/assign`, body),
  addRequest: (batchId: string) => apiPost<IskaniaRequest>(`${ISKANIA_BASE}/batches/${batchId}/requests`),
  exportBatch: (batchId: string) =>
    apiPost<{ requests: number; zip_ready: boolean; workbook_ready: boolean; workbook_error: string | null }>(
      `${ISKANIA_BASE}/batches/${batchId}/export`,
    ),

  request: (id: string) => apiGet<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}`),
  register: (query: string) => apiGet<Page<RegisterItem>>(`${ISKANIA_BASE}/requests?${query}`),
  updateRequest: (id: string, body: Record<string, unknown>) =>
    apiPatch<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}`, body),
  confirm: (id: string, body: { expected_version: number; idempotency_key: string; manual_number?: number }) =>
    send<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}/confirm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  retryOutputs: (id: string) => apiPost<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}/outputs/retry`),
  reopen: (id: string) => apiPost<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}/reopen`),
  publish: (id: string) => apiPost<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}/publish`),
  uploadSignedCover: (id: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return send<SignedCover>(`${ISKANIA_BASE}/requests/${id}/signed-cover`, { method: 'POST', body: fd });
  },
  acceptSignedCover: (id: string, coverId: string) =>
    apiPost<IskaniaRequest>(`${ISKANIA_BASE}/requests/${id}/signed-cover/${coverId}/accept`, { confirm_match: true }),
};

/** API-relative URLs for files, fetched with the bearer token by the download helper or AuthImage. */
export const iskaniaUrls = {
  pageImage: (batchId: string, pageId: string, kind: 'preview' | 'thumb' = 'preview') =>
    `${API_BASE}${ISKANIA_BASE}/batches/${batchId}/pages/${pageId}/image?kind=${kind}`,
  requestFile: (id: string, kind: 'pdf' | 'cover' | 'xlsx') => `${API_BASE}${ISKANIA_BASE}/requests/${id}/files/${kind}`,
  exportFile: (batchId: string, kind: 'zip' | 'xlsx') => `${API_BASE}${ISKANIA_BASE}/batches/${batchId}/export/${kind}`,
  sample: (projectId: string, kind: 'cover' | 'workbook') => `${API_BASE}${ISKANIA_BASE}/projects/${projectId}/sample/${kind}`,
};
