/**
 * Payment requests: the module page with its three tabs.
 *
 * The open batch and request live in the URL (`?batch=` and `?request=`), and
 * both live on the server, so a reload or a new browser shows the same work.
 */

import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { FileStack, Settings2, Table2, Upload } from 'lucide-react';
import clsx from 'clsx';

import { iskaniaApi } from './api';
import { NewRequestTab } from './NewRequestTab';
import { RegisterTab } from './RegisterTab';
import { SettingsTab } from './SettingsTab';
import { StatusBanner } from './components/StatusBanner';

type Tab = 'new' | 'register' | 'settings';

export default function IskaniaModule() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const status = useQuery({ queryKey: ['iskania', 'status'], queryFn: iskaniaApi.status, staleTime: 60_000 });
  const isAdmin = status.data?.is_admin ?? false;

  const tab: Tab = useMemo(() => {
    const raw = params.get('tab');
    if (raw === 'register') return 'register';
    if (raw === 'settings' && isAdmin) return 'settings';
    return 'new';
  }, [params, isAdmin]);

  const setTab = (next: Tab) => {
    const p = new URLSearchParams();
    p.set('tab', next);
    setParams(p);
  };

  const tabs: { id: Tab; label: string; icon: typeof Upload; adminOnly?: boolean }[] = [
    { id: 'new', label: t('iskania.tab.new', { defaultValue: 'New request' }), icon: Upload },
    { id: 'register', label: t('iskania.tab.register', { defaultValue: 'Register of requests' }), icon: Table2 },
    { id: 'settings', label: t('iskania.tab.settings', { defaultValue: 'Project settings' }), icon: Settings2, adminOnly: true },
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
              defaultValue: 'Upload the signed scans, check the suggested values beside the originals and get the assembled request.',
            })}
          </p>
        </div>
      </div>

      {status.data && <StatusBanner status={status.data} />}

      <div className="flex gap-1 border-b border-border" role="tablist">
        {tabs
          .filter((x) => !x.adminOnly || isAdmin)
          .map((x) => (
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
      {tab === 'settings' && isAdmin && status.data && <SettingsTab status={status.data} />}
    </div>
  );
}
