import { useTranslation } from 'react-i18next';
import { AlertTriangle, Info } from 'lucide-react';

import type { Status } from '../api';

/** Why the module cannot read documents automatically right now, if it cannot. */
export function StatusBanner({ status }: { status: Status }) {
  const { t } = useTranslation();
  if (!status.enabled) {
    return (
      <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
        <AlertTriangle size={16} className="mt-0.5 shrink-0" />
        <span>
          {t('iskania.status.module_disabled', {
            defaultValue: 'Payment requests are switched off on this server. Existing requests and files remain available.',
          })}
        </span>
      </div>
    );
  }
  if (status.extraction_available) return null;
  const reason = status.extraction_reason;
  const text =
    reason === 'no_key'
      ? t('iskania.status.no_key', {
          defaultValue:
            'Automatic reading is not configured: no API key is set on the server. Uploads go to manual entry.',
        })
      : t('iskania.status.external_off', {
          defaultValue:
            'Automatic reading of real documents is switched off. Uploads go to manual entry until it is approved.',
        });
  return (
    <div className="flex items-start gap-2 rounded-lg border border-border bg-surface-secondary p-3 text-sm text-content-secondary">
      <Info size={16} className="mt-0.5 shrink-0" />
      <span>
        {text}
        {status.is_admin && reason === 'no_key' && (
          <> {t('iskania.status.no_key_admin', { defaultValue: 'Set OE_ISKANIA_ANTHROPIC_API_KEY in the server environment.' })}</>
        )}
      </span>
    </div>
  );
}
