/**
 * The Bulgarian protocol for a claim's works (акт обр. 19), for printing.
 *
 * An interim payment in Bulgaria is certified on the bill's quantities with
 * this protocol, signed by the employer, the contractor and the site
 * supervisor. The server lays out what the claim already holds; this panel
 * offers the PDF. Shown on Bulgarian projects only (AUD-050).
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Download, FileSignature } from 'lucide-react';

import { Button, Card } from '@/shared/ui';
import { useToastStore } from '@/stores/useToastStore';
import { getErrorMessage } from '@/shared/lib/api';
import { downloadAct19Pdf } from './api';

export interface Act19PanelProps {
  claimId: string;
  claimNumber?: string;
}

export function Act19Panel({ claimId, claimNumber }: Act19PanelProps) {
  const { t } = useTranslation();
  const addToast = useToastStore((s) => s.addToast);
  const [busy, setBusy] = useState(false);

  const handleDownload = async () => {
    setBusy(true);
    try {
      await downloadAct19Pdf(claimId, claimNumber);
    } catch (err) {
      addToast({ type: 'error', title: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card padding="sm" data-testid="act19-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <FileSignature size={16} className="text-oe-blue" />
            <h2 className="text-sm font-semibold text-content-primary">
              {t('contracts.act19.title', { defaultValue: 'Protocol for works carried out (Act 19)' })}
            </h2>
          </div>
          <p className="mt-1 text-xs text-content-tertiary">
            {t('contracts.act19.hint', {
              defaultValue:
                'Quantities and values per bill item for this period and since the start, with VAT and signature lines. Printed in Bulgarian.',
            })}
          </p>
        </div>
        <Button
          variant="secondary"
          icon={<Download size={14} />}
          onClick={() => void handleDownload()}
          disabled={busy}
          data-testid="act19-download-pdf"
        >
          {t('contracts.act19.download_pdf', { defaultValue: 'Download Act 19 PDF' })}
        </Button>
      </div>
    </Card>
  );
}
