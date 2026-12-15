// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * Pure tree helpers for the firm activity catalogue.
 */

import { fmtList } from '@/shared/lib/formatters';
import type { PMActivity } from './api';

export interface ActivityTreeNode {
  activity: PMActivity;
  depth: number;
  children: ActivityTreeNode[];
  siblingIds: string[];
  siblingIndex: number;
}

export interface FlattenedActivityRow {
  node: ActivityTreeNode;
  hasChildren: boolean;
  isCollapsed: boolean;
}

function sortActivities(items: PMActivity[]): PMActivity[] {
  return [...items].sort((a, b) => {
    if (a.sort_order !== b.sort_order) return a.sort_order - b.sort_order;
    return a.code.localeCompare(b.code, undefined, { numeric: true });
  });
}

/**
 * Build a hierarchical forest from a flat list of activities.
 * Any activity whose `parent_id` is absent from the input set is placed at root
 * level so no node is ever hidden when viewing a filtered subset.
 */
export function buildActivityTree(activities: PMActivity[]): ActivityTreeNode[] {
  const byId = new Map<string, PMActivity>();
  for (const item of activities) {
    byId.set(item.id, item);
  }

  const childrenMap = new Map<string | null, PMActivity[]>();
  for (const item of activities) {
    const parentKey = item.parent_id && byId.has(item.parent_id) ? item.parent_id : null;
    const bucket = childrenMap.get(parentKey);
    if (bucket) {
      bucket.push(item);
    } else {
      childrenMap.set(parentKey, [item]);
    }
  }

  const visited = new Set<string>();

  function buildLevel(parentKey: string | null, depth: number): ActivityTreeNode[] {
    const siblings = sortActivities(childrenMap.get(parentKey) ?? []);
    const siblingIds = siblings.map((s) => s.id);
    const nodes: ActivityTreeNode[] = [];
    for (let i = 0; i < siblings.length; i += 1) {
      const activity = siblings[i]!;
      if (visited.has(activity.id)) continue;
      visited.add(activity.id);
      const children = buildLevel(activity.id, depth + 1);
      nodes.push({
        activity,
        depth,
        children,
        siblingIds,
        siblingIndex: i,
      });
    }
    return nodes;
  }

  return buildLevel(null, 0);
}

/**
 * Flatten the tree into visible rows respecting collapsed branches and search text.
 * When `searchQuery` is non-empty, matching nodes and all of their ancestors are
 * shown (expanded) so the hierarchy remains legible.
 */
export function flattenActivityTree(
  roots: ActivityTreeNode[],
  collapsedIds: ReadonlySet<string>,
  searchQuery: string,
): FlattenedActivityRow[] {
  const needle = searchQuery.trim().toLocaleLowerCase();
  const rows: FlattenedActivityRow[] = [];

  if (!needle) {
    const walk = (nodes: ActivityTreeNode[]) => {
      for (const node of nodes) {
        const hasChildren = node.children.length > 0;
        const isCollapsed = hasChildren && collapsedIds.has(node.activity.id);
        rows.push({ node, hasChildren, isCollapsed });
        if (hasChildren && !isCollapsed) {
          walk(node.children);
        }
      }
    };
    walk(roots);
    return rows;
  }

  const filterAndCollect = (nodes: ActivityTreeNode[]): boolean => {
    let anyMatched = false;
    for (const node of nodes) {
      const selfMatches =
        node.activity.code.toLocaleLowerCase().includes(needle) ||
        node.activity.name.toLocaleLowerCase().includes(needle);
      const insertAt = rows.length;
      const childMatched = filterAndCollect(node.children);
      if (selfMatches || childMatched) {
        rows.splice(insertAt, 0, {
          node,
          hasChildren: node.children.length > 0,
          isCollapsed: false,
        });
        anyMatched = true;
      }
    }
    return anyMatched;
  };

  filterAndCollect(roots);
  return rows;
}

/**
 * Collect `rootId` and all of its descendants so move-parent selectors cannot
 * create a cycle.
 */
export function collectDescendantIds(activities: PMActivity[], rootId: string): Set<string> {
  const childrenByParent = new Map<string, string[]>();
  for (const act of activities) {
    if (!act.parent_id) continue;
    const list = childrenByParent.get(act.parent_id);
    if (list) list.push(act.id);
    else childrenByParent.set(act.parent_id, [act.id]);
  }
  const blocked = new Set<string>([rootId]);
  const stack = [rootId];
  while (stack.length > 0) {
    const current = stack.pop()!;
    for (const childId of childrenByParent.get(current) ?? []) {
      if (!blocked.has(childId)) {
        blocked.add(childId);
        stack.push(childId);
      }
    }
  }
  return blocked;
}

/**
 * Swap an item at `index` with its neighbour in `orderedIds`.
 * Returns `null` when the move would go out of bounds.
 */
export function swapAdjacentIds(
  orderedIds: readonly string[],
  index: number,
  direction: 'up' | 'down',
): string[] | null {
  const target = direction === 'up' ? index - 1 : index + 1;
  if (index < 0 || index >= orderedIds.length || target < 0 || target >= orderedIds.length) {
    return null;
  }
  const next = [...orderedIds];
  const current = next[index]!;
  next[index] = next[target]!;
  next[target] = current;
  return next;
}

/**
 * Resolve `replaced_by` UUIDs into human-readable activity codes when available.
 */
export function formatReplacedBy(
  replacedBy: string[] | null | undefined,
  byId: ReadonlyMap<string, PMActivity>,
): string {
  if (!replacedBy || replacedBy.length === 0) return '';
  return fmtList(
    replacedBy.map((id) => {
      const target = byId.get(id);
      return target ? `${target.code} (${target.name})` : id;
    }),
  );
}
