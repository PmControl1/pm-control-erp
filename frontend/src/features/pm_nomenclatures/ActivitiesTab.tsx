// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Firm-wide activity catalogue tree tab (T04b).
 *
 * All signed-in users may view; only administrators may create, rename, move,
 * reorder, split, deactivate, or paste activities.
 */

import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  ClipboardPaste,
  GitBranch,
  ListTree,
  Pencil,
  Plus,
  Power,
  RotateCcw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  EmptyState,
  ErrorState,
  Input,
  SkeletonTable,
} from '@/shared/ui';
import { useFocusTrap } from '@/shared/hooks/useFocusTrap';
import { getErrorMessage } from '@/shared/lib/api';
import { useToastStore } from '@/stores/useToastStore';
import {
  createActivity,
  listActivities,
  PM_ACTIVITIES_QUERY_KEY,
  reorderActivities,
  splitActivity,
  updateActivity,
  type PMActivity,
  type PMActivitySplitTarget,
} from './api';
import {
  buildActivityTree,
  collectDescendantIds,
  flattenActivityTree,
  formatReplacedBy,
  swapAdjacentIds,
} from './tree';
import { ActivityPasteModal } from './ActivityPasteModal';

export interface ActivitiesTabProps {
  isAdmin: boolean;
}

interface ActivityFormState {
  code: string;
  name: string;
  parent_id: string;
}

interface SplitTargetDraft {
  code: string;
  name: string;
}

const EMPTY_FORM: ActivityFormState = { code: '', name: '', parent_id: '' };

export function ActivitiesTab({ isAdmin }: ActivitiesTabProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const addToast = useToastStore((s) => s.addToast);

  const [showInactive, setShowInactive] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set());

  const [pasteOpen, setPasteOpen] = useState(false);

  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editingActivity, setEditingActivity] = useState<PMActivity | null>(null);
  const [form, setForm] = useState<ActivityFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const editDialogRef = useRef<HTMLDivElement>(null);

  const [splitTargetActivity, setSplitTargetActivity] = useState<PMActivity | null>(null);
  const [splitDrafts, setSplitDrafts] = useState<SplitTargetDraft[]>([
    { code: '', name: '' },
    { code: '', name: '' },
  ]);
  const [splitError, setSplitError] = useState<string | null>(null);
  const splitDialogRef = useRef<HTMLDivElement>(null);

  useFocusTrap(editDialogRef, editModalOpen);
  useFocusTrap(splitDialogRef, splitTargetActivity !== null);

  useEffect(() => {
    if (!editModalOpen && !splitTargetActivity) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setEditModalOpen(false);
        setSplitTargetActivity(null);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [editModalOpen, splitTargetActivity]);

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: [...PM_ACTIVITIES_QUERY_KEY, showInactive],
    queryFn: () => listActivities(!showInactive),
  });

  const activities = useMemo(() => data?.items ?? [], [data]);
  const byId = useMemo(() => new Map(activities.map((a) => [a.id, a])), [activities]);

  const roots = useMemo(() => buildActivityTree(activities), [activities]);
  const rows = useMemo(
    () => flattenActivityTree(roots, collapsedIds, searchQuery),
    [roots, collapsedIds, searchQuery],
  );

  const blockedParentIds = useMemo(() => {
    if (!editingActivity) return new Set<string>();
    return collectDescendantIds(activities, editingActivity.id);
  }, [activities, editingActivity]);

  const parentChoices = useMemo(() => {
    return activities
      .filter((a) => a.is_active && !blockedParentIds.has(a.id))
      .sort((a, b) => a.code.localeCompare(b.code, undefined, { numeric: true }));
  }, [activities, blockedParentIds]);

  const createMutation = useMutation({
    mutationFn: (body: Parameters<typeof createActivity>[0]) => createActivity(body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PM_ACTIVITIES_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.activities.created_toast', {
          defaultValue: 'Activity created',
        }),
      });
      setEditModalOpen(false);
    },
    onError: (err: unknown) => {
      setFormError(getErrorMessage(err));
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof updateActivity>[1] }) =>
      updateActivity(id, body),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: PM_ACTIVITIES_QUERY_KEY });
      const title =
        variables.body.is_active === false
          ? t('pm.nomenclatures.activities.deactivated_toast', {
              defaultValue: 'Activity deactivated',
            })
          : variables.body.is_active === true
            ? t('pm.nomenclatures.activities.reactivated_toast', {
                defaultValue: 'Activity reactivated',
              })
            : t('pm.nomenclatures.activities.updated_toast', {
                defaultValue: 'Activity updated',
              });
      addToast({ type: 'success', title });
      setEditModalOpen(false);
    },
    onError: (err: unknown) => {
      const msg = getErrorMessage(err);
      setFormError(msg);
      addToast({ type: 'error', title: msg });
    },
  });

  const reorderMutation = useMutation({
    mutationFn: (ids: string[]) => reorderActivities(ids),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PM_ACTIVITIES_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.activities.reordered_toast', {
          defaultValue: 'Order saved',
        }),
      });
    },
    onError: (err: unknown) => {
      addToast({ type: 'error', title: getErrorMessage(err) });
    },
  });

  const splitMutation = useMutation({
    mutationFn: ({ id, targets }: { id: string; targets: PMActivitySplitTarget[] }) =>
      splitActivity(id, targets),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PM_ACTIVITIES_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.activities.split_toast', {
          defaultValue: 'Activity split completed',
        }),
      });
      setSplitTargetActivity(null);
    },
    onError: (err: unknown) => {
      setSplitError(getErrorMessage(err));
    },
  });

  const toggleCollapse = (id: string) => {
    setCollapsedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const openCreateModal = (parentId = '') => {
    setEditingActivity(null);
    setForm({ code: '', name: '', parent_id: parentId });
    setFormError(null);
    setEditModalOpen(true);
  };

  const openEditModal = (activity: PMActivity) => {
    setEditingActivity(activity);
    setForm({
      code: activity.code,
      name: activity.name,
      parent_id: activity.parent_id ?? '',
    });
    setFormError(null);
    setEditModalOpen(true);
  };

  const openSplitModal = (activity: PMActivity) => {
    setSplitTargetActivity(activity);
    setSplitDrafts([
      { code: `${activity.code}.1`, name: '' },
      { code: `${activity.code}.2`, name: '' },
    ]);
    setSplitError(null);
  };

  const handleEditSubmit = (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const trimmedCode = form.code.trim();
    const trimmedName = form.name.trim();
    const nextParentId = form.parent_id || null;
    if (!trimmedCode || !trimmedName) return;

    if (editingActivity) {
      const parentChanged = nextParentId !== (editingActivity.parent_id ?? null);
      updateMutation.mutate({
        id: editingActivity.id,
        body: {
          code: trimmedCode,
          name: trimmedName,
          ...(parentChanged ? { parent_id: nextParentId, update_parent: true } : {}),
        },
      });
    } else {
      const siblingCount = activities.filter((a) => (a.parent_id ?? null) === nextParentId).length;
      createMutation.mutate({
        code: trimmedCode,
        name: trimmedName,
        parent_id: nextParentId,
        sort_order: siblingCount,
      });
    }
  };

  const handleSplitSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!splitTargetActivity) return;
    setSplitError(null);

    const cleaned = splitDrafts
      .map((d) => ({ code: d.code.trim(), name: d.name.trim() }))
      .filter((d) => d.code.length > 0 && d.name.length > 0);

    if (cleaned.length < 2) {
      setSplitError(
        t('pm.nomenclatures.activities.split_min_targets', {
          defaultValue: 'Enter at least two replacement activities with both code and name.',
        }),
      );
      return;
    }

    splitMutation.mutate({
      id: splitTargetActivity.id,
      targets: cleaned.map((item, idx) => ({
        code: item.code,
        name: item.name,
        parent_id: splitTargetActivity.parent_id,
        sort_order: splitTargetActivity.sort_order + idx,
      })),
    });
  };

  const handleReorder = (
    siblingIds: readonly string[],
    siblingIndex: number,
    direction: 'up' | 'down',
  ) => {
    const nextOrder = swapAdjacentIds(siblingIds, siblingIndex, direction);
    if (!nextOrder) return;
    reorderMutation.mutate(nextOrder);
  };

  return (
    <Card data-testid="pm-activities-tab">
      <CardHeader
        title={t('pm.nomenclatures.activities.title', { defaultValue: 'Activity catalogue' })}
        subtitle={t('pm.nomenclatures.activities.subtitle', {
          defaultValue:
            'Hierarchical firm codes. Renaming keeps the permanent ID; splitting deactivates the old code and records its replacements.',
        })}
        action={
          isAdmin ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                icon={<ClipboardPaste size={14} />}
                onClick={() => setPasteOpen(true)}
                data-testid="activity-paste-open-btn"
              >
                {t('pm.nomenclatures.activities.paste', { defaultValue: 'Paste table' })}
              </Button>
              <Button
                type="button"
                size="sm"
                icon={<Plus size={14} />}
                onClick={() => openCreateModal('')}
                data-testid="activity-add-btn"
              >
                {t('pm.nomenclatures.activities.add', { defaultValue: 'New activity' })}
              </Button>
            </div>
          ) : undefined
        }
      />

      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="w-full max-w-xs">
            <Input
              id="pm-activities-search"
              icon={<Search size={14} />}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              aria-label={t('pm.nomenclatures.activities.search_label', {
                defaultValue: 'Filter activities',
              })}
              placeholder={t('pm.nomenclatures.activities.search_placeholder', {
                defaultValue: 'Filter by code or name...',
              })}
              data-testid="activities-search-input"
            />
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-content-secondary">
            <input
              type="checkbox"
              checked={showInactive}
              onChange={(e) => setShowInactive(e.target.checked)}
              data-testid="activities-show-inactive"
              className="h-4 w-4 rounded border-border text-oe-blue focus:ring-oe-blue"
            />
            {t('pm.nomenclatures.activities.show_inactive', {
              defaultValue: 'Show inactive',
            })}
          </label>
        </div>

        {isPending ? (
          <SkeletonTable rows={6} columns={4} />
        ) : isError ? (
          <ErrorState
            title={t('pm.nomenclatures.common.load_error', {
              defaultValue: 'Could not load catalogue data.',
            })}
            onRetry={() => {
              void refetch();
            }}
          />
        ) : rows.length === 0 ? (
          <EmptyState
            icon={<ListTree size={28} strokeWidth={1.5} />}
            title={t('pm.nomenclatures.activities.empty_title', {
              defaultValue: 'No activities yet',
            })}
            description={t('pm.nomenclatures.activities.empty_desc', {
              defaultValue:
                'Create a root activity or paste a tab-separated list of codes to start the catalogue.',
            })}
          />
        ) : (
          <div className="overflow-x-auto rounded-xl border border-border-light">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="bg-surface-secondary text-xs text-content-secondary">
                <tr>
                  <th className="w-56 px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.activities.col_code', { defaultValue: 'Code' })}
                  </th>
                  <th className="px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.activities.col_name', { defaultValue: 'Name' })}
                  </th>
                  <th className="w-48 px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.activities.col_status', { defaultValue: 'Status' })}
                  </th>
                  {isAdmin && (
                    <th className="w-56 px-3 py-2.5 text-right font-medium">
                      {t('pm.nomenclatures.activities.col_actions', { defaultValue: 'Actions' })}
                    </th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {rows.map(({ node, hasChildren, isCollapsed }) => {
                  const { activity, depth, siblingIds, siblingIndex } = node;
                  const replacedText = formatReplacedBy(activity.replaced_by, byId);
                  return (
                    <tr
                      key={activity.id}
                      data-testid={`activity-row-${activity.code}`}
                      data-depth={depth}
                      className={
                        activity.is_active
                          ? 'bg-surface-elevated hover:bg-surface-secondary'
                          : 'bg-surface-secondary text-content-tertiary'
                      }
                    >
                      <td className="px-3 py-2.5">
                        <div
                          className="flex items-center gap-1.5"
                          style={{ paddingLeft: `${Math.min(depth, 6) * 20}px` }}
                        >
                          {hasChildren ? (
                            <button
                              type="button"
                              onClick={() => toggleCollapse(activity.id)}
                              aria-label={
                                isCollapsed
                                  ? t('pm.nomenclatures.activities.expand', {
                                      defaultValue: 'Expand group',
                                    })
                                  : t('pm.nomenclatures.activities.collapse', {
                                      defaultValue: 'Collapse group',
                                    })
                              }
                              className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-content-secondary hover:bg-surface-tertiary"
                            >
                              {isCollapsed ? (
                                <ChevronRight size={14} aria-hidden="true" />
                              ) : (
                                <ChevronDown size={14} aria-hidden="true" />
                              )}
                            </button>
                          ) : (
                            <span className="inline-block h-5 w-5 shrink-0" aria-hidden="true" />
                          )}
                          <span className="font-mono text-xs font-semibold">{activity.code}</span>
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="font-medium">{activity.name}</div>
                        {replacedText && (
                          <div
                            className="mt-0.5 text-xs text-content-secondary"
                            data-testid={`activity-replaced-by-${activity.code}`}
                          >
                            {t('pm.nomenclatures.activities.replaced_by', {
                              defaultValue: 'Replaced by: {{codes}}',
                              codes: replacedText,
                            })}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <Badge variant={activity.is_active ? 'success' : 'neutral'} size="sm" dot>
                          {activity.is_active
                            ? t('pm.nomenclatures.activities.status_active', {
                                defaultValue: 'Active',
                              })
                            : t('pm.nomenclatures.activities.status_inactive', {
                                defaultValue: 'Inactive',
                              })}
                        </Badge>
                      </td>
                      {isAdmin && (
                        <td className="px-3 py-2.5">
                          <div className="flex items-center justify-end gap-1">
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              disabled={siblingIndex === 0 || reorderMutation.isPending}
                              onClick={() => handleReorder(siblingIds, siblingIndex, 'up')}
                              aria-label={t('pm.nomenclatures.activities.move_up', {
                                defaultValue: 'Move up',
                              })}
                              title={t('pm.nomenclatures.activities.move_up', {
                                defaultValue: 'Move up',
                              })}
                              data-testid={`activity-up-${activity.code}`}
                              icon={<ArrowUp size={13} />}
                            />
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              disabled={
                                siblingIndex === siblingIds.length - 1 ||
                                reorderMutation.isPending
                              }
                              onClick={() => handleReorder(siblingIds, siblingIndex, 'down')}
                              aria-label={t('pm.nomenclatures.activities.move_down', {
                                defaultValue: 'Move down',
                              })}
                              title={t('pm.nomenclatures.activities.move_down', {
                                defaultValue: 'Move down',
                              })}
                              data-testid={`activity-down-${activity.code}`}
                              icon={<ArrowDown size={13} />}
                            />
                            {activity.is_active && (
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                onClick={() => openCreateModal(activity.id)}
                                aria-label={t('pm.nomenclatures.activities.add_child', {
                                  defaultValue: 'Add sub-activity',
                                })}
                                title={t('pm.nomenclatures.activities.add_child', {
                                  defaultValue: 'Add sub-activity',
                                })}
                                data-testid={`activity-add-child-${activity.code}`}
                                icon={<Plus size={13} />}
                              />
                            )}
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => openEditModal(activity)}
                              aria-label={t('pm.nomenclatures.activities.rename', {
                                defaultValue: 'Rename / Move',
                              })}
                              title={t('pm.nomenclatures.activities.rename', {
                                defaultValue: 'Rename / Move',
                              })}
                              data-testid={`activity-edit-${activity.code}`}
                              icon={<Pencil size={13} />}
                            />
                            {activity.is_active && (
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                onClick={() => openSplitModal(activity)}
                                aria-label={t('pm.nomenclatures.activities.split', {
                                  defaultValue: 'Split',
                                })}
                                title={t('pm.nomenclatures.activities.split', {
                                  defaultValue: 'Split',
                                })}
                                data-testid={`activity-split-${activity.code}`}
                                icon={<GitBranch size={13} />}
                              />
                            )}
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() =>
                                updateMutation.mutate({
                                  id: activity.id,
                                  body: { is_active: !activity.is_active },
                                })
                              }
                              aria-label={
                                activity.is_active
                                  ? t('pm.nomenclatures.activities.deactivate', {
                                      defaultValue: 'Deactivate',
                                    })
                                  : t('pm.nomenclatures.activities.reactivate', {
                                      defaultValue: 'Reactivate',
                                    })
                              }
                              title={
                                activity.is_active
                                  ? t('pm.nomenclatures.activities.deactivate', {
                                      defaultValue: 'Deactivate',
                                    })
                                  : t('pm.nomenclatures.activities.reactivate', {
                                      defaultValue: 'Reactivate',
                                    })
                              }
                              data-testid={`activity-toggle-${activity.code}`}
                              icon={
                                activity.is_active ? <Power size={13} /> : <RotateCcw size={13} />
                              }
                            />
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>

      {/* Create / Rename / Move modal */}
      {editModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          data-testid="activity-edit-modal"
        >
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setEditModalOpen(false)}
            aria-hidden="true"
          />
          <div
            ref={editDialogRef}
            role="dialog"
            aria-modal="true"
            aria-label={
              editingActivity
                ? t('pm.nomenclatures.activities.edit_title', {
                    defaultValue: 'Rename or move activity',
                  })
                : t('pm.nomenclatures.activities.create_title', {
                    defaultValue: 'Create activity',
                  })
            }
            className="relative z-10 w-full max-w-md rounded-2xl border border-border-light bg-surface-elevated p-6 shadow-xl"
          >
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-base font-semibold text-content-primary">
                {editingActivity
                  ? t('pm.nomenclatures.activities.edit_title', {
                      defaultValue: 'Rename or move activity',
                    })
                  : t('pm.nomenclatures.activities.create_title', {
                      defaultValue: 'Create activity',
                    })}
              </h3>
              <button
                type="button"
                onClick={() => setEditModalOpen(false)}
                aria-label={t('pm.nomenclatures.common.close', { defaultValue: 'Close' })}
                className="rounded-lg p-1 text-content-secondary hover:bg-surface-secondary"
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            {editingActivity && (
              <p className="mb-4 rounded-lg border border-border-light bg-surface-secondary px-3 py-2 text-xs text-content-secondary">
                {t('pm.nomenclatures.activities.edit_id_note', {
                  defaultValue:
                    'Existing budget lines, contracts and rates keep pointing to this activity ID and automatically display the updated code and name.',
                })}
              </p>
            )}

            <form onSubmit={handleEditSubmit} className="space-y-4">
              <Input
                id="pm-activity-code"
                label={t('pm.nomenclatures.activities.field_code', { defaultValue: 'Code' })}
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
                required
              />
              <Input
                id="pm-activity-name"
                label={t('pm.nomenclatures.activities.field_name', { defaultValue: 'Name' })}
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                required
              />
              <div className="flex flex-col gap-1.5">
                <label
                  htmlFor="pm-activity-parent"
                  className="text-sm font-medium text-content-primary"
                >
                  {t('pm.nomenclatures.activities.field_parent', {
                    defaultValue: 'Parent activity',
                  })}
                </label>
                <select
                  id="pm-activity-parent"
                  value={form.parent_id}
                  onChange={(e) => setForm((f) => ({ ...f, parent_id: e.target.value }))}
                  className="h-9 w-full rounded-lg border border-border bg-surface-primary px-3 text-sm text-content-primary focus:border-oe-blue focus:outline-none focus:ring-2 focus:ring-oe-blue/30"
                >
                  <option value="">
                    {t('pm.nomenclatures.activities.root_parent', {
                      defaultValue: 'Top level (no parent)',
                    })}
                  </option>
                  {parentChoices.map((parent) => (
                    <option key={parent.id} value={parent.id}>
                      {parent.code} - {parent.name}
                    </option>
                  ))}
                </select>
              </div>

              {formError && (
                <div
                  role="alert"
                  className="rounded-lg border border-semantic-error bg-semantic-error-bg px-3 py-2 text-xs text-semantic-error"
                >
                  {formError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <Button type="button" variant="secondary" onClick={() => setEditModalOpen(false)}>
                  {t('pm.nomenclatures.common.cancel', { defaultValue: 'Cancel' })}
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  loading={createMutation.isPending || updateMutation.isPending}
                  data-testid="activity-save-btn"
                >
                  {t('pm.nomenclatures.common.save', { defaultValue: 'Save' })}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Split activity modal */}
      {splitTargetActivity && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          data-testid="activity-split-modal"
        >
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setSplitTargetActivity(null)}
            aria-hidden="true"
          />
          <div
            ref={splitDialogRef}
            role="dialog"
            aria-modal="true"
            aria-label={t('pm.nomenclatures.activities.split_title', {
              defaultValue: 'Split activity',
            })}
            className="relative z-10 w-full max-w-lg rounded-2xl border border-border-light bg-surface-elevated p-6 shadow-xl"
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="flex items-center gap-2 text-base font-semibold text-content-primary">
                <GitBranch size={16} className="text-oe-blue" aria-hidden="true" />
                {t('pm.nomenclatures.activities.split_title', { defaultValue: 'Split activity' })}
              </h3>
              <button
                type="button"
                onClick={() => setSplitTargetActivity(null)}
                aria-label={t('pm.nomenclatures.common.close', { defaultValue: 'Close' })}
                className="rounded-lg p-1 text-content-secondary hover:bg-surface-secondary"
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <p className="mb-4 text-xs text-content-secondary">
              {t('pm.nomenclatures.activities.split_desc', {
                defaultValue:
                  'Deactivates {{code}} ({{name}}) and creates the replacement codes below. Existing records stay linked to the original code.',
                code: splitTargetActivity.code,
                name: splitTargetActivity.name,
              })}
            </p>

            <form onSubmit={handleSplitSubmit} className="space-y-3">
              {splitDrafts.map((draft, idx) => (
                <div key={idx} className="grid grid-cols-[120px_1fr_auto] items-end gap-2">
                  <Input
                    id={`split-code-${idx}`}
                    label={
                      idx === 0
                        ? t('pm.nomenclatures.activities.field_code', { defaultValue: 'Code' })
                        : undefined
                    }
                    aria-label={t('pm.nomenclatures.paste.edit_code_label', {
                      defaultValue: 'Code for row {{row}}',
                      row: idx + 1,
                    })}
                    value={draft.code}
                    onChange={(e) =>
                      setSplitDrafts((prev) =>
                        prev.map((d, i) => (i === idx ? { ...d, code: e.target.value } : d)),
                      )
                    }
                    required
                  />
                  <Input
                    id={`split-name-${idx}`}
                    label={
                      idx === 0
                        ? t('pm.nomenclatures.activities.field_name', { defaultValue: 'Name' })
                        : undefined
                    }
                    aria-label={t('pm.nomenclatures.paste.edit_name_label', {
                      defaultValue: 'Name for row {{row}}',
                      row: idx + 1,
                    })}
                    value={draft.name}
                    onChange={(e) =>
                      setSplitDrafts((prev) =>
                        prev.map((d, i) => (i === idx ? { ...d, name: e.target.value } : d)),
                      )
                    }
                    required
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={splitDrafts.length <= 2}
                    onClick={() =>
                      setSplitDrafts((prev) => prev.filter((_item, i) => i !== idx))
                    }
                    aria-label={t('pm.nomenclatures.activities.split_remove_target', {
                      defaultValue: 'Remove replacement',
                    })}
                    icon={<Trash2 size={14} />}
                  />
                </div>
              ))}

              <div>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  icon={<Plus size={13} />}
                  onClick={() =>
                    setSplitDrafts((prev) => [
                      ...prev,
                      {
                        code: `${splitTargetActivity.code}.${prev.length + 1}`,
                        name: '',
                      },
                    ])
                  }
                >
                  {t('pm.nomenclatures.activities.split_add_target', {
                    defaultValue: 'Add replacement',
                  })}
                </Button>
              </div>

              {splitError && (
                <div
                  role="alert"
                  className="rounded-lg border border-semantic-error bg-semantic-error-bg px-3 py-2 text-xs text-semantic-error"
                >
                  {splitError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setSplitTargetActivity(null)}
                >
                  {t('pm.nomenclatures.common.cancel', { defaultValue: 'Cancel' })}
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  loading={splitMutation.isPending}
                  data-testid="activity-split-confirm-btn"
                >
                  {t('pm.nomenclatures.activities.split_confirm', {
                    defaultValue: 'Split activity',
                  })}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ActivityPasteModal open={pasteOpen} onClose={() => setPasteOpen(false)} />
    </Card>
  );
}
