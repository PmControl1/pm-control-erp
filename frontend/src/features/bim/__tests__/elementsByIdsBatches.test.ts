import { afterEach, describe, expect, it, vi } from 'vitest';
import { chunkElementIds, ELEMENTS_BY_IDS_LIMIT, fetchBIMElementsByIds } from '../api';

afterEach(() => vi.unstubAllGlobals());

describe('elements by ids', () => {
  it('asks for more than a hundred elements in batches and returns them all', async () => {
    const ids = Array.from({ length: 108 }, (_, i) => `e${i}`);
    const fetchMock = vi.fn(async (_url: string, init: RequestInit) => {
      const asked = (JSON.parse(String(init.body)) as { element_ids: string[] }).element_ids;
      // The endpoint's own rule: above the limit it answers with nothing.
      const items = asked.length > ELEMENTS_BY_IDS_LIMIT ? [] : asked.map((id) => ({ id }));
      return new Response(JSON.stringify({ items, total: items.length, offset: 0, limit: items.length }), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);
    const result = await fetchBIMElementsByIds('model', ids);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.items.map((item) => item.id)).toEqual(ids);
    expect(result.total).toBe(108);
  });

  it('keeps a small selection to one request', () => {
    expect(chunkElementIds(['a', 'b'])).toEqual([['a', 'b']]);
    expect(chunkElementIds([])).toEqual([]);
    expect(chunkElementIds(Array.from({ length: 201 }, String)).map((chunk) => chunk.length)).toEqual([100, 100, 1]);
  });
});
