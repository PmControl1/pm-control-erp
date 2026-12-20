import { lazy } from 'react';
import { FileStack } from 'lucide-react';

import type { ModuleManifest } from '../_types';
import { bg, de, en, fr } from './translations';

const IskaniaModule = lazy(() => import('./IskaniaModule'));

/**
 * Payment requests (искания за плащане). Opt-in: switched on per user in the
 * Modules page, and usable only on projects an administrator enabled. The
 * sidebar row sits in the commercial group beside contracts and shows in
 * simple mode too.
 */
export const manifest: ModuleManifest = {
  id: 'iskania',
  name: 'nav.iskania',
  description: 'modules.iskania_desc',
  version: '0.1.0',
  icon: FileStack,
  category: 'tools',
  defaultEnabled: false,
  routes: [
    {
      path: '/iskania',
      title: 'nav.iskania',
      component: IskaniaModule,
    },
  ],
  navItems: [
    {
      labelKey: 'nav.iskania',
      to: '/iskania',
      icon: FileStack,
      group: 'grp_commercial',
    },
  ],
  translations: { en, bg, de, fr },
};
