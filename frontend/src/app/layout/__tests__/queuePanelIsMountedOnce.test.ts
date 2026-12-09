/**
 * AUD-087: the floating queue panel was mounted at the root (App.tsx) and
 * again inside AppLayout, so on every page with the layout each queue was
 * drawn twice, one panel stacked on the other, and clicks hit the top copy.
 * The panel reads one global store, so one mount serves every route.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = resolve(__dirname, '..', '..', '..');

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === 'node_modules' || name === '__tests__' ? [] : sources(path);
    return /\.tsx$/.test(name) && !/\.test\.tsx$/.test(name) ? [path] : [];
  });
}

describe('the floating queue panel', () => {
  it('is mounted exactly once in the app', () => {
    const mounts = sources(SRC).flatMap((file) =>
      (readFileSync(file, 'utf-8').match(/<FloatingQueuePanel\b/g) ?? []).map(() => relative(SRC, file)),
    );
    expect(mounts).toEqual(['app/App.tsx']);
  });
});
