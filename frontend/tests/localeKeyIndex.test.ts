/**
 * The production locale packer (vite.locale-key-index.ts) rebuilds exactly the
 * catalogue it packed (AUD-017).
 *
 * To keep the image build within a Docker Desktop VM, the packed values now
 * reach Rollup as one JSON string instead of an array literal of 58 000
 * strings. This evaluates the module the packer emits, with the shared key
 * list, and compares the result with the source catalogue: same keys, same
 * values, nothing for a key the language does not define.
 */
import { describe, expect, it } from 'vitest';
import { packCatalogue } from '../vite.locale-key-index';

function load(code: string, keys: string[]): { translation: Record<string, string> } {
  const body = code
    .replace(/^import K from '[^']+';$/m, '')
    .replace('export default { translation };', 'return { translation };');
  return new Function('K', body)(keys) as { translation: Record<string, string> };
}

describe('packCatalogue', () => {
  const keys = ['a.first', 'b.quote', 'c.unicode', 'd.missing', 'e.last'];
  const catalogue = {
    'a.first': 'Първи',
    'b.quote': 'He said "go" \\ then </script> left',
    'c.unicode': 'Emoji 🏗 and   line separator',
    'e.last': '',
  };

  it('rebuilds the same catalogue', () => {
    expect(load(packCatalogue(keys, catalogue), keys).translation).toEqual(catalogue);
  });

  it('hands Rollup one string literal, not an array of strings', () => {
    const code = packCatalogue(keys, catalogue);
    expect(code).toContain('\nconst V = JSON.parse("');
    expect(code).toContain('");\nconst translation = {};');
    expect(code).not.toContain('const V = [');
  });

  it('leaves out keys the language does not define', () => {
    const { translation } = load(packCatalogue(keys, { 'a.first': 'x' }), keys);
    expect(translation).toEqual({ 'a.first': 'x' });
    expect('d.missing' in translation).toBe(false);
  });
});
