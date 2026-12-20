import { describe, expect, it } from 'vitest';

import { formatAmount, formatDate, newIdempotencyKey, normaliseAmountInput } from './format';

describe('formatAmount', () => {
  it('groups thousands with a non-breaking space and uses a decimal comma', () => {
    expect(formatAmount('1234567.5')).toBe('1\u00a0234\u00a0567,50');
    expect(formatAmount('-12')).toBe('-12,00');
    expect(formatAmount('0.00')).toBe('0,00');
  });

  it('never shows unknown as zero', () => {
    expect(formatAmount(null)).toBe('—');
    expect(formatAmount('')).toBe('—');
    expect(formatAmount('abc')).toBe('—');
  });
});

describe('normaliseAmountInput', () => {
  it.each([
    ['1 234,56', '1234.56'],
    ['1.234,56', '1234.56'],
    ['1,234.56', '1234.56'],
    ['12,5', '12.5'],
    ['1.234', '1234'],
    ['-500,00', '-500.00'],
    ['2 000 €', '2000'],
  ])('%s -> %s', (input, expected) => {
    expect(normaliseAmountInput(input)).toBe(expected);
  });

  it.each(['', 'abc', '1,2,3', '1.2345'])('refuses %s', (input) => {
    expect(normaliseAmountInput(input)).toBeNull();
  });
});

describe('formatDate and idempotency keys', () => {
  it('shows ISO dates the Bulgarian way', () => {
    expect(formatDate('2026-03-05')).toBe('05.03.2026');
    expect(formatDate('')).toBe('');
  });

  it('makes keys long enough for the server and distinct per attempt', () => {
    const a = newIdempotencyKey('0e1a2b3c-0000-4000-8000-000000000000', 3);
    const b = newIdempotencyKey('0e1a2b3c-0000-4000-8000-000000000000', 3);
    expect(a.length).toBeGreaterThanOrEqual(8);
    expect(a.length).toBeLessThanOrEqual(80);
    expect(a).toContain('-v3-');
    expect(a).not.toBe(b);
  });
});
