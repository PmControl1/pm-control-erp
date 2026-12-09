/**
 * Labels for evidence entries in the reader's language.
 *
 * An activity-log entry's kind is a stored event name such as
 * ``boq.boq.created``. Looked up whole it matched no key, and the fallback
 * painted "Boq.Boq.Created" in the Bulgarian UI (AUD-079). It is labelled by
 * the action it records (its last segment) instead, and the entity it acted
 * upon, which the server now sends apart, stands in for the missing title.
 */
import type { TFunction } from 'i18next';
import type { EvidenceEntry } from './types';

export function humanize(token: string): string {
  return (token || '')
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .trim();
}

/** The badge for an entry's kind: a change-family kind, or an event's action. */
export function kindLabel(t: TFunction, kind: string): string {
  const code = kind || '';
  const token = code.includes('.') ? code.slice(code.lastIndexOf('.') + 1) : code;
  return t(`claims_evidence.kind.${token}`, { defaultValue: humanize(token) });
}

/** The line of text for an entry: its title, else what an activity acted upon. */
export function entryText(t: TFunction, entry: EvidenceEntry): string {
  if (entry.title) return entry.title;
  if (entry.entity_type) {
    // Stored as "boq" or namespaced as "boq.boq" / "procurement.po".
    const entity = entry.entity_type.slice(entry.entity_type.lastIndexOf('.') + 1);
    return t(`claims_evidence.entity.${entity}`, { defaultValue: humanize(entity) });
  }
  return kindLabel(t, entry.kind);
}
