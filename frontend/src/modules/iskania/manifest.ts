import { lazy } from 'react';
import { FileStack } from 'lucide-react';

import type { ModuleManifest } from '../_types';
import { bg, de, en, fr } from './translations';

const IskaniaModule = lazy(() => import('./IskaniaModule'));

/**
 * Payment requests (искания за плащане). On by default in the menu, since it
 * is one of the screens the core menu keeps (`app/layout/workspaces.ts`); a
 * user can still switch it off on the Modules page. Reading scans and issuing
 * requests stay behind the server switches (`OE_ISKANIA_ENABLED`,
 * `OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING`), and the page explains which one is
 * off. No project needs setting up first.
 *
 * The sidebar row is a static row in the commercial group of
 * `app/layout/navCatalog.ts`, beside contracts, so the manifest injects none:
 * a second copy here would list the screen twice.
 */
export const manifest: ModuleManifest = {
  id: 'iskania',
  name: 'nav.iskania',
  description: 'modules.iskania_desc',
  version: '0.1.0',
  icon: FileStack,
  category: 'tools',
  defaultEnabled: true,
  routes: [
    {
      path: '/iskania',
      title: 'nav.iskania',
      component: IskaniaModule,
    },
  ],
  navItems: [],
  translations: { en, bg, de, fr },
};
