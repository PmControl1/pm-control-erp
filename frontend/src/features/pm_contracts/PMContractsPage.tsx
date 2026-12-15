// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Placeholder page for PM Control Contracts & Payments (Договори и плащания).
 * Filled in T06b.
 */

import { useTranslation } from 'react-i18next';
import { FileSignature } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export interface PMContractsPageProps {
  projectId?: string;
  embedded?: boolean;
}

export function PMContractsPage({ embedded = false }: PMContractsPageProps = {}) {
  const { t } = useTranslation();

  return (
    <div className="space-y-4 animate-fade-in" data-testid="pm-contracts-page">
      {!embedded && (
        <PageHeader srTitle={t('pm.nav.contracts', { defaultValue: 'Contracts & payments' })} />
      )}
      <EmptyState
        icon={<FileSignature size={28} strokeWidth={1.5} />}
        title={t('pm.nav.contracts', { defaultValue: 'Contracts & payments' })}
        description={t('pm.placeholder.contracts_desc', {
          defaultValue: 'Contracts, variations, acts, invoices and payments will appear here.',
        })}
      />
    </div>
  );
}
