/**
 * Display helpers for payment requests. Pure functions, no React.
 *
 * Amounts arrive from the server as decimal strings ("12345.60") and are never
 * turned into floating-point numbers: they are only re-punctuated for display.
 * Unknown is shown as a dash and never as zero.
 */

/** "12345.6" -> "12 345,60" (Bulgarian grouping and decimal comma). Null or junk -> "—". */
export function formatAmount(value: string | null | undefined, places = 2): string {
  if (value === null || value === undefined || value === '') return '—';
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return '—';
  const [, sign, whole, frac = ''] = match;
  const grouped = whole!.replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0');
  const decimals = (frac + '0'.repeat(places)).slice(0, places);
  return `${sign}${grouped}${places > 0 ? `,${decimals}` : ''}`;
}

/** ISO date "2026-03-05" -> "05.03.2026"; anything else unchanged. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[3]}.${m[2]}.${m[1]}` : iso;
}

/** What an engineer typed into a money box, normalised for the server, or null when it is not a number. */
export function normaliseAmountInput(text: string): string | null {
  let s = text.replace(/[\s\u00a0\u202f']/g, '').replace(/(eur|€|лв\.?)/gi, '');
  if (!s) return null;
  let negative = false;
  if (s.startsWith('-')) {
    negative = true;
    s = s.slice(1);
  }
  if (!/^[0-9.,]+$/.test(s)) return null;
  const lastDot = s.lastIndexOf('.');
  const lastComma = s.lastIndexOf(',');
  if (lastDot >= 0 && lastComma >= 0) {
    const dec = lastDot > lastComma ? '.' : ',';
    const thou = dec === '.' ? ',' : '.';
    s = s.split(thou).join('');
    if (s.split(dec).length > 2) return null;
    s = s.replace(dec, '.');
  } else if (lastDot >= 0 || lastComma >= 0) {
    const sep = lastDot >= 0 ? '.' : ',';
    const parts = s.split(sep);
    if (parts.length > 2) {
      if (!parts.slice(1).every((p) => p.length === 3)) return null;
      s = parts.join('');
    } else if (parts[1]!.length === 3) {
      s = parts.join('');
    } else if (parts[1]!.length >= 1 && parts[1]!.length <= 2) {
      s = `${parts[0]}.${parts[1]}`;
    } else {
      return null;
    }
  }
  return `${negative ? '-' : ''}${s}`;
}

/** Stable key for one confirmation attempt, kept while the same version is being confirmed. */
export function newIdempotencyKey(requestId: string, version: number): string {
  const random =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID().replace(/-/g, '')
      : Math.random().toString(16).slice(2) + Date.now().toString(16);
  return `${requestId.replace(/-/g, '').slice(0, 12)}-v${version}-${random.slice(0, 16)}`;
}
