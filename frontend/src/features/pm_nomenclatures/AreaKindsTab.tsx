// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Firm-wide area kinds catalogue tab (T04b).
 *
 * All signed-in users may view; only administrators can create, rename,
 * reorder, or deactivate/reactivate area kinds.
 */

import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowDown,
  ArrowUp,
  Pencil,
  Plus,
  Power,
  RotateCcw,
  Ruler,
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
  createAreaKind,
  listAreaKinds,
  PM_AREA_KINDS_QUERY_KEY,
  reorderAreaKinds,
  updateAreaKind,
  type PMAreaKind,
} from './api';
import { swapAdjacentIds } from './tree';

export interface AreaKindsTabProps {
  isAdmin: boolean;
}

interface AreaKindFormState {
  code: string;
  name: string;
  name_en: string;
  is_default_rzp: boolean;
}

const EMPTY_FORM: AreaKindFormState = {
  code: '',
  name: '',
  name_en: '',
  is_default_rzp: false,
};

export function AreaKindsTab({ isAdmin }: AreaKindsTabProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const addToast = useToastStore((s) => s.addToast);

  const [showInactive, setShowInactive] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<PMAreaKind | null>(null);
  const [form, setForm] = useState<AreaKindFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const modalRef = useRef<HTMLDivElement>(null);

  useFocusTrap(modalRef, modalOpen);

  useEffect(() => {
    if (!modalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setModalOpen(false);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [modalOpen]);

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: [...PM_AREA_KINDS_QUERY_KEY, showInactive],
    queryFn: () => listAreaKinds(!showInactive),
  });

  const sortedItems = useMemo(() => {
    const items = data?.items ?? [];
    return [...items].sort((a, b) => {
      if (a.sort_order !== b.sort_order) return a.sort_order - b.sort_order;
      return a.code.localeCompare(b.code);
    });
  }, [data]);

  const orderedIds = useMemo(() => sortedItems.map((item) => item.id), [sortedItems]);

  const createMutation = useMutation({
    mutationFn: (body: Parameters<typeof createAreaKind>[0]) => createAreaKind(body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PM_AREA_KINDS_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.area_kinds.created_toast', {
          defaultValue: 'Area kind created',
        }),
      });
      setModalOpen(false);
    },
    onError: (err: unknown) => {
      setFormError(getErrorMessage(err));
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof updateAreaKind>[1] }) =>
      updateAreaKind(id, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PM_AREA_KINDS_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.area_kinds.updated_toast', {
          defaultValue: 'Area kind updated',
        }),
      });
      setModalOpen(false);
    },
    onError: (err: unknown) => {
      const msg = getErrorMessage(err);
      setFormError(msg);
      addToast({ type: 'error', title: msg });
    },
  });

  const reorderMutation = useMutation({
    mutationFn: (ids: string[]) => reorderAreaKinds(ids),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PM_AREA_KINDS_QUERY_KEY });
      addToast({
        type: 'success',
        title: t('pm.nomenclatures.area_kinds.reordered_toast', {
          defaultValue: 'Area kinds order saved',
        }),
      });
    },
    onError: (err: unknown) => {
      addToast({ type: 'error', title: getErrorMessage(err) });
    },
  });

  const openCreate = () => {
    setEditing(null);
    setForm(EMPTY_FORM);
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (kind: PMAreaKind) => {
    setEditing(kind);
    setForm({
      code: kind.code,
      name: kind.name,
      name_en: kind.name_en ?? '',
      is_default_rzp: kind.is_default_rzp,
    });
    setFormError(null);
    setModalOpen(true);
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const trimmedCode = form.code.trim();
    const trimmedName = form.name.trim();
    const trimmedEn = form.name_en.trim();
    if (!trimmedCode || !trimmedName) return;

    if (editing) {
      updateMutation.mutate({
        id: editing.id,
        body: {
          code: trimmedCode,
          name: trimmedName,
          name_en: trimmedEn || null,
          is_default_rzp: form.is_default_rzp,
        },
      });
    } else {
      createMutation.mutate({
        code: trimmedCode,
        name: trimmedName,
        name_en: trimmedEn || null,
        is_default_rzp: form.is_default_rzp,
        sort_order: sortedItems.length,
      });
    }
  };

  const handleMove = (index: number, direction: 'up' | 'down') => {
    const nextOrder = swapAdjacentIds(orderedIds, index, direction);
    if (!nextOrder) return;
    reorderMutation.mutate(nextOrder);
  };

  return (
    <Card data-testid="pm-area-kinds-tab">
      <CardHeader
        title={t('pm.nomenclatures.area_kinds.title', { defaultValue: 'Area kinds' })}
        subtitle={t('pm.nomenclatures.area_kinds.subtitle', {
          defaultValue:
            'Standard floor and parcel areas used for project benchmarks and cost-per-square-meter rates.',
        })}
        action={
          isAdmin ? (
            <Button
              type="button"
              size="sm"
              icon={<Plus size={14} />}
              onClick={openCreate}
              data-testid="area-kind-add-btn"
            >
              {t('pm.nomenclatures.area_kinds.add', { defaultValue: 'New area kind' })}
            </Button>
          ) : undefined
        }
      />

      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="inline-flex items-center gap-2 text-xs text-content-secondary">
            <input
              type="checkbox"
              checked={showInactive}
              onChange={(e) => setShowInactive(e.target.checked)}
              data-testid="area-kinds-show-inactive"
              className="h-4 w-4 rounded border-border text-oe-blue focus:ring-oe-blue"
            />
            {t('pm.nomenclatures.area_kinds.show_inactive', {
              defaultValue: 'Show inactive',
            })}
          </label>
        </div>

        {isPending ? (
          <SkeletonTable rows={6} columns={5} />
        ) : isError ? (
          <ErrorState
            title={t('pm.nomenclatures.common.load_error', {
              defaultValue: 'Could not load catalogue data.',
            })}
            onRetry={() => {
              void refetch();
            }}
          />
        ) : sortedItems.length === 0 ? (
          <EmptyState
            icon={<Ruler size={28} strokeWidth={1.5} />}
            title={t('pm.nomenclatures.area_kinds.empty_title', {
              defaultValue: 'No area kinds',
            })}
            description={t('pm.nomenclatures.area_kinds.empty_desc', {
              defaultValue: 'Add an area kind to categorize project floor and parcel areas.',
            })}
          />
        ) : (
          <div className="overflow-x-auto rounded-xl border border-border-light">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="bg-surface-secondary text-xs text-content-secondary">
                <tr>
                  <th className="px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.area_kinds.col_code', { defaultValue: 'Code' })}
                  </th>
                  <th className="px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.area_kinds.col_name_bg', {
                      defaultValue: 'Name in Bulgarian',
                    })}
                  </th>
                  <th className="px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.area_kinds.col_name_en', {
                      defaultValue: 'Name in English',
                    })}
                  </th>
                  <th className="px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.area_kinds.col_default_rzp', {
                      defaultValue: 'Default GFA',
                    })}
                  </th>
                  <th className="px-3 py-2.5 font-medium">
                    {t('pm.nomenclatures.area_kinds.col_status', { defaultValue: 'Status' })}
                  </th>
                  {isAdmin && (
                    <th className="px-3 py-2.5 text-right font-medium">
                      {t('pm.nomenclatures.area_kinds.col_actions', { defaultValue: 'Actions' })}
                    </th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {sortedItems.map((kind, index) => (
                  <tr
                    key={kind.id}
                    data-testid={`area-kind-row-${kind.code}`}
                    className={
                      kind.is_active
                        ? 'bg-surface-elevated hover:bg-surface-secondary'
                        : 'bg-surface-secondary text-content-tertiary'
                    }
                  >
                    <td className="px-3 py-2.5 font-mono text-xs font-medium">{kind.code}</td>
                    <td className="px-3 py-2.5 font-medium">{kind.name}</td>
                    <td className="px-3 py-2.5 text-content-secondary">{kind.name_en ?? '-'}</td>
                    <td className="px-3 py-2.5">
                      {kind.is_default_rzp && (
                        <Badge variant="blue" size="sm">
                          {t('pm.nomenclatures.area_kinds.default_rzp_badge', {
                            defaultValue: 'Default GFA',
                          })}
                        </Badge>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge variant={kind.is_active ? 'success' : 'neutral'} size="sm" dot>
                        {kind.is_active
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
                            disabled={index === 0 || reorderMutation.isPending}
                            onClick={() => handleMove(index, 'up')}
                            aria-label={t('pm.nomenclatures.activities.move_up', {
                              defaultValue: 'Move up',
                            })}
                            title={t('pm.nomenclatures.activities.move_up', {
                              defaultValue: 'Move up',
                            })}
                            data-testid={`area-kind-up-${kind.code}`}
                            icon={<ArrowUp size={13} />}
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            disabled={
                              index === sortedItems.length - 1 || reorderMutation.isPending
                            }
                            onClick={() => handleMove(index, 'down')}
                            aria-label={t('pm.nomenclatures.activities.move_down', {
                              defaultValue: 'Move down',
                            })}
                            title={t('pm.nomenclatures.activities.move_down', {
                              defaultValue: 'Move down',
                            })}
                            data-testid={`area-kind-down-${kind.code}`}
                            icon={<ArrowDown size={13} />}
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            onClick={() => openEdit(kind)}
                            aria-label={t('pm.nomenclatures.area_kinds.edit', {
                              defaultValue: 'Edit',
                            })}
                            title={t('pm.nomenclatures.area_kinds.edit', {
                              defaultValue: 'Edit',
                            })}
                            data-testid={`area-kind-edit-${kind.code}`}
                            icon={<Pencil size={13} />}
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            onClick={() =>
                              updateMutation.mutate({
                                id: kind.id,
                                body: { is_active: !kind.is_active },
                              })
                            }
                            aria-label={
                              kind.is_active
                                ? t('pm.nomenclatures.activities.deactivate', {
                                    defaultValue: 'Deactivate',
                                  })
                                : t('pm.nomenclatures.activities.reactivate', {
                                    defaultValue: 'Reactivate',
                                  })
                            }
                            title={
                              kind.is_active
                                ? t('pm.nomenclatures.activities.deactivate', {
                                    defaultValue: 'Deactivate',
                                  })
                                : t('pm.nomenclatures.activities.reactivate', {
                                    defaultValue: 'Reactivate',
                                  })
                            }
                            data-testid={`area-kind-toggle-${kind.code}`}
                            icon={kind.is_active ? <Power size={13} /> : <RotateCcw size={13} />}
                          />
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>

      {modalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          data-testid="area-kind-modal"
        >
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setModalOpen(false)}
            aria-hidden="true"
          />
          <div
            ref={modalRef}
            role="dialog"
            aria-modal="true"
            aria-label={
              editing
                ? t('pm.nomenclatures.area_kinds.edit_title', {
                    defaultValue: 'Edit area kind',
                  })
                : t('pm.nomenclatures.area_kinds.create_title', {
                    defaultValue: 'Create area kind',
                  })
            }
            className="relative z-10 w-full max-w-md rounded-2xl border border-border-light bg-surface-elevated p-6 shadow-xl"
          >
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-base font-semibold text-content-primary">
                {editing
                  ? t('pm.nomenclatures.area_kinds.edit_title', {
                      defaultValue: 'Edit area kind',
                    })
                  : t('pm.nomenclatures.area_kinds.create_title', {
                      defaultValue: 'Create area kind',
                    })}
              </h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                aria-label={t('pm.nomenclatures.common.close', { defaultValue: 'Close' })}
                className="rounded-lg p-1 text-content-secondary hover:bg-surface-secondary"
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
              <Input
                id="pm-area-kind-code"
                label={t('pm.nomenclatures.area_kinds.field_code', { defaultValue: 'Code' })}
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
                required
              />
              <Input
                id="pm-area-kind-name"
                label={t('pm.nomenclatures.area_kinds.field_name', {
                  defaultValue: 'Name (Bulgarian)',
                })}
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                required
              />
              <Input
                id="pm-area-kind-name-en"
                label={t('pm.nomenclatures.area_kinds.field_name_en', {
                  defaultValue: 'Name (English, optional)',
                })}
                value={form.name_en}
                onChange={(e) => setForm((f) => ({ ...f, name_en: e.target.value }))}
              />
              <label className="inline-flex items-center gap-2 text-sm text-content-primary">
                <input
                  type="checkbox"
                  checked={form.is_default_rzp}
                  onChange={(e) => setForm((f) => ({ ...f, is_default_rzp: e.target.checked }))}
                  className="h-4 w-4 rounded border-border text-oe-blue focus:ring-oe-blue"
                />
                {t('pm.nomenclatures.area_kinds.field_default_rzp', {
                  defaultValue: 'Include in default total GFA',
                })}
              </label>

              {formError && (
                <div
                  role="alert"
                  className="rounded-lg border border-semantic-error bg-semantic-error-bg px-3 py-2 text-xs text-semantic-error"
                >
                  {formError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <Button type="button" variant="secondary" onClick={() => setModalOpen(false)}>
                  {t('pm.nomenclatures.common.cancel', { defaultValue: 'Cancel' })}
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  loading={createMutation.isPending || updateMutation.isPending}
                  data-testid="area-kind-save-btn"
                >
                  {t('pm.nomenclatures.common.save', { defaultValue: 'Save' })}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </Card>
  );
}
