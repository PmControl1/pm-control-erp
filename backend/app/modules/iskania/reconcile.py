"""Turn two readings and a profile into a request a person can review.

Reading A classified the pages and read each document's printed totals.
Reading B, made afresh on the grouped pages without A's answers, read the money
that decides the payment. Here the two are laid side by side per field:

* where they agree, the value is proposed with both sources;
* where they disagree, both are kept and the field is a blocking disagreement
  until the engineer picks or types a value;
* totals are never taken from either reading: :func:`money.compute_totals`
  works them out, and the printed totals are compared against that.

:func:`recompute` runs after every edit, so the screen, the frozen record and
the register row are always built from the same arithmetic.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.modules.iskania.money import (
    Adjustment,
    Amount,
    MoneyInputs,
    RoundingRule,
    State,
    compute_totals,
    parse_amount_text,
)
from app.modules.iskania.readings import MoneyOnPage, MoneyWithPage, PageReading, ReadingB

MONEY_INPUTS = ("work_gross", "discount", "work_amount", "advance_applied", "retention")
PRINTED = ("printed_tax_base", "printed_vat", "printed_gross", "printed_payable")
COMPUTED = ("tax_base", "vat_amount", "invoice_gross", "payable")
TEXT_FIELDS = (
    "supplier_name",
    "supplier_eik",
    "invoice_number",
    "invoice_date",
    "service_date",
    "client_name",
    "client_eik",
    "act_numbers",
    "period_from",
    "period_to",
    "description",
    "budget_article",
    "payment_type",
    "requester",
    "subproject",
    "currency",
)
EDITABLE_MONEY = MONEY_INPUTS + PRINTED
#: What a request cannot be issued without. Budget article, payment type and
#: requester are shown and printed when known, but never hold a request up.
REQUIRED_TEXT = ("supplier_name", "supplier_eik", "invoice_number", "invoice_date")

#: Disagreements an engineer may accept with a written reason. Everything else
#: has to be fixed (a value entered, a page assigned) before issuance.
ACKNOWLEDGEABLE = frozenset(
    {
        "a_b_mismatch",
        "retention_confirm",
        "corrected_version",
        "handwritten_amendments",
        "single_invoice_attach",
        "existing_cover",
        "existing_cover_mismatch",
        "reading_concern",
        "printed_mismatch:payable",
        "date_mismatch",
    }
)

#: Shown on the review screen to look at, never in the way of "Generate": what
#: the second reading noticed in words ("the invoice cites a protocol that is
#: not attached"), and pages that joined only because the upload had one
#: invoice. Requests stored before this was so still carry these as blocking,
#: which is why :func:`open_blockers` checks the code too.
WARNINGS = frozenset({"reading_concern", "single_invoice_attach"})

#: Review flags the person reviewing has to look at and accept with a note:
#: the arithmetic of these documents is unusual, not necessarily wrong.
MANUAL_REVIEW_FLAGS = frozenset({"credit_note", "grouped_invoices", "currency", "vat_treatment"})


def _money(
    amount: Amount, source: dict[str, Any] | None = None, candidates: dict[str, Any] | None = None
) -> dict[str, Any]:
    out = amount.to_json()
    out["source"] = source or {"kind": "none"}
    out["candidates"] = candidates or {}
    return out


def _cand(m: MoneyOnPage | MoneyWithPage | None, page_id: str = "") -> dict[str, Any] | None:
    if m is None:
        return None
    amount = m.amount()
    data = amount.to_json()
    data["page_id"] = getattr(m, "page_id", "") or page_id
    data["location"] = m.location
    data["raw"] = m.value
    return data


def _text(value: str, kind: str, page_id: str = "", candidates: dict[str, str] | None = None) -> dict[str, Any]:
    return {"value": value or "", "source": {"kind": kind, "page_id": page_id}, "candidates": candidates or {}}


def empty_fields(profile_config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fields of a request nobody has read yet: every amount unknown, defaults from the profile."""
    cfg = profile_config or {}
    fields: dict[str, Any] = {}
    for name in MONEY_INPUTS + PRINTED + COMPUTED:
        fields[name] = _money(Amount.unknown())
    for name in ("discount", "advance_applied", "retention"):
        fields[name] = _money(Amount.unknown())
    for name in TEXT_FIELDS:
        fields[name] = _text("", "none")
    fields["currency"] = _text(cfg.get("money", {}).get("currency", "EUR"), "profile")
    fields["requester"] = _text(cfg.get("default_requester", ""), "profile" if cfg.get("default_requester") else "none")
    if len(cfg.get("subprojects") or []) == 1:
        fields["subproject"] = _text(cfg["subprojects"][0], "profile")
    if len(cfg.get("clients") or []) == 1:
        fields["client_name"] = _text(cfg["clients"][0].get("name", ""), "profile")
        fields["client_eik"] = _text(cfg["clients"][0].get("eik", ""), "profile")
    if len(cfg.get("budget_codes") or []) == 1:
        fields["budget_article"] = _text(str(cfg["budget_codes"][0].get("code", "")), "profile")
    if len(cfg.get("payment_types") or []) == 1:
        fields["payment_type"] = _text(str(cfg["payment_types"][0].get("code", "")), "profile")
    fields["vat_rate"] = {
        "state": "known",
        "value": str(cfg.get("money", {}).get("vat_rate", "20")),
        "source": {"kind": "profile"},
    }
    fields["adjustments"] = []
    return fields


def with_requester(fields: dict[str, Any], name: str) -> dict[str, Any]:
    """Name the person who uploaded the documents as requester, unless one is already known."""
    if name and not str((fields.get("requester") or {}).get("value") or "").strip():
        fields["requester"] = _text(name, "uploader")
    return fields


def build_fields(
    group: dict[str, Any],
    readings_a: dict[str, PageReading],
    reading_b: ReadingB | None,
    profile_config: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Propose fields for one group, and the disagreements found while doing it."""
    fields = empty_fields(profile_config)
    disagreements: list[dict[str, Any]] = []
    included = [p for p in group.get("pages", []) if p.get("state") == "included"]
    invoice_pages = [
        readings_a[p["page_id"]] for p in included if p["page_id"] in readings_a and p.get("doc_type") == "invoice"
    ]
    inv = invoice_pages[0] if invoice_pages else None

    if inv is not None:
        pid = inv.page_id
        for name, value in (
            ("supplier_name", inv.supplier_name),
            ("supplier_eik", inv.supplier_eik),
            ("invoice_number", inv.doc_number),
            ("invoice_date", inv.issue_date),
            ("service_date", inv.service_date),
            ("period_from", inv.period_from),
            ("period_to", inv.period_to),
            ("description", inv.description),
        ):
            fields[name] = _text(value, "read_a", pid)
        if inv.client_eik:
            fields["client_eik"] = _text(inv.client_eik, "read_a", pid)
            fields["client_name"] = _text(inv.client_name, "read_a", pid)
            match = next((c for c in profile_config.get("clients", []) if c.get("eik") == inv.client_eik), None)
            if match and match.get("name"):
                # The approved legal name from the profile, not the spelling on the scan.
                fields["client_name"] = _text(match["name"], "profile", pid, {"a": inv.client_name})
        if inv.currency:
            fields["currency"] = _text(inv.currency.upper().replace("€", "EUR"), "read_a", pid)
        if inv.issue_date and inv.service_date and inv.issue_date != inv.service_date:
            disagreements.append(
                _dis(
                    "date_mismatch",
                    "invoice_date",
                    True,
                    {"issue_date": inv.issue_date, "service_date": inv.service_date},
                )
            )

    acts = sorted(
        {
            readings_a[p["page_id"]].doc_number
            for p in included
            if p["page_id"] in readings_a
            and readings_a[p["page_id"]].doc_type in ("protocol", "handwritten_version")
            and readings_a[p["page_id"]].doc_number
        }
    )
    if acts:
        fields["act_numbers"] = _text(", ".join(acts), "read_a")

    # An earlier cover uploaded with the documents is compared, never reused:
    # what it states has to match what the documents now say.
    from app.modules.iskania.grouping import norm_number

    for p in group.get("pages", []):
        cover = readings_a.get(p["page_id"])
        if cover is None or cover.doc_type != "existing_cover" or not cover.cover_refs:
            continue
        refs = {norm_number(r) for r in cover.cover_refs}
        stated = [a for a in acts if norm_number(a) not in refs]
        invoice_no = fields["invoice_number"]["value"]
        if stated or (invoice_no and norm_number(invoice_no) not in refs):
            disagreements.append(
                _dis(
                    "existing_cover_mismatch",
                    "act_numbers",
                    True,
                    {"cover": ", ".join(cover.cover_refs), "documents": ", ".join([invoice_no, *acts]).strip(", ")},
                )
            )

    # Budget article and payment type: only ever from the profile's own lists.
    contract = _supplier_contract(profile_config, fields["supplier_eik"]["value"])
    if contract:
        if contract.get("budget_code"):
            fields["budget_article"] = _text(contract["budget_code"], "profile")
        if contract.get("payment_type"):
            fields["payment_type"] = _text(contract["payment_type"], "profile")
    elif len(profile_config.get("budget_codes") or []) == 1:
        fields["budget_article"] = _text(profile_config["budget_codes"][0].get("code", ""), "profile")
    if not fields["payment_type"]["value"] and len(profile_config.get("payment_types") or []) == 1:
        fields["payment_type"] = _text(profile_config["payment_types"][0].get("code", ""), "profile")

    # Printed totals: A read them from the invoice page, B again on its own.
    a_map = {
        "printed_tax_base": inv.tax_base if inv else None,
        "printed_vat": inv.vat if inv else None,
        "printed_gross": inv.gross if inv else None,
        "printed_payable": inv.payable if inv else None,
    }
    b_map = {
        "printed_tax_base": reading_b.tax_base if reading_b else None,
        "printed_vat": reading_b.vat if reading_b else None,
        "printed_gross": reading_b.invoice_gross if reading_b else None,
        "printed_payable": reading_b.explicit_payable if reading_b else None,
    }
    for name in PRINTED:
        a, b = a_map[name], b_map[name]
        cand = {"a": _cand(a, inv.page_id if inv else ""), "b": _cand(b)}
        amount, source, conflict = _agree(a, b, inv.page_id if inv else "")
        fields[name] = _money(amount, source, cand)
        if conflict:
            disagreements.append(_dis("a_b_mismatch", name, True, {"a": conflict[0], "b": conflict[1]}))

    if reading_b is not None:
        for name in MONEY_INPUTS:
            m: MoneyWithPage = getattr(reading_b, name)
            amount = m.amount()
            if m.presence == "present" and amount.is_unknown:
                disagreements.append(_dis("unparseable_amount", name, True, {"raw": m.value}))
            fields[name] = _money(
                amount,
                {"kind": "read_b", "page_id": m.page_id, "location": m.location},
                {"b": _cand(m)},
            )
        rate = parse_amount_text(reading_b.vat_rate.replace("%", "")) if reading_b.vat_rate else None
        if rate is not None:
            fields["vat_rate"] = {"state": "known", "value": format(rate, "f"), "source": {"kind": "read_b"}}
        for adj in reading_b.other_adjustments:
            value = adj.decimal()
            if value is None:
                disagreements.append(_dis("unparseable_amount", "adjustments", True, {"raw": adj.amount}))
                continue
            fields["adjustments"].append(
                {
                    "label": adj.label,
                    "amount": format(value, "f"),
                    "source": {"kind": "read_b", "page_id": adj.page_id, "location": adj.location},
                }
            )
        if fields["retention"]["state"] == State.KNOWN.value and Decimal(fields["retention"]["value"]) != 0:
            disagreements.append(
                _dis("retention_confirm", "retention", True, {"retention": fields["retention"]["value"]})
            )
        if reading_b.retention_already_deducted_in_gross:
            disagreements.append(_dis("retention_already_deducted_reading", "retention", True, {}))
        if not reading_b.corrected_versions_counted_once and "corrected_version" in group.get("flags", []):
            disagreements.append(_dis("corrected_version_count", "work_amount", True, {}))
        for concern in reading_b.concerns[:5]:
            disagreements.append(_dis("reading_concern", "", False, {"text": concern[:300]}))
    return fields, disagreements


def _agree(
    a: MoneyOnPage | None, b: MoneyWithPage | None, a_page: str
) -> tuple[Amount, dict[str, Any], tuple[str, str] | None]:
    """One value from two readings, and the pair when they disagree."""
    am = a.amount() if a is not None else Amount.unknown()
    bm = b.amount() if b is not None else Amount.unknown()
    rule = RoundingRule()
    if am.is_known and bm.is_known:
        if rule.agree(am.value, bm.value):  # type: ignore[arg-type]
            return (
                am,
                {
                    "kind": "read_a+read_b",
                    "page_id": a_page or (b.page_id if b else ""),
                    "location": a.location if a else "",
                },
                None,
            )
        return Amount.unknown(), {"kind": "conflict"}, (format(am.value, "f"), format(bm.value, "f"))  # type: ignore[arg-type]
    if am.state == bm.state == State.ABSENT:
        return Amount.absent(), {"kind": "read_a+read_b"}, None
    if (am.is_known and bm.state == State.ABSENT) or (bm.is_known and am.state == State.ABSENT):
        # One reading saw an amount where the other saw none: that is a conflict too.
        pair = (
            format(am.value, "f") if am.is_known else "—",  # type: ignore[arg-type]
            format(bm.value, "f") if bm.is_known else "—",  # type: ignore[arg-type]
        )
        return Amount.unknown(), {"kind": "conflict"}, pair
    if am.is_known:
        return am, {"kind": "read_a", "page_id": a_page, "location": a.location if a else ""}, None
    if bm.is_known:
        return bm, {"kind": "read_b", "page_id": b.page_id if b else "", "location": b.location if b else ""}, None
    return Amount.unknown(), {"kind": "none"}, None


def _supplier_contract(cfg: dict[str, Any], supplier_eik: str) -> dict[str, Any] | None:
    if not supplier_eik:
        return None
    return next((c for c in cfg.get("supplier_contracts") or [] if c.get("supplier_eik") == supplier_eik), None)


def _dis(code: str, field: str, blocking: bool, params: dict[str, Any]) -> dict[str, Any]:
    key = f"{code}:{field}" if field else code
    return {
        "id": key,
        "code": code,
        "field": field,
        "blocking": blocking,
        "params": {k: str(v) for k, v in params.items()},
        "acknowledgeable": key in ACKNOWLEDGEABLE or code in ACKNOWLEDGEABLE,
        "resolved": False,
        "resolution": None,
        "origin": "reading",
    }


def money_inputs(fields: dict[str, Any]) -> MoneyInputs:
    """The arithmetic's view of a request's fields."""
    rate_raw = (fields.get("vat_rate") or {}).get("value")
    rate = parse_amount_text(str(rate_raw)) if rate_raw not in (None, "") else None
    adjustments = []
    for adj in fields.get("adjustments") or []:
        value = parse_amount_text(str(adj.get("amount", "")))
        if value is not None:
            adjustments.append(Adjustment(label=str(adj.get("label", "")), amount=value))
    return MoneyInputs(
        work_gross=Amount.from_json(fields.get("work_gross")),
        discount=Amount.from_json(fields.get("discount")),
        work_amount=Amount.from_json(fields.get("work_amount")),
        advance_applied=Amount.from_json(fields.get("advance_applied")),
        retention=Amount.from_json(fields.get("retention")),
        adjustments=adjustments,
        vat_rate=rate,
        printed_tax_base=Amount.from_json(fields.get("printed_tax_base")),
        printed_vat=Amount.from_json(fields.get("printed_vat")),
        printed_gross=Amount.from_json(fields.get("printed_gross")),
        printed_payable=Amount.from_json(fields.get("printed_payable")),
    )


def rounding_rule(profile_config: dict[str, Any]) -> RoundingRule:
    money_cfg = profile_config.get("money") or {}
    places = int(money_cfg.get("rounding_places", 2))
    tolerance = parse_amount_text(str(money_cfg.get("tolerance", "0.01"))) or Decimal("0.01")
    return RoundingRule(places=places, tolerance=tolerance)


def recompute(
    fields: dict[str, Any],
    disagreements: list[dict[str, Any]],
    *,
    profile_config: dict[str, Any],
    review_flags: list[str],
    page_issues: list[dict[str, Any]],
    duplicate_of: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], Decimal | None]:
    """Recompute totals and rebuild the list of what stands between this request and issuance.

    Disagreements that came from the readings keep their resolution. Findings
    of the arithmetic and of validation are rebuilt from scratch every time,
    so one that a correction cured simply disappears.
    """
    totals = compute_totals(money_inputs(fields), rounding_rule(profile_config))
    for name, amount in (
        ("tax_base", totals.tax_base),
        ("vat_amount", totals.vat_amount),
        ("invoice_gross", totals.invoice_gross),
        ("payable", totals.payable),
    ):
        fields[name] = _money(amount, {"kind": "computed"})
    fields["work_amount_effective"] = _money(totals.work_amount, {"kind": "computed"})

    kept: list[dict[str, Any]] = []
    for d in disagreements:
        if d.get("origin") != "reading":
            continue
        # A reading conflict on a field the engineer has since set is settled by that value.
        target = fields.get(d.get("field") or "")
        if d["code"] in ("a_b_mismatch", "unparseable_amount") and isinstance(target, dict):
            if (target.get("source") or {}).get("kind") == "engineer":
                d = {
                    **d,
                    "resolved": True,
                    "resolution": d.get("resolution") or {"note": "value set by engineer", "auto": True},
                }
        if d["code"] == "retention_confirm":
            ret = fields.get("retention") or {}
            if ret.get("state") != "known" or Decimal(str(ret.get("value") or "0")) == 0:
                continue
            if d["params"].get("retention") != ret.get("value"):
                d = {**d, "params": {"retention": str(ret.get("value"))}, "resolved": False, "resolution": None}
        kept.append(d)

    derived: list[dict[str, Any]] = []
    for f in totals.findings:
        key = f"{f.code}:{f.field}"
        derived.append(
            {
                "id": key,
                "code": f.code,
                "field": f.field,
                "blocking": f.blocking,
                "params": dict(f.params),
                "acknowledgeable": key in ACKNOWLEDGEABLE,
                "resolved": False,
                "resolution": None,
                "origin": "arithmetic",
            }
        )

    for name in REQUIRED_TEXT:
        if not str((fields.get(name) or {}).get("value") or "").strip():
            derived.append(_derived("missing_field", name))
    currency = str((fields.get("currency") or {}).get("value") or "")
    expected_currency = (profile_config.get("money") or {}).get("currency", "EUR")
    if currency and currency != expected_currency:
        derived.append(_derived("currency_not_supported", "currency", {"value": currency}, ack=True))
    for flag in review_flags:
        if flag in MANUAL_REVIEW_FLAGS:
            derived.append(_derived("manual_review", flag, ack=True))
        elif flag == "existing_cover":
            derived.append(_derived("existing_cover", "", ack=True))
        elif flag == "corrected_version":
            derived.append(_derived("corrected_version", "", ack=True))
        elif flag == "handwritten_amendments":
            derived.append(_derived("handwritten_amendments", "", ack=True))
        elif flag == "single_invoice_attach":
            derived.append({**_derived("single_invoice_attach", ""), "blocking": False})
    for issue in page_issues:
        derived.append(_derived(issue["code"], "pages", {k: str(v) for k, v in issue.get("params", {}).items()}))
    if duplicate_of:
        derived.append(_derived("duplicate_invoice", "invoice_number", {"request": duplicate_of}))

    # Carry an engineer's acknowledgement across recomputes while the finding is unchanged.
    previous = {d["id"]: d for d in disagreements if d.get("origin") != "reading"}
    for d in derived:
        old = previous.get(d["id"])
        if old and old.get("resolved") and old.get("params") == d["params"] and d["acknowledgeable"]:
            d["resolved"], d["resolution"] = True, old.get("resolution")

    payable = totals.payable.value if totals.payable.is_known else None
    return fields, kept + derived, payable


def _derived(code: str, field: str, params: dict[str, str] | None = None, *, ack: bool = False) -> dict[str, Any]:
    key = f"{code}:{field}" if field else code
    return {
        "id": key,
        "code": code,
        "field": field,
        "blocking": True,
        "params": params or {},
        "acknowledgeable": ack or key in ACKNOWLEDGEABLE,
        "resolved": False,
        "resolution": None,
        "origin": "validation",
    }


def open_blockers(disagreements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What still stands between a request and issuance."""
    return [d for d in disagreements if d.get("blocking") and not d.get("resolved") and d.get("code") not in WARNINGS]


def open_warnings(disagreements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the readings noticed, to look at before generating; nothing to resolve."""
    return [{**d, "blocking": False} for d in disagreements if d.get("code") in WARNINGS and not d.get("resolved")]


def resolution(user_id: str, note: str) -> dict[str, Any]:
    return {"by": user_id, "at": datetime.now(UTC).isoformat(), "note": note[:500]}
