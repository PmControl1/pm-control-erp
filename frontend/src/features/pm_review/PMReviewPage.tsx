// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Placeholder page for PM Control To Check / Review queue (За проверка).
 * Filled in T19.
 */

import { useTranslation } from 'react-i18next';
import { CheckCircle2 } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export interface PMReviewPageProps {
  projectId?: string;
  embedded?: boolean;
}

export function PMReviewPage({ embedded = false }: PMReviewPageProps = {}) {
  const { t } = useTranslation();

  return (
    <div className="space-y-4 animate-fade-in" data-testid="pm-review-page">
      {!embedded && (
        <PageHeader srTitle={t('pm.nav.review', { defaultValue: 'To check' })} />
      )}
      <EmptyState
        icon={<CheckCircle2 size={28} strokeWidth={1.5} />}
        title={t('pm.nav.review', { defaultValue: 'To check' })}
        description={t('pm.placeholder.review_desc', {
          defaultValue: 'Only items that the system could not file or verify with confidence will appear here.',
        })}
      />
    </div>
  );
}
