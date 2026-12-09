/**
 * AUD-081: the sign-in screens promised things this install does not offer.
 *
 * - With REGISTRATION_MODE=closed, "Create account" led to a form the server
 *   answers with 403. The first-run probe now says registration is closed, and
 *   the sign-in page points to the administrator instead; the sign-up page
 *   says so in place of the form.
 * - Every signed-out visitor got a "Customize logo" pencil that could only
 *   change their own browser's copy of the brand.
 * - The background's budget chart painted "€4.2M" as six characters,
 *   because JSX text does not read escapes.
 *
 * The demo block is covered too: it hides when the probe says demo is off.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: { defaultValue?: string } | string) =>
      typeof opts === 'string' ? opts : opts?.defaultValue ?? key,
    i18n: { language: 'bg', changeLanguage: vi.fn() },
  }),
}));
vi.mock('@/app/i18n', () => ({
  MARKET_UI_LANGUAGES: [{ code: 'bg', name: 'Български', flag: 'bg', country: 'bg' }],
  getLanguageByCode: () => ({ code: 'bg', name: 'Български', flag: 'bg', country: 'bg' }),
}));

import { LoginPage } from '@/features/auth/LoginPage';
import { RegisterPage } from '@/features/auth/RegisterPage';
import { AuthBackground } from '@/features/auth/AuthBackground';

function serverSays(status: Record<string, unknown>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(() => Promise.resolve(new Response(JSON.stringify(status), { status: 200 }))),
  );
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const CLOSED_PROD = {
  desktop_mode: false,
  fresh_install: false,
  has_local_account: false,
  onboarding_completed: null,
  demo_enabled: false,
  registration_open: false,
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the sign-in page on a closed, demo-free install', () => {
  it('sends people to the administrator instead of a sign-up form', async () => {
    serverSays(CLOSED_PROD);
    const view = render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await settle();
    expect(view.container.querySelector('a[href="/register"]')).toBeNull();
    expect(view.getByTestId('login-registration-closed').textContent).toMatch(/administrator/);
  });

  it('offers no demo sign-in', async () => {
    serverSays(CLOSED_PROD);
    const view = render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await settle();
    expect(view.queryByText(/Try demo/)).toBeNull();
  });

  it('keeps "Create account" where registration is open', async () => {
    serverSays({ ...CLOSED_PROD, registration_open: true });
    const view = render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await settle();
    expect(view.container.querySelector('a[href="/register"]')).not.toBeNull();
  });

  it('offers signed-out visitors no logo editor', async () => {
    serverSays(CLOSED_PROD);
    const view = render(<MemoryRouter><LoginPage /></MemoryRouter>);
    await settle();
    expect(view.queryByLabelText('Customize logo')).toBeNull();
  });
});

describe('the sign-up page on a closed install', () => {
  it('says accounts come from an administrator, in place of the form', async () => {
    serverSays(CLOSED_PROD);
    const view = render(<MemoryRouter><RegisterPage /></MemoryRouter>);
    await settle();
    expect(view.getByTestId('register-closed')).toBeTruthy();
    expect(view.container.querySelector('form')).toBeNull();
  });
});

describe('the sign-in background', () => {
  it('paints the euro sign, not its escape', () => {
    const view = render(<AuthBackground />);
    const text = view.container.textContent ?? '';
    expect(text).not.toContain('\\u20AC');
    expect(text).toContain('€4.2M');
  });
});
