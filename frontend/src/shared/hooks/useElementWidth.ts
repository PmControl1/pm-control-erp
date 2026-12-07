// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * The rendered width of an element, kept current as it resizes.
 *
 * For layouts that have to fit the space they are given rather than the
 * window: a pane between two side panels is narrow on a wide screen. Answers
 * 0 until the first measurement, and always where ``ResizeObserver`` is
 * missing (jsdom), so a caller treats 0 as "unknown, lay out in full".
 */

import { useEffect, useState, type RefObject } from 'react';

export function useElementWidth(ref: RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect;
      if (box) setWidth(Math.round(box.width));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [ref]);

  return width;
}
