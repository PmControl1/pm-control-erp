/**
 * Upstream links in this distribution (AUD-056).
 *
 * Upstream's promotion (its site, repository, tracker, chat, sponsors and
 * mailbox) is switched off in the components, under UPSTREAM_PROMPTS_ENABLED,
 * so a release build draws no heading, card or divider for a link that is not
 * there. The branding CSS stays as a safety net and names those destinations
 * only. It used to match any address containing "datadrivenconstruction",
 * which also hid the licence NOTICE link and the CAD converter downloads.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: { defaultValue?: string } | string) =>
      typeof opts === 'string' ? opts : opts?.defaultValue ?? key,
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
}));
vi.mock('@/app/i18n', () => ({
  MARKET_UI_LANGUAGES: [{ code: 'en', name: 'English', flag: 'gb', country: 'gb' }],
  getLanguageByCode: () => ({ code: 'en', name: 'English', flag: 'gb', country: 'gb' }),
}));
vi.mock('@/features/auth/AuthBackground', () => ({ AuthBackground: () => null }));
// A release build: the internal-test flag off, upstream prompts as shipped.
vi.mock('@/shared/brand', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/shared/brand')>(),
  TEST_BUILD: false,
}));

import { BRAND_SOURCE_URL, UPSTREAM_PROMPTS_ENABLED } from '@/shared/brand';
import { LoginPage } from '@/features/auth/LoginPage';
import { RegisterPage } from '@/features/auth/RegisterPage';
import { ThirdPartyLicenses } from '@/features/about/ThirdPartyLicenses';

/** Upstream's promotional destinations: none may be offered in this build. */
const PROMOTIONAL = /openconstructionerp\.com|datadrivenconstruction\.io|t\.me\/datadrivenconstruction|github\.com\/sponsors\/datadrivenconstruction|github\.com\/datadrivenconstruction\/OpenConstructionERP/i;

/** The selector of the branding rule in index.css, as the browser reads it. */
function brandingSelector(): string {
  const css = readFileSync(resolve(__dirname, '../../index.css'), 'utf8');
  const at = css.indexOf('/* pmpm-branding: hide upstream links */');
  expect(at).toBeGreaterThan(-1);
  const rule = css.slice(at).replace(/\/\*[\s\S]*?\*\//g, '');
  return rule.slice(0, rule.indexOf('{')).trim();
}

function hiddenByBranding(href: string, credit = false): boolean {
  const a = document.createElement('a');
  a.setAttribute('href', href);
  if (credit) a.setAttribute('data-upstream-credit', '');
  return a.matches(brandingSelector());
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the branding CSS hides upstream promotion and nothing else', () => {
  it.each([
    ['the licence NOTICE', `${BRAND_SOURCE_URL}/blob/main/NOTICE`],
    ['the DWG converter release', 'https://github.com/datadrivenconstruction/cad2data-Revit-IFC-DWG/releases/tag/v2026.10.0'],
    ['the BIM converter pipeline', 'https://github.com/datadrivenconstruction/cad2data-Revit-IFC-DWG-DGN-pipeline-with-conversion-validation-qto'],
    ['the community toolkit releases', 'https://github.com/datadrivenconstruction/ddc-community-toolkit/releases'],
  ])('leaves %s visible', (_name, href) => {
    expect(hiddenByBranding(href)).toBe(false);
  });

  it('leaves the About page credit visible', () => {
    expect(hiddenByBranding('https://datadrivenconstruction.io/', true)).toBe(false);
  });

  it.each([
    'https://openconstructionerp.com/docs',
    'https://OpenConstructionERP.com',
    'https://datadrivenconstruction.io/?utm_source=erp',
    'https://t.me/datadrivenconstruction',
    'https://github.com/sponsors/datadrivenconstruction',
    'https://github.com/datadrivenconstruction/OpenConstructionERP/issues/new',
  ])('still hides %s', (href) => {
    expect(hiddenByBranding(href)).toBe(true);
  });
});

describe('the licence NOTICE link', () => {
  it('points at this distribution\'s own NOTICE', () => {
    render(<ThirdPartyLicenses />);
    const link = screen.getByRole('link', { name: /NOTICE/i });
    expect(link).toHaveAttribute('href', `${BRAND_SOURCE_URL}/blob/main/NOTICE`);
  });
});

describe('a release sign-in page', () => {
  it('offers no upstream promotion and no empty card for it', () => {
    expect(UPSTREAM_PROMPTS_ENABLED).toBe(false);
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{}', { status: 200 }))));
    const { container } = render(<MemoryRouter><LoginPage /></MemoryRouter>);
    const promos = Array.from(container.querySelectorAll('a[href]'))
      .map((a) => a.getAttribute('href') ?? '')
      .filter((href) => PROMOTIONAL.test(href));
    expect(promos).toEqual([]);
    // The two-card grid the GitHub and Telegram cards sat in.
    expect(container.querySelector('.grid.grid-cols-2.gap-3.animate-stagger-in')).toBeNull();
  });
});

describe('a release sign-up page', () => {
  it('links the licence to this fork\'s source and offers no upstream site (AUD-130)', () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{}', { status: 200 }))));
    const { container } = render(<MemoryRouter><RegisterPage /></MemoryRouter>);
    const hrefs = Array.from(container.querySelectorAll('a[href]')).map((a) => a.getAttribute('href') ?? '');
    expect(hrefs.filter((href) => PROMOTIONAL.test(href))).toEqual([]);
    expect(hrefs).toContain('/api/source');
  });
});
