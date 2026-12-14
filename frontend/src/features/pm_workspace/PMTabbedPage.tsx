// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Shared tab shell for the four consolidated PM Control screens
 * (Чертежи и модели, Надзор, График, Снимки и дневник).
 *
 * Each tab renders the existing page component directly without copying or
 * rewriting it, and synchronises the active tab with the URL query string
 * (e.g. `/supervision?tab=ncr`).
 */

import { Suspense, useCallback, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import clsx from 'clsx';
import type { LucideIcon } from 'lucide-react';
import { Skeleton, ErrorBoundary } from '@/shared/ui';

export interface PMTabSpec {
  id: string;
  labelKey: string;
  defaultLabel: string;
  icon: LucideIcon;
  render: () => ReactNode;
}

export interface PMTabbedPageProps {
  /** Tab list in display order. */
  tabs: readonly PMTabSpec[];
  /** Tab shown when the URL has no valid tab param. */
  defaultTab: string;
  /** URL query parameter storing the active tab (defaults to `tab`). */
  queryParam?: string;
  /** Stable test-id prefix for the container. */
  testId?: string;
  /** Optional sr-only or visible header element rendered above the tab bar. */
  heading?: ReactNode;
}

function TabFallback() {
  return (
    <div className="space-y-4 py-4">
      <Skeleton height={36} className="w-64" rounded="lg" />
      <Skeleton height={240} className="w-full" rounded="lg" />
    </div>
  );
}

export function PMTabbedPage({
  tabs,
  defaultTab,
  queryParam = 'tab',
  testId,
  heading,
}: PMTabbedPageProps) {
  const { t } = useTranslation();
  const [searchParams, setSearchParams] = useSearchParams();

  const rawTab = searchParams.get(queryParam);
  const activeTab = tabs.find((tab) => tab.id === rawTab)?.id ?? defaultTab;
  const currentSpec = tabs.find((tab) => tab.id === activeTab) ?? tabs[0]!;

  const selectTab = useCallback(
    (tabId: string) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.set(queryParam, tabId);
          return next;
        },
        { replace: true },
      );
    },
    [queryParam, setSearchParams],
  );

  return (
    <div className="space-y-4" data-testid={testId}>
      {heading}
      <div
        role="tablist"
        aria-orientation="horizontal"
        className="flex flex-wrap items-center gap-1 border-b border-border-light"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = tab.id === activeTab;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              data-testid={`pm-tab-${tab.id}`}
              onClick={() => selectTab(tab.id)}
              className={clsx(
                'inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-sm font-medium transition-colors whitespace-nowrap',
                isActive
                  ? 'border-oe-blue text-oe-blue'
                  : 'border-transparent text-content-tertiary hover:border-border hover:text-content-primary',
              )}
            >
              <Icon size={15} strokeWidth={1.75} aria-hidden />
              <span>{t(tab.labelKey, { defaultValue: tab.defaultLabel })}</span>
            </button>
          );
        })}
      </div>

      <div role="tabpanel" data-testid={`pm-tabpanel-${currentSpec.id}`}>
        <ErrorBoundary key={currentSpec.id}>
          <Suspense fallback={<TabFallback />}>{currentSpec.render()}</Suspense>
        </ErrorBoundary>
      </div>
    </div>
  );
}
