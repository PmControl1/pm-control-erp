// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * PM Control Nomenclatures (Номенклатури) settings page (T04b).
 *
 * Houses the firm-wide activity catalogue and area kinds. Lives in Settings
 * (`/settings?tab=nomenclatures` and `/settings/nomenclatures`), never in the
 * 13-item PM Control sidebar. All signed-in users can read; only administrators
 * can edit.
 */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ListTree, Lock, Ruler } from 'lucide-react';
import { Breadcrumb, PageHeader, TabBar, tabIds } from '@/shared/ui';
import { useAuthStore } from '@/stores/useAuthStore';
import { ActivitiesTab } from './ActivitiesTab';
import { AreaKindsTab } from './AreaKindsTab';

export type NomenclatureSection = 'activities' | 'area-kinds';

export interface PMNomenclaturesPageProps {
  embedded?: boolean;
  initialSection?: NomenclatureSection;
}

const SECTION_IDS = tabIds('pm-nomenclatures');

export function PMNomenclaturesPage({
  embedded = false,
  initialSection = 'activities',
}: PMNomenclaturesPageProps = {}) {
  const { t } = useTranslation();
  const userRole = useAuthStore((s) => s.userRole);
  const isAdmin = userRole === 'admin';
  const [section, setSection] = useState<NomenclatureSection>(initialSection);

  const tabs = [
    {
      id: 'activities' as const,
      label: t('pm.nomenclatures.tab_activities', { defaultValue: 'Activities' }),
      icon: <ListTree size={14} aria-hidden="true" />,
    },
    {
      id: 'area-kinds' as const,
      label: t('pm.nomenclatures.tab_area_kinds', { defaultValue: 'Area kinds' }),
      icon: <Ruler size={14} aria-hidden="true" />,
    },
  ];

  return (
    <div
      className={embedded ? 'lg:col-span-2 space-y-4' : 'space-y-5 animate-fade-in'}
      data-testid="pm-nomenclatures-page"
    >
      {!embedded && (
        <>
          <Breadcrumb
            items={[
              { label: t('nav.settings', { defaultValue: 'Settings' }), to: '/settings' },
              { label: t('pm.nomenclatures.title', { defaultValue: 'Nomenclatures' }) },
            ]}
          />
          <PageHeader
            srTitle={t('pm.nomenclatures.title', { defaultValue: 'Nomenclatures' })}
            subtitle={t('pm.nomenclatures.subtitle', {
              defaultValue:
                'Manage firm-wide activity codes and area kinds used across all projects.',
            })}
          />
        </>
      )}

      {!isAdmin && (
        <div
          className="flex items-center gap-2.5 rounded-xl border border-border-light bg-surface-secondary px-4 py-3 text-xs text-content-secondary"
          data-testid="pm-nomenclatures-readonly-banner"
        >
          <Lock size={14} className="shrink-0 text-content-tertiary" aria-hidden="true" />
          <span>
            {t('pm.nomenclatures.readonly_banner', {
              defaultValue: 'View only. Only administrators can edit the firm catalogues.',
            })}
          </span>
        </div>
      )}

      <TabBar
        idPrefix="pm-nomenclatures"
        ariaLabel={t('pm.nomenclatures.tabs_label', {
          defaultValue: 'Nomenclature catalogues',
        })}
        tabs={tabs}
        activeId={section}
        onChange={setSection}
      />

      <div
        role="tabpanel"
        id={SECTION_IDS.panelId(section)}
        aria-labelledby={SECTION_IDS.tabId(section)}
      >
        {section === 'activities' ? (
          <ActivitiesTab isAdmin={isAdmin} />
        ) : (
          <AreaKindsTab isAdmin={isAdmin} />
        )}
      </div>
    </div>
  );
}
