/**
 * The BIM page's conversion overlay and upload panel fit their space (AUD-090).
 *
 * The conversion overlay centred its content with `justify-center` in a
 * full-height box. On a short window (a 1366x768 laptop leaves the viewer
 * about 460 px) the content ran under the PDF banner at the top, and under
 * the app's status cards fixed bottom-right when the window is narrower, and
 * it could not scroll, so the covered buttons stayed covered. The "Качване на
 * модел" panel showed a long staged file name as one unbreakable line that ran
 * past the panel's edge, and so did the element-data and geometry badges.
 *
 * jsdom lays nothing out, so this pins the layout contract that fixes both;
 * the PR shows the same markup measured in headless Chromium before and after.
 */

import { describe, expect, it } from 'vitest';

import source from '../BIMPage.tsx?raw';

const overlay = source.slice(source.indexOf('function NonReadyOverlay('));
// The overlay's main markup, from the box that holds it to its content column.
const at = overlay.indexOf('data-testid="bim-nonready-overlay"');
const overlayReturn = at < 0 ? overlay.slice(0, 4000) : overlay.slice(Math.max(0, at - 400), at + 400);

describe('the conversion overlay', () => {
  it('scrolls instead of spilling out of both ends', () => {
    expect(overlayReturn).toContain('className="h-full overflow-y-auto bg-surface-secondary flex flex-col"');
    expect(overlayReturn).not.toContain('items-center justify-center h-full');
  });

  it('centres with auto margins and keeps clear of the banners and status cards', () => {
    expect(overlayReturn).toMatch(/className="m-auto [^"]*\bpt-14\b[^"]*\bpb-16\b/);
  });
});

describe('the upload panel', () => {
  it('lets a long staged file name wrap inside the panel, with the full name on hover', () => {
    const names = [...source.matchAll(/<p className="([^"]*)"( title=\{file\.name\})?>\{file\.name\}<\/p>/g)];
    expect(names.length).toBe(2);
    for (const [, classes, title] of names) {
      expect(classes).toContain('[overflow-wrap:anywhere]');
      expect(classes).toContain('max-w-full');
      expect(title).toBeTruthy();
    }
  });

  it('truncates the element-data and geometry file names inside their badges', () => {
    for (const name of ['dataFile', 'geometryFile']) {
      expect(source).toContain(`<span className="truncate min-w-0" title={${name}.name}>{${name}.name}</span>`);
      expect(source).not.toContain(`<Badge variant="blue" size="sm">{${name}.name}</Badge>`);
    }
  });
});
