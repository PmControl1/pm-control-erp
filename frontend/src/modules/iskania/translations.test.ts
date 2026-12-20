// Every key the payment-request screens ask for exists in English and Bulgarian,
// with the same placeholders, and every coded refusal the backend can send has
// a text in both. Read from the sources, so a new t() call without a string
// fails here rather than showing a raw key.

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { bg, en } from './translations';

const HERE = __dirname;
const BACKEND = join(HERE, '../../../../backend/app/modules/iskania');

function files(dir: string, ext: RegExp): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path, ext);
    return ext.test(name) && !name.endsWith('.test.ts') ? [path] : [];
  });
}

const placeholders = (s: string) => [...s.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort();

describe('iskania translations', () => {
  const sources = files(HERE, /\.tsx?$/).map((f) => readFileSync(f, 'utf8'));
  const asked = new Map<string, string>();
  for (const src of sources) {
    for (const m of src.matchAll(/t\(\s*'(iskania\.[a-z0-9_.]+)'\s*,\s*\{\s*defaultValue:\s*'((?:\\.|[^'\\])*)'/g)) {
      asked.set(m[1]!, m[2]!.replace(/\\'/g, "'"));
    }
  }

  it('finds the keys the screens use', () => {
    expect(asked.size).toBeGreaterThan(200);
  });

  it('has every key in English, matching the default in the code, and in Bulgarian', () => {
    const missingEn = [...asked.keys()].filter((k) => !(k in en));
    const missingBg = [...asked.keys()].filter((k) => !(k in bg));
    const drifted = [...asked.entries()].filter(([k, v]) => k in en && en[k] !== v).map(([k]) => k);
    expect(missingEn).toEqual([]);
    expect(missingBg).toEqual([]);
    expect(drifted).toEqual([]);
  });

  it('keeps the placeholders of every Bulgarian string', () => {
    const broken = Object.keys(en).filter((k) => k in bg && placeholders(en[k]!).join() !== placeholders(bg[k]!).join());
    expect(broken).toEqual([]);
  });

  it('has a text for every coded refusal the backend sends', () => {
    const codes = new Set<string>();
    for (const f of files(BACKEND, /\.py$/)) {
      const src = readFileSync(f, 'utf8');
      for (const m of src.matchAll(/refuse\(\s*[^,]+,\s*"([a-z_]+)"/g)) codes.add(m[1]!);
    }
    for (const c of ['not_pdf', 'encrypted', 'unreadable', 'empty']) codes.add(`pdf_${c}`);
    expect(codes.size).toBeGreaterThan(20);
    const missing = [...codes].filter((c) => !(`api_errors.iskania_${c}` in en) || !(`api_errors.iskania_${c}` in bg));
    expect(missing).toEqual([]);
  });
});
