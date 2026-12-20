/**
 * Every server code the screen shows, turned into words through literal keys.
 *
 * Written as explicit tables rather than `t(\`iskania.x.${code}\`)` so each key
 * is visible to the i18n tooling, and an unknown code falls back to a neutral
 * sentence instead of a raw key.
 */

import type { TFunction } from 'i18next';

type P = Record<string, string>;

export function docTypeLabel(t: TFunction, type: string): string {
  const map: Record<string, () => string> = {
    invoice: () => t('iskania.doc.invoice', { defaultValue: 'Invoice' }),
    invoice_continuation: () => t('iskania.doc.invoice_continuation', { defaultValue: 'Invoice, next page' }),
    credit_note: () => t('iskania.doc.credit_note', { defaultValue: 'Credit note' }),
    protocol: () => t('iskania.doc.protocol', { defaultValue: 'Protocol / act' }),
    settlement_22: () => t('iskania.doc.settlement_22', { defaultValue: 'Settlement sheet' }),
    handwritten_version: () => t('iskania.doc.handwritten_version', { defaultValue: 'Corrected protocol' }),
    existing_cover: () => t('iskania.doc.existing_cover', { defaultValue: 'Earlier cover' }),
    supporting: () => t('iskania.doc.supporting', { defaultValue: 'Supporting page' }),
  };
  return (map[type] ?? (() => t('iskania.doc.unknown', { defaultValue: 'Unclassified page' })))();
}

export function requestStatusLabel(t: TFunction, status: string): string {
  const map: Record<string, () => string> = {
    draft: () => t('iskania.rstatus.draft', { defaultValue: 'Draft' }),
    needs_review: () => t('iskania.rstatus.needs_review', { defaultValue: 'Needs review' }),
    ready: () => t('iskania.rstatus.ready', { defaultValue: 'Ready to confirm' }),
    issued: () => t('iskania.rstatus.issued', { defaultValue: 'Issued' }),
    reopened: () => t('iskania.rstatus.reopened', { defaultValue: 'Reopened for correction' }),
    cancelled: () => t('iskania.rstatus.cancelled', { defaultValue: 'Cancelled' }),
  };
  return (map[status] ?? (() => status))();
}

export function batchStatusLabel(t: TFunction, status: string): string {
  const map: Record<string, () => string> = {
    queued: () => t('iskania.bstatus.queued', { defaultValue: 'Waiting' }),
    processing: () => t('iskania.bstatus.processing', { defaultValue: 'Reading documents' }),
    review: () => t('iskania.bstatus.review', { defaultValue: 'Ready for review' }),
    failed: () => t('iskania.bstatus.failed', { defaultValue: 'Failed' }),
    cancelled: () => t('iskania.bstatus.cancelled', { defaultValue: 'Cancelled' }),
  };
  return (map[status] ?? (() => status))();
}

export function outputStatusLabel(t: TFunction, status: string): string {
  const map: Record<string, () => string> = {
    pending: () => t('iskania.ostatus.pending', { defaultValue: 'Pending' }),
    done: () => t('iskania.ostatus.done', { defaultValue: 'Done' }),
    failed: () => t('iskania.ostatus.failed', { defaultValue: 'Failed' }),
    blocked: () => t('iskania.ostatus.blocked', { defaultValue: 'Blocked' }),
    disabled: () => t('iskania.ostatus.disabled', { defaultValue: 'Not used' }),
    awaiting: () => t('iskania.ostatus.awaiting', { defaultValue: 'Waiting for a manager' }),
  };
  return (map[status] ?? (() => status))();
}

export function sourceLabel(t: TFunction, kind: string | undefined): string {
  const map: Record<string, () => string> = {
    read_a: () => t('iskania.source.read_a', { defaultValue: 'Reading A' }),
    read_b: () => t('iskania.source.read_b', { defaultValue: 'Reading B' }),
    'read_a+read_b': () => t('iskania.source.both', { defaultValue: 'Readings A and B agree' }),
    engineer: () => t('iskania.source.engineer', { defaultValue: 'Entered by engineer' }),
    profile: () => t('iskania.source.profile', { defaultValue: 'From project settings' }),
    computed: () => t('iskania.source.computed', { defaultValue: 'Calculated' }),
    conflict: () => t('iskania.source.conflict', { defaultValue: 'Readings disagree' }),
  };
  return (map[kind ?? ''] ?? (() => t('iskania.source.none', { defaultValue: 'No source' })))();
}

export function fieldLabel(t: TFunction, name: string): string {
  const map: Record<string, () => string> = {
    supplier_name: () => t('iskania.field.supplier_name', { defaultValue: 'Supplier' }),
    supplier_eik: () => t('iskania.field.supplier_eik', { defaultValue: 'Supplier company ID (ЕИК)' }),
    invoice_number: () => t('iskania.field.invoice_number', { defaultValue: 'Invoice number' }),
    invoice_date: () => t('iskania.field.invoice_date', { defaultValue: 'Invoice date' }),
    service_date: () => t('iskania.field.service_date', { defaultValue: 'Tax event date' }),
    client_name: () => t('iskania.field.client_name', { defaultValue: 'Client' }),
    client_eik: () => t('iskania.field.client_eik', { defaultValue: 'Client company ID (ЕИК)' }),
    act_numbers: () => t('iskania.field.act_numbers', { defaultValue: 'Act / protocol numbers' }),
    period_from: () => t('iskania.field.period_from', { defaultValue: 'Period from' }),
    period_to: () => t('iskania.field.period_to', { defaultValue: 'Period to' }),
    description: () => t('iskania.field.description', { defaultValue: 'Description' }),
    budget_article: () => t('iskania.field.budget_article', { defaultValue: 'Budget article' }),
    payment_type: () => t('iskania.field.payment_type', { defaultValue: 'Payment type' }),
    requester: () => t('iskania.field.requester', { defaultValue: 'Requested by' }),
    subproject: () => t('iskania.field.subproject', { defaultValue: 'Subproject' }),
    currency: () => t('iskania.field.currency', { defaultValue: 'Currency' }),
    work_gross: () => t('iskania.field.work_gross', { defaultValue: 'Work before discount' }),
    discount: () => t('iskania.field.discount', { defaultValue: 'Discount' }),
    work_amount: () => t('iskania.field.work_amount', { defaultValue: 'Work after discounts' }),
    work_amount_effective: () => t('iskania.field.work_amount_effective', { defaultValue: 'Work (used)' }),
    advance_applied: () => t('iskania.field.advance_applied', { defaultValue: 'Advance deducted' }),
    retention: () => t('iskania.field.retention', { defaultValue: 'Guarantee / retention' }),
    printed_tax_base: () => t('iskania.field.printed_tax_base', { defaultValue: 'Tax base on the invoice' }),
    printed_vat: () => t('iskania.field.printed_vat', { defaultValue: 'VAT on the invoice' }),
    printed_gross: () => t('iskania.field.printed_gross', { defaultValue: 'Invoice total' }),
    printed_payable: () => t('iskania.field.printed_payable', { defaultValue: 'Printed amount due' }),
    tax_base: () => t('iskania.field.tax_base', { defaultValue: 'Tax base' }),
    vat_amount: () => t('iskania.field.vat_amount', { defaultValue: 'VAT 20%' }),
    invoice_gross: () => t('iskania.field.invoice_gross', { defaultValue: 'Invoice gross' }),
    payable: () => t('iskania.field.payable', { defaultValue: 'Total for payment' }),
    vat_rate: () => t('iskania.field.vat_rate', { defaultValue: 'VAT rate' }),
    adjustments: () => t('iskania.field.adjustments', { defaultValue: 'Bonuses and penalties' }),
    pages: () => t('iskania.field.pages', { defaultValue: 'Pages' }),
  };
  return (map[name] ?? (() => name))();
}

/** Readable name of a register column field (the key stays visible beside it in settings). */
export function registerFieldLabel(t: TFunction, key: string): string {
  const aliases: Record<string, string> = {
    client: 'client_name',
    supplier: 'supplier_name',
    advance: 'advance_applied',
    guarantee: 'retention',
    bonus_penalty: 'adjustments',
  };
  if (key === 'request_number') return t('iskania.register.col_number', { defaultValue: 'Request №' });
  return fieldLabel(t, aliases[key] ?? key);
}

/** One sentence for a disagreement or blocker, with its values filled in. */
export function disagreementText(t: TFunction, code: string, field: string, params: P): string {
  const f = field ? fieldLabel(t, field) : '';
  const map: Record<string, () => string> = {
    a_b_mismatch: () =>
      t('iskania.dis.a_b_mismatch', { defaultValue: '{{field}}: reading A found {{a}}, reading B found {{b}}.', field: f, a: params.a, b: params.b }),
    unparseable_amount: () =>
      t('iskania.dis.unparseable_amount', { defaultValue: '{{field}}: "{{raw}}" is not a readable amount.', field: f, raw: params.raw }),
    retention_confirm: () =>
      t('iskania.dis.retention_confirm', { defaultValue: 'Confirm the retention of {{retention}} before it is deducted.', retention: params.retention }),
    retention_already_deducted: () =>
      t('iskania.dis.retention_already_deducted', { defaultValue: 'The invoice total already has the retention taken off; deducting it again would take it twice.' }),
    retention_already_deducted_reading: () =>
      t('iskania.dis.retention_already_deducted_reading', { defaultValue: 'Reading B says the invoice total already has the retention taken off.' }),
    corrected_version_count: () =>
      t('iskania.dis.corrected_version_count', { defaultValue: 'A protocol appears twice and the work may be counted twice. Check the work amount.' }),
    reading_concern: () => t('iskania.dis.reading_concern', { defaultValue: 'Reading B notes: {{text}}', text: params.text }),
    read_b_truncated: () =>
      t('iskania.dis.read_b_truncated', { defaultValue: 'Too many pages for one money reading; check the amounts against all pages.' }),
    date_mismatch: () =>
      t('iskania.dis.date_mismatch', {
        defaultValue: 'Invoice date {{issue_date}} and tax event date {{service_date}} differ. Check which one the register needs.',
        issue_date: params.issue_date,
        service_date: params.service_date,
      }),
    existing_cover: () =>
      t('iskania.dis.existing_cover', { defaultValue: 'An earlier cover was uploaded with these documents. Compare it; it is not reused.' }),
    existing_cover_mismatch: () =>
      t('iskania.dis.existing_cover_mismatch', {
        defaultValue: 'The earlier cover names {{cover}}, the documents name {{documents}}.',
        cover: params.cover,
        documents: params.documents,
      }),
    unknown_value: () => t('iskania.dis.unknown_value', { defaultValue: '{{field}} could not be read. Enter it, or mark it as not present.', field: f }),
    discount_inconsistent: () =>
      t('iskania.dis.discount_inconsistent', {
        defaultValue: 'Work after discounts should be {{expected}} but {{found}} is entered. The discount may already be taken.',
        expected: params.expected,
        found: params.found,
      }),
    advance_exceeds_work: () =>
      t('iskania.dis.advance_exceeds_work', { defaultValue: 'The advance ({{advance}}) is larger than the work ({{work}}).', advance: params.advance, work: params.work }),
    vat_rate_nonstandard: () =>
      t('iskania.dis.vat_rate_nonstandard', { defaultValue: 'VAT rate {{rate}}% is outside the standard 20% this version issues.', rate: params.rate }),
    negative_payable: () => t('iskania.dis.negative_payable', { defaultValue: 'The total for payment is negative ({{payable}}).', payable: params.payable }),
    printed_mismatch: () =>
      t('iskania.dis.printed_mismatch', {
        defaultValue: '{{field}}: printed {{printed}}, calculated {{computed}}.',
        field: f,
        printed: params.printed,
        computed: params.computed,
      }),
    missing_field: () => t('iskania.dis.missing_field', { defaultValue: '{{field}} is missing.', field: f }),
    budget_article_not_configured: () =>
      t('iskania.dis.budget_article_not_configured', { defaultValue: 'Budget article {{value}} is not in this project’s list.', value: params.value }),
    payment_type_not_configured: () =>
      t('iskania.dis.payment_type_not_configured', { defaultValue: 'Payment type {{value}} is not configured for this project.', value: params.value }),
    client_mismatch: () =>
      t('iskania.dis.client_mismatch', { defaultValue: 'Client ЕИК {{value}} is not an approved client of this project.', value: params.value }),
    currency_not_supported: () =>
      t('iskania.dis.currency_not_supported', { defaultValue: 'Currency {{value}} is not supported yet.', value: params.value }),
    manual_review: () => {
      const reasons: Record<string, () => string> = {
        credit_note: () => t('iskania.manual.credit_note', { defaultValue: 'a credit note' }),
        grouped_invoices: () => t('iskania.manual.grouped_invoices', { defaultValue: 'several invoices in one request' }),
        currency: () => t('iskania.manual.currency', { defaultValue: 'another currency' }),
        vat_treatment: () => t('iskania.manual.vat_treatment', { defaultValue: 'another VAT treatment' }),
      };
      return t('iskania.dis.manual_review', {
        defaultValue: 'Manual review: {{reason}} is outside what this version issues.',
        reason: (reasons[field] ?? (() => field))(),
      });
    },
    corrected_version: () =>
      t('iskania.dis.corrected_version', { defaultValue: 'A corrected protocol is attached with its original. The work counts once.' }),
    handwritten_amendments: () =>
      t('iskania.dis.handwritten_amendments', { defaultValue: 'Figures were changed by hand. Check them against the scan.' }),
    single_invoice_attach: () =>
      t('iskania.dis.single_invoice_attach', { defaultValue: 'Pages were attached because this is the only invoice in the upload. Check they belong.' }),
    no_pages: () => t('iskania.dis.no_pages', { defaultValue: 'No page is included.' }),
    no_invoice_page: () => t('iskania.dis.no_invoice_page', { defaultValue: 'No invoice page is included.' }),
    ambiguous_page: () =>
      t('iskania.dis.ambiguous_page', { defaultValue: 'Page {{page}} could belong here or to another request. Assign or exclude it.', page: params.page }),
    duplicate_invoice: () =>
      t('iskania.dis.duplicate_invoice', { defaultValue: 'This invoice is already in request {{request}}.', request: params.request }),
  };
  return (map[code] ?? (() => t('iskania.dis.other', { defaultValue: 'Check this item: {{code}}', code })))();
}

export function pageReasonLabel(t: TFunction, reason: string): string {
  const map: Record<string, () => string> = {
    unclassified: () => t('iskania.reason.unclassified', { defaultValue: 'Not recognised' }),
    ambiguous: () => t('iskania.reason.ambiguous', { defaultValue: 'Could belong to more than one request' }),
    no_invoice: () => t('iskania.reason.no_invoice', { defaultValue: 'No invoice to belong to' }),
    existing_cover: () => t('iskania.reason.existing_cover', { defaultValue: 'Earlier cover, kept for comparison' }),
    existing_cover_unmatched: () => t('iskania.reason.existing_cover_unmatched', { defaultValue: 'Earlier cover without a matching invoice' }),
    duplicate_copy: () => t('iskania.reason.duplicate_copy', { defaultValue: 'Second copy of a page already included' }),
    moved_by_engineer: () => t('iskania.reason.moved_by_engineer', { defaultValue: 'Set aside by the engineer' }),
    not_processed: () => t('iskania.reason.not_processed', { defaultValue: 'Not read yet' }),
  };
  return (map[reason] ?? (() => reason))();
}

export function batchErrorText(t: TFunction, code: string | null): string {
  const map: Record<string, () => string> = {
    key_rejected: () => t('iskania.berror.key_rejected', { defaultValue: 'The server’s API key was rejected. An administrator has to replace it.' }),
    model_not_found: () => t('iskania.berror.model_not_found', { defaultValue: 'The configured model was not found.' }),
    rate_limited: () => t('iskania.berror.rate_limited', { defaultValue: 'The reading service is busy. Try again in a few minutes.' }),
    overloaded: () => t('iskania.berror.overloaded', { defaultValue: 'The reading service is overloaded. Try again in a few minutes.' }),
    api_unavailable: () => t('iskania.berror.api_unavailable', { defaultValue: 'The reading service is unavailable. Try again later.' }),
    timeout: () => t('iskania.berror.timeout', { defaultValue: 'The reading took too long. Try again.' }),
    network: () => t('iskania.berror.network', { defaultValue: 'The reading service could not be reached.' }),
    truncated: () => t('iskania.berror.truncated', { defaultValue: 'The answer was too long. Upload fewer pages at once.' }),
    refusal: () => t('iskania.berror.refusal', { defaultValue: 'The pages could not be read automatically. Enter them by hand.' }),
    page_coverage: () => t('iskania.berror.page_coverage', { defaultValue: 'Not every page was accounted for. Try again.' }),
    too_large: () => t('iskania.berror.too_large', { defaultValue: 'The pages are too large to read in one go. Upload fewer at once.' }),
  };
  return (map[code ?? ''] ?? (() => t('iskania.berror.other', { defaultValue: 'Processing failed. You can try again.' })))();
}

export function readinessLabel(t: TFunction, code: string): string {
  const map: Record<string, () => string> = {
    not_configured: () => t('iskania.ready.not_configured', { defaultValue: 'Not configured yet' }),
    display_name: () => t('iskania.ready.display_name', { defaultValue: 'Display name' }),
    clients: () => t('iskania.ready.clients', { defaultValue: 'Approved client with ЕИК' }),
    budget_codes: () => t('iskania.ready.budget_codes', { defaultValue: 'Budget articles' }),
    approvers: () => t('iskania.ready.approvers', { defaultValue: 'Approval names' }),
    requester: () => t('iskania.ready.requester', { defaultValue: 'Requester' }),
    template: () => t('iskania.ready.template', { defaultValue: 'Register workbook' }),
    register_columns: () => t('iskania.ready.register_columns', { defaultValue: 'Register columns' }),
    verification: () => t('iskania.ready.verification', { defaultValue: 'Sample checked by an administrator' }),
  };
  return (map[code] ?? (() => code))();
}

export function outputErrorText(t: TFunction, code: string | null | undefined): string {
  const map: Record<string, () => string> = {
    no_template: () => t('iskania.oerror.no_template', { defaultValue: 'The project has no register workbook.' }),
    mapping_not_verified: () =>
      t('iskania.oerror.mapping_not_verified', { defaultValue: 'The register mapping is not verified yet. The request is kept; the export waits.' }),
    mapping_incomplete: () => t('iskania.oerror.mapping_incomplete', { defaultValue: 'The register mapping is missing the work amount column.' }),
    register_full: () => t('iskania.oerror.register_full', { defaultValue: 'The register has no supported empty row left.' }),
    header_mismatch: () => t('iskania.oerror.header_mismatch', { defaultValue: 'The register headers do not match the verified layout.' }),
    formula_missing: () => t('iskania.oerror.formula_missing', { defaultValue: 'A protected formula is missing on the next row.' }),
    verification_failed: () => t('iskania.oerror.verification_failed', { defaultValue: 'The written workbook did not pass its check and was not saved.' }),
    row_taken: () => t('iskania.oerror.row_taken', { defaultValue: 'The request’s row now holds another number.' }),
    assembly_failed: () => t('iskania.oerror.assembly_failed', { defaultValue: 'The PDF did not pass its check and was not saved.' }),
    publisher_not_configured: () =>
      t('iskania.oerror.publisher_not_configured', { defaultValue: 'Publication to the official register is not set up. Download the files instead.' }),
    live_not_approved: () =>
      t('iskania.oerror.live_not_approved', { defaultValue: 'Publication is not approved for this project’s register.' }),
    publish_conflict: () =>
      t('iskania.oerror.publish_conflict', { defaultValue: 'The register was saved by someone else meanwhile. Nothing was replaced; publish again.' }),
    publisher_auth: () => t('iskania.oerror.publisher_auth', { defaultValue: 'The register store refused the server’s credentials.' }),
    register_not_found: () => t('iskania.oerror.register_not_found', { defaultValue: 'The official register was not found at the configured path.' }),
    publisher_unavailable: () => t('iskania.oerror.publisher_unavailable', { defaultValue: 'The register store is unavailable. Try again later.' }),
  };
  return (map[code ?? ''] ?? (() => t('iskania.oerror.other', { defaultValue: 'This output failed. Try again.' })))();
}
