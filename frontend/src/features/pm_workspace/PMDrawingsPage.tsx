// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Drawings & models (Чертежи и модели) tabbed screen.
 * Renders the existing BIM, DWG, PDF takeoff and drawing sheets pages directly.
 */

import { lazy, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { Box, FileText, PencilRuler, Ruler } from 'lucide-react';
import { PMTabbedPage, type PMTabSpec } from './PMTabbedPage';
import { DEFAULT_DRAWINGS_TAB } from './pmTabs';

const BIMPage = lazy(() =>
  import('@/features/bim/BIMPage').then((m) => ({ default: m.BIMPage })),
);
const DwgTakeoffPage = lazy(() =>
  import('@/features/dwg-takeoff/DwgTakeoffPage').then((m) => ({ default: m.DwgTakeoffPage })),
);
const TakeoffPage = lazy(() =>
  import('@/features/takeoff/TakeoffPage').then((m) => ({ default: m.TakeoffPage })),
);
const SheetsIndexPage = lazy(() =>
  import('@/features/file-manager/SheetsIndexPage').then((m) => ({ default: m.SheetsIndexPage })),
);

export interface PMDrawingsPageProps {
  queryParam?: string;
  embedded?: boolean;
}

export function PMDrawingsPage({ queryParam = 'tab', embedded = false }: PMDrawingsPageProps = {}) {
  const { t } = useTranslation();

  const tabs = useMemo<readonly PMTabSpec[]>(
    () => [
      {
        id: 'bim',
        labelKey: 'pm.tabs.bim',
        defaultLabel: 'BIM viewer',
        icon: Box,
        render: () => <BIMPage />,
      },
      {
        id: 'dwg',
        labelKey: 'pm.tabs.dwg',
        defaultLabel: 'DWG',
        icon: PencilRuler,
        render: () => <DwgTakeoffPage />,
      },
      {
        id: 'pdf',
        labelKey: 'pm.tabs.pdf',
        defaultLabel: 'PDF measurements',
        icon: Ruler,
        render: () => <TakeoffPage />,
      },
      {
        id: 'sheets',
        labelKey: 'pm.tabs.sheets',
        defaultLabel: 'Drawing sheets',
        icon: FileText,
        render: () => <SheetsIndexPage />,
      },
    ],
    [],
  );

  return (
    <PMTabbedPage
      tabs={tabs}
      defaultTab={DEFAULT_DRAWINGS_TAB}
      queryParam={queryParam}
      testId="pm-drawings-page"
      heading={
        !embedded ? (
          <h1 className="sr-only">{t('pm.nav.drawings', { defaultValue: 'Drawings & models' })}</h1>
        ) : undefined
      }
    />
  );
}
