import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

/**
 * The sign-in screen carries the AGPL-3.0 licence and the source offer in the
 * customer build (AUD-002/003): signed-out users cannot open /about, so this
 * link is how they reach the source of the version they are using. The
 * internal test build leaves it out at the owner's request, together with the
 * About page notices; both go back for the customer release.
 */

const mode = vi.hoisted(() => ({ internal: true }));

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: { defaultValue?: string } | string) =>
      typeof opts === 'string' ? opts : opts?.defaultValue ?? key,
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
}));
vi.mock('@/app/i18n', () => ({
  MARKET_UI_LANGUAGES: [{ code: 'en', name: 'English', flag: 'gb', country: 'gb' }],
}));
vi.mock('../AuthBackground', () => ({ AuthBackground: () => null }));
vi.mock('@/shared/brand', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/shared/brand')>(),
  get TEST_BUILD() { return mode.internal; },
}));

import { BRAND_SOURCE_URL } from '@/shared/brand';
import { LoginPage } from '../LoginPage';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderLogin() {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{}', { status: 200 }))));
  render(<MemoryRouter><LoginPage /></MemoryRouter>);
}

describe('sign-in licence notice', () => {
  it('links to this version\'s source in a customer build', () => {
    mode.internal = false;
    renderLogin();
    const link = document.querySelector('[data-licence-notice]');
    expect(link).toHaveAttribute('href', BRAND_SOURCE_URL);
    expect(BRAND_SOURCE_URL).not.toMatch(/datadrivenconstruction/i);
  });

  it('is left out of the internal test build', () => {
    mode.internal = true;
    renderLogin();
    expect(document.querySelector('[data-licence-notice]')).toBeNull();
    expect(screen.queryByRole('link', { name: /AGPL-3\.0/ })).toBeNull();
  });
});
