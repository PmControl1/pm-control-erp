import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

/**
 * The sign-in screen carries the AGPL-3.0 licence and the source offer in every
 * build (AUD-002/003). Signed-out users cannot open /about, so this link is how
 * they reach the source of the version they are using; the internal-build flag
 * hides upstream promotion only, never the licence.
 */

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
  TEST_BUILD: true,
}));

import { BRAND_SOURCE_URL } from '@/shared/brand';
import { LoginPage } from '../LoginPage';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('sign-in licence notice', () => {
  it('links to this version\'s source in an internal build', () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{}', { status: 200 }))));
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    const link = screen.getByRole('link', { name: /AGPL-3\.0/ });
    expect(link).toHaveAttribute('href', BRAND_SOURCE_URL);
    expect(BRAND_SOURCE_URL).not.toMatch(/datadrivenconstruction/i);
  });
});
