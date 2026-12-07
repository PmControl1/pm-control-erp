/**
 * Money keeps its cents, shown and typed (AUD-052, AUD-054).
 *
 * `fmtCurrency` forced 0 fraction digits, so 48.60 EUR showed as "49 €" in
 * every cost-control, risk and award table. The contract, procurement,
 * finance, catalog, costs and markups forms read typed amounts with
 * `parseFloat`, which stops at the comma: "48,60" became 48.
 */
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { usePreferencesStore } from '@/stores/usePreferencesStore';
import { fmtCurrency } from '../formatters';
import { decimalOrZero, moneyOrZero } from '../parseDecimal';

describe('fmtCurrency', () => {
  beforeAll(() => {
    usePreferencesStore.setState({ numberLocale: 'bg-BG' });
  });
  afterAll(() => {
    usePreferencesStore.setState({ numberLocale: 'auto' });
  });

  it('shows euro cents', () => {
    const shown = fmtCurrency(48.6, 'EUR');
    expect(shown).toMatch(/48,60/);
    expect(shown).toContain('€');
  });

  it('keeps a currency that has no minor unit whole', () => {
    expect(fmtCurrency(1234.4, 'JPY')).not.toMatch(/,\d/);
  });

  it('shows two decimals when the currency is unknown', () => {
    expect(fmtCurrency(48.6, null)).toMatch(/48,60/);
  });
});

describe('typed amounts', () => {
  it.each([
    ['48,60', 48.6],
    ['48.60', 48.6],
    ['1.234,56', 1234.56],
    ['1 234,56', 1234.56],
    ['', 0],
    ['abc', 0],
  ])('%s reads as %s', (raw, expected) => {
    expect(decimalOrZero(raw)).toBeCloseTo(expected, 10);
  });

  it('ignores a currency sign on money only', () => {
    expect(moneyOrZero('12,50 €')).toBeCloseTo(12.5, 10);
    expect(decimalOrZero('12,50 €')).toBe(0);
  });
});
