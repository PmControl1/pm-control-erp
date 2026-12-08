/**
 * AUD-091: every visible row of the file list fetched its own tags, so opening
 * a 71-file folder fired 60 `/file-tags/by-file/` requests at the same moment.
 * Calls made in the same tick now go out together, one request per hundred
 * files, and each caller still gets its own file's tags.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/shared/lib/api', () => ({ apiGet: vi.fn(), apiPost: vi.fn(), apiDelete: vi.fn(), apiPatch: vi.fn() }));

import { apiGet } from '@/shared/lib/api';
import { fetchTagsForFile } from '../api';

const tag = (id: string) => ({ id, name: id, display_name: id, color: '#000', project_id: 'p', assignment_count: 1 });

afterEach(() => vi.mocked(apiGet).mockReset());

describe('tags for the rows of a folder', () => {
  it('are fetched in one request, and each row gets its own', async () => {
    vi.mocked(apiGet).mockImplementation(async (path: string) => {
      const files = new URL(path, 'http://x').searchParams.get('files')!.split(',');
      return Object.fromEntries(files.map((key) => [key, key === 'document:d1' ? [tag('urgent')] : []]));
    });

    const answers = await Promise.all([
      fetchTagsForFile('p', 'document', 'd1'),
      fetchTagsForFile('p', 'photo', 'p1'),
      fetchTagsForFile('p', 'document', 'd2'),
    ]);

    expect(vi.mocked(apiGet)).toHaveBeenCalledTimes(1);
    expect(String(vi.mocked(apiGet).mock.calls[0]![0])).toContain('/by-files/');
    expect(answers.map((tags) => tags.map((t) => t.id))).toEqual([['urgent'], [], []]);
  });

  it('sends a 250-file folder in three requests', async () => {
    vi.mocked(apiGet).mockResolvedValue({});
    await Promise.all(Array.from({ length: 250 }, (_, i) => fetchTagsForFile('p', 'document', `d${i}`)));
    expect(vi.mocked(apiGet)).toHaveBeenCalledTimes(3);
  });

  it('fails each caller when the request fails', async () => {
    vi.mocked(apiGet).mockRejectedValue(new Error('offline'));
    await expect(fetchTagsForFile('p', 'document', 'd1')).rejects.toThrow('offline');
  });
});
