// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
//
// The Simple / Advanced mode a user gets before they pick one.
//
// Simple used to be the default for everybody, and for a profile without a
// workspace Simple hid whole groups (changes, finance, procurement,
// scheduling, field work, quality) that the profile the user picked may well
// have switched on, so such a profile defaulted to Advanced instead. Every
// profile now has a menu in Simple mode: its own workspace (`workspaces.ts`),
// or the core menu when it brings none, with every other screen one click away
// under "More modules". So the default is Simple for everybody again, and
// Advanced (the whole catalogue at once) is the user's own choice.
//
// Only a default: a mode the user picked (server or this browser) wins, and
// the store's `applyDefault` writes nothing, so the default never turns into
// a stored "choice".

import { useEffect } from 'react';
import { useAuthStore } from '@/stores/useAuthStore';
import {
  hydrateViewModeFromServer,
  useViewModeStore,
  type ViewMode,
} from '@/stores/useViewModeStore';
import { useCompanyPresetKey } from './useCompanyWorkspace';

/** The default mode for a company preset key (null = no profile chosen). It
 *  is Simple for every key, because `menuWorkspaceFor` gives every profile a
 *  Simple-mode menu; the key stays a parameter so a profile that ever needs
 *  another default has one place to say so. */
export function defaultViewModeFor(_presetKey: string | null): ViewMode {
  return 'simple';
}

/** Load the user's stored choice and, while there is none, show the default. */
export function useViewModeDefault(): void {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const userId = useAuthStore((s) => s.userId) ?? null;
  const presetKey = useCompanyPresetKey();
  const chosen = useViewModeStore((s) => s.chosen);
  const applyDefault = useViewModeStore((s) => s.applyDefault);

  useEffect(() => {
    void hydrateViewModeFromServer(isAuthenticated ? userId : null);
  }, [isAuthenticated, userId]);

  useEffect(() => {
    if (!isAuthenticated || chosen) return;
    applyDefault(defaultViewModeFor(presetKey));
  }, [isAuthenticated, chosen, presetKey, applyDefault]);
}
