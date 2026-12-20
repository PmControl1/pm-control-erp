/**
 * Payment requests: the module page with its two tabs. Nothing to set up: any
 * project the user can open is ready for requests.
 *
 * The open batch and request live in the URL (`?batch=` and `?request=`), and
 * both live on the server, so a reload or a new browser shows the same work.
 */

import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { FileStack, Table2, Upload } from 'lucide-react';
import clsx from 'clsx';

import { iskaniaApi } from './api';
import { NewRequestTab } from './NewRequestTab';
import { RegisterTab } from './RegisterTab';
import { StatusBanner } from './components/StatusBanner';

type Tab = 'new' | 'register';

export default function IskaniaModule() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const status = useQuery({ queryKey: ['iskania', 'status'], queryFn: iskaniaApi.status, staleTime: 60_000 });

  const tab: Tab = useMemo(() => (params.get('tab') === 'register' ? 'register' : 'new'), [params]);

  const setTab = (next: Tab) => {
    const p = new URLSearchParams();
    p.set('tab', next);
    setParams(p);
  };

  const tabs: { id: Tab; label: string; icon: typeof Upload }[] = [
    { id: 'new', label: t('iskania.tab.new', { defaultValue: 'New request' }), icon: Upload },
    { id: 'register', label: t('iskania.tab.register', { defaultValue: 'Register of requests' }), icon: Table2 },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <FileStack className="text-oe-blue" size={26} />
        <div>
          <h1 className="text-2xl font-bold text-content-primary">
            {t('iskania.title', { defaultValue: 'Payment requests' })}
          </h1>
          <p className="text-sm text-content-secondary">
            {t('iskania.subtitle', {
              defaultValue: 'Pick the project, drop in the documents, check what was read and get one PDF: the cover followed by the documents.',
            })}
          </p>
        </div>
      </div>

      {status.data && <StatusBanner status={status.data} />}

      <div className="flex gap-1 border-b border-border" role="tablist">
        {tabs.map((x) => (
          <button
            key={x.id}
            type="button"
            role="tab"
            aria-selected={tab === x.id}
            onClick={() => setTab(x.id)}
            className={clsx(
              '-mb-px flex items-center gap-2 border-b-2 px-4 py-2 text-sm transition-colors',
              tab === x.id
                ? 'border-oe-blue font-medium text-content-primary'
                : 'border-transparent text-content-secondary hover:text-content-primary',
            )}
          >
            <x.icon size={15} />
            {x.label}
          </button>
        ))}
      </div>

      {tab === 'new' && <NewRequestTab status={status.data ?? null} />}
      {tab === 'register' && <RegisterTab />}
    </div>
  );
}
