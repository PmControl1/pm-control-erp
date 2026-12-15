// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Project view under the `pm_supervision` deployment workspace (T03b Do #4).
 *
 * Inside a project, the same PM Control items appear as tabs filtered to that
 * project (via `useProjectContextStore` and `:projectId` route param), without
 * firing legacy OCE widget queries that are gated off under `pm_supervision`.
 */

import { lazy, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  CalendarDays,
  CalendarRange,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  FileSignature,
  HardDrive,
  Layers,
  PiggyBank,
  Search,
  Settings,
  Table2,
  Users,
} from 'lucide-react';
import { Badge, Breadcrumb, Card } from '@/shared/ui';
import { BOQListPage } from '@/features/boq/BOQListPage';
import { ProjectStatusBadge } from '@/features/projects/ProjectStatusBadge';
import type { Project } from '@/features/projects/api';
import { PMSearchPage } from '@/features/pm_search/PMSearchPage';
import { PMBudgetPage } from '@/features/pm_budget/PMBudgetPage';
import { PMContractsPage } from '@/features/pm_contracts/PMContractsPage';
import { PMReviewPage } from '@/features/pm_review/PMReviewPage';
import { PMDrawingsPage } from './PMDrawingsPage';
import { PMSupervisionPage } from './PMSupervisionPage';
import { PMPlanningPage } from './PMPlanningPage';
import { PMSiteDiaryPage } from './PMSiteDiaryPage';
import { PMTabbedPage, type PMTabSpec } from './PMTabbedPage';

const FileManagerPage = lazy(() =>
  import('@/features/file-manager/FileManagerPage').then((m) => ({ default: m.FileManagerPage })),
);
const ContactsPage = lazy(() =>
  import('@/features/contacts/ContactsPage').then((m) => ({ default: m.ContactsPage })),
);
const MeetingsPage = lazy(() =>
  import('@/features/meetings/MeetingsPage').then((m) => ({ default: m.MeetingsPage })),
);

export interface PMProjectViewProps {
  project: Project;
}

export function PMProjectView({ project }: PMProjectViewProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();

  const tabs = useMemo<readonly PMTabSpec[]>(
    () => [
      {
        id: 'search',
        labelKey: 'pm.nav.search',
        defaultLabel: 'Search',
        icon: Search,
        render: () => <PMSearchPage projectId={project.id} embedded />,
      },
      {
        id: 'documents',
        labelKey: 'pm.nav.documents',
        defaultLabel: 'Documents',
        icon: HardDrive,
        render: () => <FileManagerPage />,
      },
      {
        id: 'budget',
        labelKey: 'pm.nav.budget',
        defaultLabel: 'Budget',
        icon: PiggyBank,
        render: () => <PMBudgetPage projectId={project.id} embedded />,
      },
      {
        id: 'contracts',
        labelKey: 'pm.nav.contracts',
        defaultLabel: 'Contracts & payments',
        icon: FileSignature,
        render: () => <PMContractsPage projectId={project.id} embedded />,
      },
      {
        id: 'counterparties',
        labelKey: 'pm.nav.counterparties',
        defaultLabel: 'Counterparties',
        icon: Users,
        render: () => <ContactsPage />,
      },
      {
        id: 'drawings',
        labelKey: 'pm.nav.drawings',
        defaultLabel: 'Drawings & models',
        icon: Layers,
        render: () => <PMDrawingsPage queryParam="subtab" embedded />,
      },
      {
        id: 'boq',
        labelKey: 'pm.nav.boq',
        defaultLabel: 'BOQ',
        icon: Table2,
        render: () => <BOQListPage />,
      },
      {
        id: 'supervision',
        labelKey: 'pm.nav.supervision',
        defaultLabel: 'Supervision',
        icon: ClipboardCheck,
        render: () => <PMSupervisionPage queryParam="subtab" embedded />,
      },
      {
        id: 'schedule',
        labelKey: 'pm.nav.schedule',
        defaultLabel: 'Schedule',
        icon: CalendarDays,
        render: () => <PMPlanningPage queryParam="subtab" embedded />,
      },
      {
        id: 'site-diary',
        labelKey: 'pm.nav.site_diary',
        defaultLabel: 'Photos & diary',
        icon: Camera,
        render: () => <PMSiteDiaryPage queryParam="subtab" embedded />,
      },
      {
        id: 'meetings',
        labelKey: 'pm.nav.meetings',
        defaultLabel: 'Meetings',
        icon: CalendarRange,
        render: () => <MeetingsPage />,
      },
      {
        id: 'review',
        labelKey: 'pm.nav.review',
        defaultLabel: 'To check',
        icon: CheckCircle2,
        render: () => <PMReviewPage projectId={project.id} embedded />,
      },
    ],
    [project.id],
  );

  return (
    <div className="space-y-4 animate-fade-in" data-testid="pm-project-view">
      <Breadcrumb
        items={[
          { label: t('pm.nav.projects', { defaultValue: 'Projects' }), to: '/projects' },
          { label: project.name },
        ]}
      />

      <Card padding="md">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <h1 className="text-xl font-bold text-content-primary truncate">{project.name}</h1>
            <ProjectStatusBadge status={project.status} size="sm" />
            {project.currency && (
              <Badge variant="neutral" size="sm">
                {project.currency}
              </Badge>
            )}
            {project.region && (
              <Badge variant="neutral" size="sm">
                {project.region}
              </Badge>
            )}
          </div>
          <button
            type="button"
            onClick={() => navigate(`/projects/${project.id}/settings`)}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border-light bg-surface-primary px-3 text-xs font-medium text-content-secondary hover:bg-surface-secondary hover:text-content-primary transition-colors"
          >
            <Settings size={13} aria-hidden />
            {t('project.settings.link', { defaultValue: 'Settings' })}
          </button>
        </div>
        {project.description && (
          <p className="mt-2 text-sm text-content-secondary">{project.description}</p>
        )}
      </Card>

      <PMTabbedPage
        tabs={tabs}
        defaultTab="documents"
        queryParam="tab"
        testId="pm-project-tabs"
      />
    </div>
  );
}
