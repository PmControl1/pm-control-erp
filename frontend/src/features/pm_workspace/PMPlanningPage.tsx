// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Schedule (График) tabbed screen.
 * Renders the existing Schedule, Tasks and Deadlines pages directly.
 */

import { lazy, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { AlarmClock, CalendarDays, ClipboardList } from 'lucide-react';
import { PMTabbedPage, type PMTabSpec } from './PMTabbedPage';
import { DEFAULT_PLANNING_TAB } from './pmTabs';

const SchedulePage = lazy(() =>
  import('@/features/schedule/SchedulePage').then((m) => ({ default: m.SchedulePage })),
);
const TasksPage = lazy(() =>
  import('@/features/tasks/TasksPage').then((m) => ({ default: m.TasksPage })),
);
const DeadlinesPage = lazy(() =>
  import('@/features/deadlines/DeadlinesPage').then((m) => ({ default: m.DeadlinesPage })),
);

export interface PMPlanningPageProps {
  queryParam?: string;
  embedded?: boolean;
}

export function PMPlanningPage({ queryParam = 'tab', embedded = false }: PMPlanningPageProps = {}) {
  const { t } = useTranslation();

  const tabs = useMemo<readonly PMTabSpec[]>(
    () => [
      {
        id: 'schedule',
        labelKey: 'pm.tabs.schedule',
        defaultLabel: 'Schedule',
        icon: CalendarDays,
        render: () => <SchedulePage />,
      },
      {
        id: 'tasks',
        labelKey: 'pm.tabs.tasks',
        defaultLabel: 'Tasks',
        icon: ClipboardList,
        render: () => <TasksPage />,
      },
      {
        id: 'deadlines',
        labelKey: 'pm.tabs.deadlines',
        defaultLabel: 'Deadlines',
        icon: AlarmClock,
        render: () => <DeadlinesPage />,
      },
    ],
    [],
  );

  return (
    <PMTabbedPage
      tabs={tabs}
      defaultTab={DEFAULT_PLANNING_TAB}
      queryParam={queryParam}
      testId="pm-planning-page"
      heading={
        !embedded ? (
          <h1 className="sr-only">{t('pm.nav.schedule', { defaultValue: 'Schedule' })}</h1>
        ) : undefined
      }
    />
  );
}
