// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Placeholder page for PM Control Budget (Бюджет).
 * Filled in T06a, T06b and T07.
 */

import { useTranslation } from 'react-i18next';
import { PiggyBank } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export interface PMBudgetPageProps {
  projectId?: string;
  embedded?: boolean;
}

export function PMBudgetPage({ embedded = false }: PMBudgetPageProps = {}) {
  const { t } = useTranslation();

  return (
    <div className="space-y-4 animate-fade-in" data-testid="pm-budget-page">
      {!embedded && (
        <PageHeader srTitle={t('pm.nav.budget', { defaultValue: 'Budget' })} />
      )}
      <EmptyState
        icon={<PiggyBank size={28} strokeWidth={1.5} />}
        title={t('pm.nav.budget', { defaultValue: 'Budget' })}
        description={t('pm.placeholder.budget_desc', {
          defaultValue: 'Project budget by activity code, monthly cash flow, rate reuse and comparisons will appear here.',
        })}
      />
    </div>
  );
}
