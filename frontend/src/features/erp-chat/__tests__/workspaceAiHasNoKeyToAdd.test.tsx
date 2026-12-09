/**
 * AUD-103: under Workspace AI the owner holds the only key. When that AI was
 * not ready, the dock still told every employee "Add your AI provider key in
 * Settings → AI" and offered a "Configure AI" button into a Settings page
 * with nothing for them to change.
 *
 * With personal keys the prompt is right and stays.
 */
import { describe, it, expect, beforeAll, afterEach, vi } from 'vitest';
import { act, cleanup, render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const settings = vi.hoisted(() => ({ current: { ai_ready: false, workspace_managed: false } }));

vi.mock('../full-page/right/renderers', () => ({ RENDERER_REGISTRY: {} }));
vi.mock('../api', () => ({
  fetchChatSessions: () => Promise.resolve({ items: [], total: 0 }),
}));
vi.mock('@/features/ai/api', () => ({
  aiApi: { getSettings: () => Promise.resolve(settings.current) },
}));
vi.mock('@/features/ai-estimator/useAiReadiness', () => ({ hasLlmKey: () => false }));

type PanelModule = typeof import('../FloatingChatPanel');
type StoreModule = typeof import('../useFloatingChat');

let FloatingChatPanel: PanelModule['FloatingChatPanel'];
let store: StoreModule;

beforeAll(async () => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  ({ FloatingChatPanel } = await import('../FloatingChatPanel'));
  store = await import('../useFloatingChat');
  const { useAuthStore } = await import('@/stores/useAuthStore');
  useAuthStore.setState({ isAuthenticated: true, accessToken: 'test-token' });
}, 300_000);

afterEach(() => {
  cleanup();
  try {
    sessionStorage.clear();
  } catch {
    /* storage unavailable */
  }
});

async function mount() {
  store.useFloatingChatStore.setState({ isOpen: true, activeSessionId: null, pendingPrompt: null });
  const view = render(
    <MemoryRouter initialEntries={['/']}>
      <FloatingChatPanel />
    </MemoryRouter>,
  );
  // The settings probe answers one microtask after the dock opens.
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 150));
  });
  return view;
}

describe('the not-ready banner', () => {
  it('sends a Workspace AI user to the administrator, not to Settings', async () => {
    settings.current = { ai_ready: false, workspace_managed: true };
    const view = await mount();
    const banner = view.getByTestId('floating-chat-no-ai-banner');
    expect(banner.textContent).not.toMatch(/Settings/);
    expect(banner.textContent).toMatch(/administrator/);
    expect(view.queryByTestId('floating-chat-no-ai-configure')).toBeNull();
  });

  it('still asks a personal-key user to add a key', async () => {
    settings.current = { ai_ready: false, workspace_managed: false };
    const view = await mount();
    const banner = view.getByTestId('floating-chat-no-ai-banner');
    expect(banner.textContent).toMatch(/Settings/);
    expect(view.getByTestId('floating-chat-no-ai-configure')).toBeTruthy();
  });
});
