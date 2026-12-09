/**
 * Every universal case reads in Bulgarian, steps included (AUD-080, AUD-110).
 *
 * Bulgaria has no country cases and no nearest market, so a Bulgarian reader
 * meets the universal catalogue: the cases with no `region`. Their cards were
 * complete, but eight of them still showed English steps: the pipeline check,
 * the parametric assembly, the overdue register, the approval dry run, the
 * drawing-index reconciliation, the AI takeoff review, the plan room and the
 * document-to-task flow. The coverage manifest only stops the count growing,
 * so this holds the universal set at zero.
 */

import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const HERE = dirname(fileURLToPath(import.meta.url));
const DATA = join(HERE, 'data');
const BG = readFileSync(resolve(HERE, '../../app/locales/bg.ts'), 'utf8');

const FIELDS = /\b(?:titleKey|descKey|longDescKey|whatKey|whyKey|labelKey|inputsHintKey|outputsHintKey):\s*"([^"]+)"/g;
const bgKeys = new Set([...BG.matchAll(/^\s+"(cases\.[^"]+)":/gm)].map((m) => m[1]));

const universal = readdirSync(DATA)
  .filter((f) => f.endsWith('.playbook.ts'))
  .map((f) => ({ slug: f.replace('.playbook.ts', ''), src: readFileSync(join(DATA, f), 'utf8') }))
  .filter(({ src }) => !/^\s+region:\s*"/m.test(src));

describe('universal cases in Bulgarian', () => {
  it('reads the universal catalogue', () => {
    expect(universal.length).toBeGreaterThan(150);
  });

  it('answers every string a universal case names', () => {
    const missing = universal.flatMap(({ slug, src }) =>
      [...src.matchAll(FIELDS)].map((m) => m[1] as string).filter((k) => !bgKeys.has(k)).map((k) => `${slug}: ${k}`),
    );
    expect(missing).toEqual([]);
  });

  it('quotes the Bulgarian names of the controls it tells people to press', () => {
    const value = (key: string) => new RegExp(`"${key.replace(/\./g, '\\.')}":\\s*"([^"]*)"`).exec(BG)?.[1] ?? '';
    expect(value('cases.automate_a_recurring_check_with_a_pipeline.step.lint.what')).toContain('„Стартирай“');
    expect(value('pipeline.toolbar.run')).toBe('Стартирай');
    expect(value('cases.review_ai_takeoff_proposals.step.triage.what')).toContain('„Приемане на всички“');
    expect(value('takeoff_viewer.accept_all')).toBe('Приемане на всички');
  });
});
