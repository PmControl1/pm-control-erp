// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Photos & diary (Снимки и дневник) tabbed screen.
 * Renders the existing Photo Gallery and Daily Diary pages directly.
 */

import { lazy, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { BookOpen, Camera } from 'lucide-react';
import { PMTabbedPage, type PMTabSpec } from './PMTabbedPage';
import { DEFAULT_SITE_DIARY_TAB } from './pmTabs';

const PhotoGalleryPage = lazy(() =>
  import('@/features/documents/PhotoGalleryPage').then((m) => ({ default: m.PhotoGalleryPage })),
);
const DailyDiaryPage = lazy(() =>
  import('@/features/daily-diary').then((m) => ({ default: m.DailyDiaryPage })),
);

export interface PMSiteDiaryPageProps {
  queryParam?: string;
  embedded?: boolean;
}

export function PMSiteDiaryPage({
  queryParam = 'tab',
  embedded = false,
}: PMSiteDiaryPageProps = {}) {
  const { t } = useTranslation();

  const tabs = useMemo<readonly PMTabSpec[]>(
    () => [
      {
        id: 'photos',
        labelKey: 'pm.tabs.photos',
        defaultLabel: 'Photos',
        icon: Camera,
        render: () => <PhotoGalleryPage />,
      },
      {
        id: 'diary',
        labelKey: 'pm.tabs.diary',
        defaultLabel: 'Site diary',
        icon: BookOpen,
        render: () => <DailyDiaryPage />,
      },
    ],
    [],
  );

  return (
    <PMTabbedPage
      tabs={tabs}
      defaultTab={DEFAULT_SITE_DIARY_TAB}
      queryParam={queryParam}
      testId="pm-site-diary-page"
      heading={
        !embedded ? (
          <h1 className="sr-only">{t('pm.nav.site_diary', { defaultValue: 'Photos & diary' })}</h1>
        ) : undefined
      }
    />
  );
}
