/**
 * Admin pages read in Bulgarian when the interface is Bulgarian (AUD-080).
 *
 * In Bulgarian the chat observability page was entirely English, the module
 * developer guide almost entirely, and the background jobs page's guide panel
 * was English text stored under Bulgarian keys. The EAC primitives gallery and
 * the Styles Lab, developer surfaces in English and Russian, now stay out of
 * production builds instead.
 */

import { render, screen } from '@testing-library/react';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import { describe, expect, it, vi } from 'vitest';

vi.unmock('react-i18next');

import bg from '@/app/locales/bg';
import en from '@/app/locales/en';
import appSource from '@/app/App.tsx?raw';
import jobsSource from '@/features/jobs/JobsPage.tsx?raw';
import { headingAnchor, renderDocMarkdown } from '@/shared/ui/Markdown';

import guideEn from '../moduleDeveloperGuide.md?raw';
import guideBg from '../moduleDeveloperGuide.bg.md?raw';
import { guideFor, guideSections } from '../ModuleDeveloperGuide';

vi.mock('@/features/erp-chat/api', () => ({
  getAdminStats: vi.fn(async (days: number) => ({
    window_days: days,
    total_messages: 120,
    total_thumbs_up: 30,
    total_thumbs_down: 4,
    feedback_rate_pct: 28.3,
    total_tokens_input: 54_000,
    total_tokens_output: 12_000,
    cache_hit_rate_pct: 61.5,
    daily_breakdown: [{ date: '2026-12-01', messages: 5, tokens: 900, thumbs_up: 1, thumbs_down: 0 }],
    top_negative_prompts: [],
  })),
}));

const codeBlocks = (md: string): string[] => md.match(/```[\s\S]*?```/g) ?? [];

describe('the module developer guide', () => {
  it('opens in Bulgarian for a Bulgarian reader and in English otherwise', () => {
    expect(guideFor('bg')).toBe(guideBg);
    expect(guideFor('bg-BG')).toBe(guideBg);
    expect(guideFor('en')).toBe(guideEn);
    expect(guideFor('de')).toBe(guideEn);
    expect(guideFor(undefined)).toBe(guideEn);
  });

  it('keeps every English anchor, so the contents and deep links work in Bulgarian', () => {
    const ids = (md: string) => guideSections(md).map((s) => s.id);
    expect(ids(guideBg)).toEqual(ids(guideEn));
    expect(ids(guideBg)).toContain('partner-packs');
    expect(guideSections(guideBg)[0]?.text).toBe('Партньорски пакети');
  });

  it('carries the English code unchanged', () => {
    expect(codeBlocks(guideBg)).toEqual(codeBlocks(guideEn));
    expect(codeBlocks(guideBg).length).toBeGreaterThan(20);
  });

  it('renders a Bulgarian heading with its English anchor and without the marker', () => {
    const html = renderDocMarkdown('## Партньорски пакети {#partner-packs}\n\nТекст.');
    expect(html).toContain('id="partner-packs"');
    expect(html).toContain('Партньорски пакети</h2>');
    expect(html).not.toContain('{#');
  });

  it('slugs a heading with no marker exactly as before', () => {
    expect(headingAnchor('Partner Packs')).toEqual({ id: 'partner-packs', text: 'Partner Packs' });
    expect(headingAnchor('Hello World: your first module in 3 minutes').id).toBe(
      'hello-world-your-first-module-in-3-minutes',
    );
  });
});

describe('the background jobs page', () => {
  it('has a Bulgarian translation for every string it shows', () => {
    const keys = [...new Set([...jobsSource.matchAll(/\bt\(\s*['"]([\w.]+)['"]/g)].map((m) => m[1] as string))];
    expect(keys.length).toBeGreaterThan(40);
    const untranslated = keys.filter((k) => {
      const english = en.translation[k];
      return english !== undefined && /[A-Za-z]{3}/.test(english) && bg.translation[k] === english;
    });
    expect(untranslated).toEqual([]);
  });
});

describe('developer galleries', () => {
  it('are left out of production builds', () => {
    for (const path of ['/eac/demo', '/styles-lab']) {
      const at = appSource.indexOf(`path="${path}"`);
      expect(at, path).toBeGreaterThan(0);
      const before = appSource.slice(Math.max(0, at - 160), at);
      expect(before, path).toContain('import.meta.env.DEV && (');
    }
  });
});

describe('chat observability', () => {
  it('reads in Bulgarian', async () => {
    const instance = createInstance();
    await instance.init({
      lng: 'bg',
      fallbackLng: 'en',
      resources: { bg, en },
      interpolation: { escapeValue: false },
    });
    const { default: AdminStatsPage } = await import('@/features/erp-chat/AdminStatsPage');
    const { container } = render(
      <I18nextProvider i18n={instance}>
        <AdminStatsPage />
      </I18nextProvider>,
    );
    expect(await screen.findByText('Отговори на асистента')).toBeInTheDocument();
    expect(screen.getByText('Наблюдение на чата')).toBeInTheDocument();
    expect(screen.getByText('Разбивка по дни')).toBeInTheDocument();
    expect(screen.getByText('Няма отрицателни оценки за този период.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '30 дни' })).toBeInTheDocument();
    const text = container.textContent ?? '';
    for (const english of ['Chat observability', 'Assistant messages', 'Thumbs up', 'Daily breakdown', 'over 30 days']) {
      expect(text).not.toContain(english);
    }
  });
});
