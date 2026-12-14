// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Placeholder page for PM Control Search (Търсене).
 * Replaced with unified document search and grounded Q&A in T14a and T20.
 */

import { useTranslation } from 'react-i18next';
import { Search } from 'lucide-react';
import { EmptyState, PageHeader } from '@/shared/ui';

export interface PMSearchPageProps {
  projectId?: string;
  embedded?: boolean;
}

export function PMSearchPage({ embedded = false }: PMSearchPageProps = {}) {
  const { t } = useTranslation();

  return (
    <div className="space-y-4 animate-fade-in" data-testid="pm-search-page">
      {!embedded && (
        <PageHeader srTitle={t('pm.nav.search', { defaultValue: 'Search' })} />
      )}
      <EmptyState
        icon={<Search size={28} strokeWidth={1.5} />}
        title={t('pm.nav.search', { defaultValue: 'Search' })}
        description={t('pm.placeholder.search_desc', {
          defaultValue: 'Unified document search and grounded answers with source pages will appear here.',
        })}
      />
    </div>
  );
}
