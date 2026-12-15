// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Supervision (Надзор) tabbed screen.
 * Renders the existing Issues Hub, Inspections, Punch list, NCR and Site Supervision pages directly.
 */

import { lazy, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertOctagon, ClipboardCheck, HardHat, Inbox, ListChecks } from 'lucide-react';
import { PMTabbedPage, type PMTabSpec } from './PMTabbedPage';
import { DEFAULT_SUPERVISION_TAB } from './pmTabs';

const IssuesHubPage = lazy(() =>
  import('@/features/issues/IssuesHubPage').then((m) => ({ default: m.IssuesHubPage })),
);
const InspectionsPage = lazy(() =>
  import('@/features/inspections/InspectionsPage').then((m) => ({ default: m.InspectionsPage })),
);
const PunchListPage = lazy(() =>
  import('@/features/punchlist/PunchListPage').then((m) => ({ default: m.PunchListPage })),
);
const NCRPage = lazy(() =>
  import('@/features/ncr/NCRPage').then((m) => ({ default: m.NCRPage })),
);
const SiteSupervisionPage = lazy(() =>
  import('@/features/site-supervision/SiteSupervisionPage').then((m) => ({
    default: m.SiteSupervisionPage,
  })),
);

export interface PMSupervisionPageProps {
  queryParam?: string;
  embedded?: boolean;
}

export function PMSupervisionPage({
  queryParam = 'tab',
  embedded = false,
}: PMSupervisionPageProps = {}) {
  const { t } = useTranslation();

  const tabs = useMemo<readonly PMTabSpec[]>(
    () => [
      {
        id: 'all',
        labelKey: 'pm.tabs.all_open',
        defaultLabel: 'All open items',
        icon: Inbox,
        render: () => <IssuesHubPage />,
      },
      {
        id: 'inspections',
        labelKey: 'pm.tabs.inspections',
        defaultLabel: 'Inspections',
        icon: ClipboardCheck,
        render: () => <InspectionsPage />,
      },
      {
        id: 'punchlist',
        labelKey: 'pm.tabs.punchlist',
        defaultLabel: 'Punch list',
        icon: ListChecks,
        render: () => <PunchListPage />,
      },
      {
        id: 'ncr',
        labelKey: 'pm.tabs.ncr',
        defaultLabel: 'NCR',
        icon: AlertOctagon,
        render: () => <NCRPage />,
      },
      {
        id: 'visits',
        labelKey: 'pm.tabs.visits',
        defaultLabel: 'Supervision visits',
        icon: HardHat,
        render: () => <SiteSupervisionPage />,
      },
    ],
    [],
  );

  return (
    <PMTabbedPage
      tabs={tabs}
      defaultTab={DEFAULT_SUPERVISION_TAB}
      queryParam={queryParam}
      testId="pm-supervision-page"
      heading={
        !embedded ? (
          <h1 className="sr-only">{t('pm.nav.supervision', { defaultValue: 'Supervision' })}</h1>
        ) : undefined
      }
    />
  );
}
