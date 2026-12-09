// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
// Modified 2026 for PM Project Management: the About page is left empty on
// purpose until its text is written for the public service.
//
// Before publishing the service, put the licence notice, the upstream credit,
// the source-code offer and the third-party licences back on this page
// (AGPL-3.0 sections 5(d) and 13, and the upstream trademark policy). The
// version of this file before the change that emptied it has all of them;
// ThirdPartyLicenses.tsx, Changelog.tsx and the brand constants in
// shared/brand.ts are kept for that.
import { useTranslation } from 'react-i18next';
import { Breadcrumb } from '@/shared/ui';
import { PageHeader } from '@/shared/ui/PageHeader';

export function AboutPage() {
  const { t } = useTranslation();

  return (
    <div className="space-y-5 animate-fade-in">
      <Breadcrumb items={[{ label: t('nav.about', { defaultValue: 'About' }) }]} />
      <PageHeader srTitle={t('nav.about', { defaultValue: 'About' })} />
    </div>
  );
}
