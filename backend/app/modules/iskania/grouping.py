"""Group the pages of one upload into proposed requests, one invoice each.

Rule-based, deliberately: a person has to be able to see why a page was put
where it is, so every page gets a state and a reason a screen can show.

* ``included`` - part of a proposed request.
* ``held``     - kept aside for the engineer: unclassified, ambiguous between
  two requests, or with no invoice to belong to. Nothing is dropped.
* ``excluded`` - kept, but not attached to the output: an existing cover
  (kept for comparison) or a second copy of a page already included.

Matching a protocol or settlement sheet to an invoice uses, in order of
strength: an explicit reference between their numbers; the continuation of an
invoice onto a following page; and supplier together with period together with
a comparable amount, all three. Supplier and amount alone are never enough,
because two equal invoices from one supplier are an everyday case.

An upload with exactly one invoice is one request: every other page that is
not a second copy or an old cover joins it, recognised or not, flagged so the
review shows which pages joined only for that reason. A page photographed on
its own (a one-page file) continues the document of the file before it, so a
two-page invoice or protocol taken as two photos stays one document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.modules.iskania.readings import PageReading

DEFAULT_ATTACHMENT_ORDER = (
    "invoice",
    "invoice_continuation",
    "protocol",
    "handwritten_version",
    "settlement_22",
    "supporting",
)


@dataclass
class PageRef:
    page_id: str
    file_index: int
    page_index: int
    order: int


@dataclass
class _Doc:
    kind: str
    number: str
    supplier: str
    pages: list[str] = field(default_factory=list)
    readings: list[PageReading] = field(default_factory=list)
    file_index: int = 0

    @property
    def first(self) -> PageReading:
        return self.readings[0]


@dataclass
class Group:
    index: int
    invoice_key: str
    pages: list[dict[str, Any]] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    links: list[dict[str, str]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "invoice_key": self.invoice_key,
            "pages": self.pages,
            "flags": sorted(set(self.flags)),
            "links": self.links,
        }


@dataclass
class GroupingResult:
    groups: list[Group]
    pool: list[dict[str, Any]]

    def to_json(self) -> dict[str, Any]:
        return {"groups": [g.to_json() for g in self.groups], "pool": self.pool}


def norm_number(value: str) -> str:
    """Compare document numbers without spacing, № marks or leading zeros.

    The number itself is stored as printed; this is only the comparison key.
    """
    s = (value or "").upper()
    s = re.sub(r"(№|NO\.?|N\.)", "", s)
    s = re.sub(r"[^0-9A-ZА-Я]", "", s)
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", s)


def _supplier_key(reading: PageReading) -> str:
    if reading.supplier_eik:
        return reading.supplier_eik
    return re.sub(r"\W+", "", reading.supplier_name.lower())


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def _amount(reading: PageReading) -> Decimal | None:
    for money in (reading.tax_base, reading.gross):
        amount = money.amount()
        if amount.is_known:
            return amount.value
    return None


def group_pages(
    pages: list[PageRef],
    readings: dict[str, PageReading],
    *,
    client_eiks: set[str] | None = None,
    attachment_order: tuple[str, ...] | list[str] = DEFAULT_ATTACHMENT_ORDER,
    currency: str = "EUR",
) -> GroupingResult:
    """Propose requests for an upload. Every page comes back exactly once."""
    ordered = sorted(pages, key=lambda p: p.order)
    docs = _documents(ordered, readings)
    pool: list[dict[str, Any]] = []

    invoices: list[_Doc] = []
    seen_invoice_keys: dict[str, _Doc] = {}
    others: list[_Doc] = []
    for doc in docs:
        if doc.kind == "invoice":
            key = f"{doc.supplier}|{norm_number(doc.number)}"
            if doc.number and key in seen_invoice_keys:
                # A second copy of an invoice already seen: keep it, out of the output.
                for pid in doc.pages:
                    pool.append({"page_id": pid, "state": "excluded", "reason": "duplicate_copy", "candidates": []})
                continue
            seen_invoice_keys[key] = doc
            invoices.append(doc)
        else:
            others.append(doc)

    groups: list[Group] = []
    for i, inv in enumerate(invoices):
        g = Group(index=i, invoice_key=f"{inv.supplier}|{inv.number}")
        for pid, reading in zip(inv.pages, inv.readings, strict=True):
            role = "invoice" if reading.doc_type == "invoice" else "invoice_continuation"
            g.pages.append({"page_id": pid, "doc_type": role, "state": "included", "reason": ""})
        _flag_invoice(g, inv, client_eiks or set(), currency)
        groups.append(g)

    for doc in others:
        if doc.kind == "credit_note":
            g = Group(index=len(groups), invoice_key=f"{doc.supplier}|{doc.number}")
            for pid in doc.pages:
                g.pages.append({"page_id": pid, "doc_type": "credit_note", "state": "included", "reason": ""})
            g.flags.append("credit_note")
            groups.append(g)
            continue
        if doc.kind == "unknown":
            for pid in doc.pages:
                pool.append({"page_id": pid, "state": "held", "reason": "unclassified", "candidates": []})
            continue

        candidates, how = _match(doc, invoices)
        if len(candidates) == 1:
            g = groups[invoices.index(candidates[0])]
            excluded = doc.kind == "existing_cover"
            for pid, reading in zip(doc.pages, doc.readings, strict=True):
                g.pages.append(
                    {
                        "page_id": pid,
                        "doc_type": reading.doc_type,
                        "state": "excluded" if excluded else "included",
                        "reason": "existing_cover" if excluded else "",
                    }
                )
                g.links.append({"page_id": pid, "how": how})
            if excluded:
                g.flags.append("existing_cover")
            if doc.kind in ("protocol", "handwritten_version") and any(
                r.has_handwritten_amendments for r in doc.readings
            ):
                g.flags.append("handwritten_amendments")
        else:
            reason = (
                "ambiguous"
                if candidates
                else ("existing_cover_unmatched" if doc.kind == "existing_cover" else "no_invoice")
            )
            cand_idx = [invoices.index(c) for c in candidates]
            for pid in doc.pages:
                pool.append({"page_id": pid, "state": "held", "reason": reason, "candidates": cand_idx})

    if len(groups) == 1 and len(invoices) == 1:
        # One invoice in the upload: everything else that was uploaded with it
        # belongs to it. Held pages join; second copies and covers of other
        # requests stay out.
        only = groups[0]
        kept = []
        for entry in pool:
            if entry["state"] != "held" or entry["reason"] == "existing_cover_unmatched":
                kept.append(entry)
                continue
            reading = readings.get(entry["page_id"])
            only.pages.append(
                {
                    "page_id": entry["page_id"],
                    "doc_type": reading.doc_type if reading and reading.doc_type != "unknown" else "supporting",
                    "state": "included",
                    "reason": "",
                }
            )
            only.links.append({"page_id": entry["page_id"], "how": "single_invoice"})
        pool = kept

    for g in groups:
        _flag_versions(g, readings)
        g.pages = _sorted_pages(g.pages, attachment_order, {p.page_id: p.order for p in ordered})
        if sum(1 for p in g.pages if p["doc_type"] == "invoice") > 1:
            g.flags.append("grouped_invoices")

    return GroupingResult(groups=groups, pool=pool)


def _documents(ordered: list[PageRef], readings: dict[str, PageReading]) -> list[_Doc]:
    """Join consecutive pages into documents: continuations, annexes, signature pages."""
    docs: list[_Doc] = []
    last_in_file: dict[int, _Doc] = {}
    invoices_by_number: dict[str, _Doc] = {}
    pages_in_file: dict[int, int] = {}
    for ref in ordered:
        pages_in_file[ref.file_index] = pages_in_file.get(ref.file_index, 0) + 1
    for ref in ordered:
        reading = readings[ref.page_id]
        kind = reading.doc_type
        prev = last_in_file.get(ref.file_index)
        if prev is None and pages_in_file[ref.file_index] == 1 and docs:
            # A page uploaded on its own, as a photo usually is, continues what
            # was uploaded just before it.
            prev = docs[-1]

        if kind == "invoice_continuation":
            target = invoices_by_number.get(norm_number(reading.continues_doc_number or reading.doc_number))
            if target is None and prev is not None and prev.kind == "invoice":
                target = prev
            if target is not None:
                target.pages.append(ref.page_id)
                target.readings.append(reading)
                last_in_file[ref.file_index] = target
                continue
            kind = "unknown"
        if kind == "supporting" and prev is not None and prev.kind not in ("unknown", "existing_cover"):
            prev.pages.append(ref.page_id)
            prev.readings.append(reading)
            continue
        if (
            kind in ("protocol", "settlement_22", "handwritten_version")
            and prev is not None
            and prev.kind == kind
            and (not reading.doc_number or norm_number(reading.doc_number) == norm_number(prev.number))
            and not reading.is_corrected_version
        ):
            prev.pages.append(ref.page_id)
            prev.readings.append(reading)
            continue
        if kind == "supporting":
            kind = "unknown"

        doc = _Doc(
            kind=kind,
            number=reading.doc_number,
            supplier=_supplier_key(reading),
            pages=[ref.page_id],
            readings=[reading],
            file_index=ref.file_index,
        )
        docs.append(doc)
        last_in_file[ref.file_index] = doc
        if kind == "invoice" and reading.doc_number:
            invoices_by_number[norm_number(reading.doc_number)] = doc
    return docs


def _match(doc: _Doc, invoices: list[_Doc]) -> tuple[list[_Doc], str]:
    """The invoices a document can belong to, and how that was decided."""
    if not invoices:
        return [], ""

    def supplier_compatible(inv: _Doc) -> bool:
        return not doc.supplier or not inv.supplier or doc.supplier == inv.supplier

    refs_doc = {norm_number(n) for r in doc.readings for n in (r.refers_to_numbers + r.cover_refs)}
    by_reference = [
        inv
        for inv in invoices
        if supplier_compatible(inv)
        and (
            (
                doc.number
                and norm_number(doc.number) in {norm_number(n) for r in inv.readings for n in r.refers_to_numbers}
            )
            or (inv.number and norm_number(inv.number) in refs_doc)
        )
    ]
    if by_reference:
        return by_reference, "reference"

    if doc.kind == "existing_cover":
        return [], ""

    by_evidence = [
        inv for inv in invoices if doc.supplier and inv.supplier == doc.supplier and _period_and_amount(doc, inv)
    ]
    if by_evidence:
        return by_evidence, "supplier_period_amount"

    if len(invoices) == 1 and supplier_compatible(invoices[0]):
        return invoices, "single_invoice"
    compatible = [inv for inv in invoices if supplier_compatible(inv)]
    return compatible, ""


def _period_and_amount(doc: _Doc, inv: _Doc) -> bool:
    """Same period and a comparable amount. Both, never one of them."""
    d, i = doc.first, inv.first
    d_from, d_to = _parse_date(d.period_from), _parse_date(d.period_to) or _parse_date(d.issue_date)
    i_date = _parse_date(i.service_date) or _parse_date(i.issue_date)
    i_from, i_to = _parse_date(i.period_from), _parse_date(i.period_to)
    period_ok = False
    if d_from and d_to and i_from and i_to:
        period_ok = d_from <= i_to and i_from <= d_to
    elif d_to and i_date:
        period_ok = abs((i_date - d_to).days) <= 45
    if not period_ok:
        return False
    a_doc, a_inv = _amount(d), _amount(i)
    if a_doc is None or a_inv is None or a_inv <= 0:
        return False
    # The protocol states the work; the invoice base is the work less any
    # advance, so the protocol may be larger, within reason, never smaller.
    return a_inv * Decimal("0.99") <= a_doc <= a_inv * Decimal("2.5")


def _flag_invoice(group: Group, inv: _Doc, client_eiks: set[str], currency: str) -> None:
    first = inv.first
    if first.client_eik and client_eiks and first.client_eik not in client_eiks:
        group.flags.append("client_mismatch")
    if first.currency and first.currency.upper().replace("€", "EUR") not in (currency, ""):
        group.flags.append("currency")
    rate = first.vat_rate.replace("%", "").replace(",", ".").strip()
    if rate:
        try:
            if Decimal(rate) != Decimal("20"):
                group.flags.append("vat_treatment")
        except ArithmeticError:
            group.flags.append("vat_treatment")
    vat = first.vat.amount()
    if vat.state.value == "absent":
        group.flags.append("vat_treatment")


def _flag_versions(group: Group, readings: dict[str, PageReading]) -> None:
    numbers: dict[str, int] = {}
    for p in group.pages:
        r = readings.get(p["page_id"])
        if r is not None and r.doc_type in ("protocol", "handwritten_version") and r.doc_number:
            key = norm_number(r.doc_number)
            numbers[key] = numbers.get(key, 0) + 1
    if any(r.is_corrected_version for p in group.pages if (r := readings.get(p["page_id"])) is not None) or any(
        count > 1 for count in numbers.values()
    ):
        group.flags.append("corrected_version")


def _sorted_pages(
    pages: list[dict[str, Any]], order: tuple[str, ...] | list[str], position: dict[str, int]
) -> list[dict[str, Any]]:
    rank = {kind: i for i, kind in enumerate(order)}
    return sorted(pages, key=lambda p: (rank.get(p["doc_type"], len(rank)), position.get(p["page_id"], 0)))
