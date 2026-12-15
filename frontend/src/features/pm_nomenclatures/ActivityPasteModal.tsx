// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Tab-separated activity catalogue paste modal with preview and inline repair.
 *
 * Invalid, duplicated, or unknown-parent rows are held for correction and never
 * silently dropped.
 */

import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, ClipboardPaste, RefreshCw, X } from 'lucide-react';
import { Badge, Button } from '@/shared/ui';
import { useFocusTrap } from '@/shared/hooks/useFocusTrap';
import { getErrorMessage } from '@/shared/lib/api';
import { useToastStore } from '@/stores/useToastStore';
import {
  commitActivityPaste,
  PM_ACTIVITIES_QUERY_KEY,
  previewActivityPaste,
  type ActivityPasteIssue,
  type ActivityPasteIssueKind,
  type ActivityPastePreviewResponse,
  type ActivityPasteRowInput,
} from './api';

export interface ActivityPasteModalProps {
  open: boolean;
  onClose: () => void;
}

const ISSUE_KEYS: Record<ActivityPasteIssueKind, { key: string; defaultValue: string }> = {
  blank_code: {
    key: 'pm.nomenclatures.paste.issue_blank_code',
    defaultValue: 'Code is required',
  },
  blank_name: {
    key: 'pm.nomenclatures.paste.issue_blank_name',
    defaultValue: 'Name is required',
  },
  invalid_columns: {
    key: 'pm.nomenclatures.paste.issue_invalid_columns',
    defaultValue: 'Expected 2 or 3 tab-separated columns',
  },
  duplicate_in_paste: {
    key: 'pm.nomenclatures.paste.issue_duplicate_in_paste',
    defaultValue: 'Duplicate code in pasted rows',
  },
  exists_active: {
    key: 'pm.nomenclatures.paste.issue_exists_active',
    defaultValue: 'Active code already exists',
  },
  unknown_parent: {
    key: 'pm.nomenclatures.paste.issue_unknown_parent',
    defaultValue: 'Unknown parent code',
  },
  parent_cycle: {
    key: 'pm.nomenclatures.paste.issue_parent_cycle',
    defaultValue: 'Parent link creates a cycle',
  },
  parent_has_error: {
    key: 'pm.nomenclatures.paste.issue_parent_has_error',
    defaultValue: 'Parent row needs correction',
  },
};

export function ActivityPasteModal({ open, onClose }: ActivityPasteModalProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const addToast = useToastStore((s) => s.addToast);
  const dialogRef = useRef<HTMLDivElement>(null);

  const [rawText, setRawText] = useState('');
  const [hasHeader, setHasHeader] = useState(false);
  const [preview, setPreview] = useState<ActivityPastePreviewResponse | null>(null);
  const [editableRows, setEditableRows] = useState<ActivityPasteRowInput[]>([]);
  const [dirtyRows, setDirtyRows] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useFocusTrap(dialogRef, open);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const previewMutation = useMutation({
    mutationFn: (body: Parameters<typeof previewActivityPaste>[0]) => previewActivityPaste(body),
    onSuccess: (data) => {
      setErrorMessage(null);
      setPreview(data);
      setEditableRows(
        data.rows.map((row) => ({
          row_index: row.row_index,
          code: row.code,
          name: row.name,
          parent_code: row.parent_code ?? '',
        })),
      );
      setDirtyRows(false);
    },
    onError: (err: unknown) => {
      setErrorMessage(getErrorMessage(err));
    },
  });

  const commitMutation = useMutation({
    mutationFn: (body: Parameters<typeof commitActivityPaste>[0]) => commitActivityPaste(body),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: PM_ACTIVITIES_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.paste.committed_toast', {
          defaultValue: 'Saved {{saved}} activities',
          saved: data.total,
        }),
      });
      setRawText('');
      setPreview(null);
      setEditableRows([]);
      setDirtyRows(false);
      setErrorMessage(null);
      onClose();
    },
    onError: (err: unknown) => {
      setErrorMessage(getErrorMessage(err));
    },
  });

  if (!open) return null;

  const handlePreviewText = () => {
    if (!rawText.trim()) return;
    previewMutation.mutate({ text: rawText, has_header: hasHeader });
  };

  const handleRecheckRows = () => {
    previewMutation.mutate({
      rows: editableRows.map((row) => ({
        row_index: row.row_index,
        code: row.code,
        name: row.name,
        parent_code: row.parent_code?.trim() ? row.parent_code.trim() : null,
      })),
    });
  };

  const handleCommit = () => {
    if (!preview || !preview.can_commit || dirtyRows) return;
    commitMutation.mutate({
      rows: editableRows.map((row) => ({
        row_index: row.row_index,
        code: row.code,
        name: row.name,
        parent_code: row.parent_code?.trim() ? row.parent_code.trim() : null,
      })),
    });
  };

  const updateRowField = (
    index: number,
    field: 'code' | 'name' | 'parent_code',
    value: string,
  ) => {
    setEditableRows((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, [field]: value } : row)),
    );
    setDirtyRows(true);
  };

  const issueLabel = (issue: ActivityPasteIssue): string => {
    const spec = ISSUE_KEYS[issue.kind];
    const base = t(spec.key, { defaultValue: spec.defaultValue });
    return issue.related_code ? `${base} (${issue.related_code})` : base;
  };

  const canSave = Boolean(preview?.can_commit && !dirtyRows && !previewMutation.isPending);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      data-testid="activity-paste-modal"
    >
      <div
        className="absolute inset-0 bg-black/60 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={t('pm.nomenclatures.paste.title', {
          defaultValue: 'Paste activity catalogue',
        })}
        className="relative z-10 flex max-h-[90vh] w-full max-w-4xl flex-col rounded-2xl border border-border-light bg-surface-elevated shadow-xl"
      >
        <div className="flex items-start justify-between gap-4 border-b border-border-light px-6 py-4">
          <div className="min-w-0">
            <h2 className="flex items-center gap-2 text-lg font-semibold text-content-primary">
              <ClipboardPaste size={18} className="text-oe-blue shrink-0" aria-hidden="true" />
              {t('pm.nomenclatures.paste.title', { defaultValue: 'Paste activity catalogue' })}
            </h2>
            <p className="mt-1 text-xs text-content-secondary">
              {t('pm.nomenclatures.paste.instructions', {
                defaultValue:
                  'Paste tab-separated rows with 2 or 3 columns: code, name, and optional parent code. Invalid or duplicate rows are held for correction and never dropped.',
              })}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('pm.nomenclatures.common.close', { defaultValue: 'Close' })}
            className="rounded-lg p-1.5 text-content-secondary hover:bg-surface-secondary hover:text-content-primary"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-6 py-4">
          <div>
            <label
              htmlFor="pm-activity-paste-text"
              className="mb-1.5 block text-sm font-medium text-content-primary"
            >
              {t('pm.nomenclatures.paste.textarea_label', {
                defaultValue: 'Tab-separated catalogue rows',
              })}
            </label>
            <textarea
              id="pm-activity-paste-text"
              data-testid="activity-paste-textarea"
              rows={5}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              placeholder={t('pm.nomenclatures.paste.textarea_placeholder', {
                defaultValue: 'Example: code [TAB] name [TAB] parent code (optional)',
              })}
              className="w-full rounded-lg border border-border bg-surface-primary px-3 py-2 font-mono text-xs text-content-primary placeholder:text-content-tertiary focus:border-oe-blue focus:outline-none focus:ring-2 focus:ring-oe-blue/30"
            />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
              <label className="inline-flex items-center gap-2 text-xs text-content-secondary">
                <input
                  type="checkbox"
                  checked={hasHeader}
                  onChange={(e) => setHasHeader(e.target.checked)}
                  className="h-4 w-4 rounded border-border text-oe-blue focus:ring-oe-blue"
                />
                {t('pm.nomenclatures.paste.has_header', {
                  defaultValue: 'First row is a header',
                })}
              </label>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                loading={previewMutation.isPending}
                disabled={!rawText.trim()}
                onClick={handlePreviewText}
                data-testid="activity-paste-preview-btn"
              >
                {t('pm.nomenclatures.paste.preview_btn', { defaultValue: 'Preview' })}
              </Button>
            </div>
          </div>

          {errorMessage && (
            <div
              role="alert"
              className="rounded-lg border border-semantic-error bg-semantic-error-bg px-3.5 py-2.5 text-xs text-semantic-error"
            >
              {errorMessage}
            </div>
          )}

          {preview && (
            <div className="space-y-3" data-testid="activity-paste-preview">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={preview.error_count > 0 ? 'warning' : 'success'}>
                    {t('pm.nomenclatures.paste.summary', {
                      defaultValue: '{{total}} rows: {{valid}} valid, {{errors}} need correction',
                      total: preview.total_rows,
                      valid: preview.valid_count,
                      errors: preview.error_count,
                    })}
                  </Badge>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  icon={<RefreshCw size={13} />}
                  loading={previewMutation.isPending}
                  onClick={handleRecheckRows}
                  data-testid="activity-paste-recheck-btn"
                >
                  {t('pm.nomenclatures.paste.recheck_btn', { defaultValue: 'Re-validate rows' })}
                </Button>
              </div>

              {preview.error_count > 0 && (
                <div className="flex items-start gap-2 rounded-lg border border-semantic-warning bg-semantic-warning-bg px-3.5 py-2.5 text-xs text-content-primary">
                  <AlertTriangle
                    size={15}
                    className="mt-0.5 shrink-0 text-semantic-warning"
                    aria-hidden="true"
                  />
                  <span>
                    {t('pm.nomenclatures.paste.held_notice', {
                      defaultValue:
                        'Fix the highlighted rows below and click Re-validate before saving. No rows were dropped.',
                    })}
                  </span>
                </div>
              )}

              <div className="overflow-x-auto rounded-xl border border-border-light">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-surface-secondary text-content-secondary">
                    <tr>
                      <th className="w-14 px-3 py-2 font-medium">
                        {t('pm.nomenclatures.paste.col_row', { defaultValue: 'Row' })}
                      </th>
                      <th className="w-36 px-3 py-2 font-medium">
                        {t('pm.nomenclatures.paste.col_code', { defaultValue: 'Code' })}
                      </th>
                      <th className="px-3 py-2 font-medium">
                        {t('pm.nomenclatures.paste.col_name', { defaultValue: 'Name' })}
                      </th>
                      <th className="w-36 px-3 py-2 font-medium">
                        {t('pm.nomenclatures.paste.col_parent', { defaultValue: 'Parent code' })}
                      </th>
                      <th className="w-60 px-3 py-2 font-medium">
                        {t('pm.nomenclatures.paste.col_status', { defaultValue: 'Validation' })}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-light">
                    {preview.rows.map((row, idx) => {
                      const edited = editableRows[idx] ?? {
                        row_index: row.row_index,
                        code: row.code,
                        name: row.name,
                        parent_code: row.parent_code ?? '',
                      };
                      const rowClass = row.valid
                        ? 'bg-surface-elevated'
                        : 'bg-semantic-error-bg';
                      return (
                        <tr
                          key={`${row.row_index}-${idx}`}
                          className={rowClass}
                          data-testid={`paste-preview-row-${row.row_index}`}
                        >
                          <td className="px-3 py-2 font-mono text-content-tertiary">
                            {row.row_index}
                          </td>
                          <td className="px-3 py-2">
                            <div style={{ paddingLeft: `${Math.min(row.depth, 5) * 14}px` }}>
                              <input
                                type="text"
                                value={edited.code}
                                onChange={(e) => updateRowField(idx, 'code', e.target.value)}
                                aria-label={t('pm.nomenclatures.paste.edit_code_label', {
                                  defaultValue: 'Code for row {{row}}',
                                  row: row.row_index,
                                })}
                                className="w-full rounded border border-border bg-surface-primary px-2 py-1 font-mono text-xs text-content-primary focus:border-oe-blue focus:outline-none"
                              />
                            </div>
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="text"
                              value={edited.name}
                              onChange={(e) => updateRowField(idx, 'name', e.target.value)}
                              aria-label={t('pm.nomenclatures.paste.edit_name_label', {
                                defaultValue: 'Name for row {{row}}',
                                row: row.row_index,
                              })}
                              className="w-full rounded border border-border bg-surface-primary px-2 py-1 text-xs text-content-primary focus:border-oe-blue focus:outline-none"
                            />
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="text"
                              value={edited.parent_code ?? ''}
                              onChange={(e) => updateRowField(idx, 'parent_code', e.target.value)}
                              aria-label={t('pm.nomenclatures.paste.edit_parent_label', {
                                defaultValue: 'Parent code for row {{row}}',
                                row: row.row_index,
                              })}
                              className="w-full rounded border border-border bg-surface-primary px-2 py-1 font-mono text-xs text-content-primary focus:border-oe-blue focus:outline-none"
                            />
                          </td>
                          <td className="px-3 py-2">
                            {row.valid ? (
                              <span className="inline-flex items-center gap-1 text-semantic-success">
                                <CheckCircle2 size={13} aria-hidden="true" />
                                {t('pm.nomenclatures.paste.row_ok', { defaultValue: 'Ready' })}
                              </span>
                            ) : (
                              <ul className="space-y-1">
                                {row.issues.map((issue, iIdx) => (
                                  <li
                                    key={`${issue.kind}-${iIdx}`}
                                    className="text-semantic-error font-medium"
                                  >
                                    {issueLabel(issue)}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-border-light px-6 py-4">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t('pm.nomenclatures.common.cancel', { defaultValue: 'Cancel' })}
          </Button>
          <Button
            type="button"
            variant="primary"
            disabled={!canSave}
            loading={commitMutation.isPending}
            onClick={handleCommit}
            data-testid="activity-paste-commit-btn"
          >
            {t('pm.nomenclatures.paste.commit_btn', {
              defaultValue: 'Save {{valid}} activities',
              valid: preview?.valid_count ?? 0,
            })}
          </Button>
        </div>
      </div>
    </div>
  );
}
