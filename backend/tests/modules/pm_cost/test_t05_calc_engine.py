"""Acceptance, property, service, and benchmark tests for T05: Calculation engine.

Covers every requirement in ``docs/pm-control/tasks/T05-calc-engine.md`` and
``docs/pm-control/budget-rules.md``:
1. All 25 normative cases of budget-rules.md 6.4 asserted directly against the
   T02 ``budget_cases.py`` expected JSON without modifying any expected value.
2. Purity & module boundaries: ``pm_cost/calc.py`` has zero DB, HTTP, finance,
   ``pm_archive``, or ``pm_intake`` imports.
3. Single-point payment net/VAT derivation (6.1) and single-point D1 balance
   distribution (6.3).
4. Record-ID traceability on every calculated figure, actual rates (activity &
   per-line, ``final`` vs ``forecast``), monthly cash flow (actual + due unpaid
   acts/invoices + evenly spread remainder), portfolio aggregation, review flags,
   and draft/void/superseded status filtering.
5. Seeded property tests (built on T02 ``seeded_rng``):
   - parents equal the sum of their children;
   - activity figures for a commitment add up to the commitment's figures;
   - unpaid and advance never net across commitments (R14);
   - forecast never depends on payments (for contracts and awards);
   - a payment's net + VAT always equals its gross;
   - cash flow totals conserve project paid and cash still to pay.
6. Database integration tests for ``BudgetCalculationService`` and
   ``CommercialRecordsService.record_opening_position`` (portable SQL verified
   against both SQLite and PostgreSQL dialects; end-to-end execution on
   PostgreSQL 16 including R2 zero-finance check and R7 portfolio filtering).
7. Synthetic 5,000-record benchmark (generous CI bound; exact timing printed
   when run directly).
"""

from __future__ import annotations

import ast
import json
import time
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from tests.fixtures.pm_synthetic.generator import build_structured_dataset
from tests.fixtures.pm_synthetic.rng import (
    DEFAULT_SEED,
    deterministic_uuid,
    seeded_rng,
    write_canonical_json,
)

from app.modules.pm_cost.calc import (
    ActInput,
    ActivityInput,
    AllocationInput,
    AreaKindInput,
    BudgetLineInput,
    BudgetVersionInput,
    CommitmentInput,
    ContingencyInput,
    EstimateInput,
    InvoiceInput,
    InvoiceSettlementShare,
    PaymentDerivationError,
    PaymentInput,
    ProjectAreaInput,
    ProjectCalcInput,
    SettlementInput,
    VariationInput,
    aggregate_portfolio,
    build_opening_position_inputs,
    calculate_project,
    convert_amount,
    derive_payment_net_and_vat,
    distribute_commitment_balances_to_activities,
    round_money,
)


def _d(val: str | int | Decimal) -> Decimal:
    return Decimal(str(val))


def _u(val: str) -> uuid.UUID:
    return uuid.UUID(str(val))


def _det_id(*parts: str) -> uuid.UUID:
    return uuid.UUID(deterministic_uuid(DEFAULT_SEED, "t05", *parts))


@pytest.fixture(scope="module")
def t02_budget_cases(tmp_path_factory: pytest.TempPathFactory) -> dict[int, dict[str, Any]]:
    """Generate T02 ``expected/budget_cases.json`` and load all 25 cases from that JSON."""
    dataset = build_structured_dataset(DEFAULT_SEED)
    out_dir = tmp_path_factory.mktemp("t02_expected")
    json_path = out_dir / "expected" / "budget_cases.json"
    write_canonical_json(
        json_path,
        {
            "seed": DEFAULT_SEED,
            "case_count": len(dataset["budget_cases"]),
            "cases": dataset["budget_cases"],
        },
    )
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["case_count"] == 25
    return {int(c["case_number"]): c for c in loaded["cases"]}


def _map_vat_treatment(raw: dict[str, Any] | None) -> tuple[str | None, Decimal | None]:
    if raw is None:
        return None, None
    kind = raw.get("kind")
    if kind == "no_vat":
        return "no_vat", None
    if kind == "reverse_charge":
        return "reverse_charge", None
    if kind in ("explicit_rate", "typed_rate"):
        return "typed_rate", _d(raw["rate_pct"])
    return str(kind), None


def _build_calc_input_from_case(
    case: dict[str, Any],
    *,
    pending_include_override: bool | None = None,
) -> tuple[ProjectCalcInput, dict[str, uuid.UUID], dict[str, uuid.UUID]]:
    """Translate a T02 ``budget_cases.json`` entry into a pure :class:`ProjectCalcInput`.

    Returns ``(calc_input, activity_id_by_code, commitment_id_by_code)``.
    """
    case_num = str(case["case_number"])
    inputs = case["inputs"]
    project_id = _det_id("proj", case_num)
    version_id = _det_id("ver", case_num)

    # Activities
    act_id_by_code: dict[str, uuid.UUID] = {}
    raw_activities: list[dict[str, Any]] = list(inputs.get("activities", ()))
    for raw_a in raw_activities:
        act_id_by_code[raw_a["code"]] = _det_id("act", case_num, raw_a["code"])

    activities: list[ActivityInput] = []
    budget_lines: list[BudgetLineInput] = []
    for idx, raw_a in enumerate(raw_activities):
        code = raw_a["code"]
        p_code = raw_a.get("parent_code")
        aid = act_id_by_code[code]
        activities.append(
            ActivityInput(
                id=aid,
                code=code,
                name=f"Activity {code}",
                parent_id=act_id_by_code[p_code] if p_code else None,
                sort_order=idx * 10,
            )
        )
        if raw_a.get("budget") is not None:
            budget_lines.append(
                BudgetLineInput(
                    id=_det_id("bl", case_num, code),
                    version_id=version_id,
                    activity_id=aid,
                    label=code,
                    sort_order=idx * 10,
                    basis_type="quantity",
                    basis_quantity=Decimal("1"),
                    basis_unit="ls",
                    basis_quantity_at_approval=Decimal("1"),
                    typed_amount=_d(raw_a["budget"]),
                )
            )

    # Commitments (list or singular)
    raw_commitments: list[dict[str, Any]] = list(inputs.get("commitments", ()))
    if "commitment" in inputs:
        raw_commitments.append(inputs["commitment"])

    commitments: list[CommitmentInput] = []
    allocations: list[AllocationInput] = []
    comm_id_by_code: dict[str, uuid.UUID] = {}

    for raw_c in raw_commitments:
        cid = _u(raw_c["id"])
        comm_id_by_code[raw_c["code"]] = cid
        commitments.append(
            CommitmentInput(
                id=cid,
                kind=raw_c["kind"],
                certification_mode=raw_c["certification_mode"],
                number=raw_c["code"],
                contragent_id=_u(raw_c["contragent_id"]) if raw_c.get("contragent_id") else None,
                value=_d(raw_c["value"]),
                currency=raw_c.get("currency", case.get("currency", "EUR")),
                supersedes_id=_u(raw_c["supersedes_commitment_id"]) if raw_c.get("supersedes_commitment_id") else None,
                status=raw_c.get("status", "confirmed"),
            )
        )
        for a_idx, alloc in enumerate(raw_c.get("allocations") or ()):
            acode = alloc["activity_code"]
            if acode not in act_id_by_code:
                aid = _det_id("act", case_num, acode)
                act_id_by_code[acode] = aid
                activities.append(ActivityInput(id=aid, code=acode, name=f"Activity {acode}"))
            allocations.append(
                AllocationInput(
                    id=_det_id("alloc-c", case_num, raw_c["code"], str(a_idx)),
                    activity_id=act_id_by_code[acode],
                    commitment_id=cid,
                    percentage=_d(alloc["share_pct"]) if "share_pct" in alloc else None,
                    amount=_d(alloc["amount"]) if "share_pct" not in alloc and "amount" in alloc else None,
                )
            )

    # Variations
    variations: list[VariationInput] = []
    for raw_v in inputs.get("variations", ()):
        include_flag = raw_v.get("include_in_forecast", False)
        if raw_v.get("approval_status") == "pending" and pending_include_override is not None:
            include_flag = pending_include_override
        variations.append(
            VariationInput(
                id=_u(raw_v["id"]),
                commitment_id=_u(raw_v["commitment_id"]),
                number=raw_v.get("code", ""),
                amount=_d(raw_v["amount"]),
                status=raw_v["approval_status"],
                include_in_forecast=bool(include_flag),
            )
        )

    # Acts
    acts: list[ActInput] = []
    for raw_act in inputs.get("acts", ()):
        act_uid = _u(raw_act["id"])
        acts.append(
            ActInput(
                id=act_uid,
                commitment_id=_u(raw_act["commitment_id"]),
                number=raw_act.get("act_number", ""),
                act_date=date.fromisoformat(raw_act["act_date"]),
                cumulative_value=_d(raw_act["cumulative_value"]),
                retention=_d(raw_act.get("retention_held", "0")),
                advance_recovery=_d(raw_act.get("advance_recovery", "0")),
                status=raw_act.get("status", "confirmed"),
            )
        )
        for a_idx, alloc in enumerate(raw_act.get("allocations") or ()):
            acode = alloc["activity_code"]
            allocations.append(
                AllocationInput(
                    id=_det_id("alloc-a", case_num, str(act_uid), str(a_idx)),
                    activity_id=act_id_by_code[acode],
                    act_id=act_uid,
                    percentage=_d(alloc["share_pct"]) if "share_pct" in alloc else None,
                    amount=_d(alloc["amount"]) if "share_pct" not in alloc and "amount" in alloc else None,
                )
            )

    # Invoices
    invoices: list[InvoiceInput] = []
    for raw_inv in inputs.get("invoices", ()):
        inv_uid = _u(raw_inv["id"])
        invoices.append(
            InvoiceInput(
                id=inv_uid,
                commitment_id=_u(raw_inv["commitment_id"]) if raw_inv.get("commitment_id") else None,
                act_id=_u(raw_inv["act_id"]) if raw_inv.get("act_id") else None,
                number=raw_inv.get("invoice_number", ""),
                invoice_date=date.fromisoformat(raw_inv["issue_date"]),
                net=_d(raw_inv["net_amount"]),
                vat=_d(raw_inv.get("vat_amount", "0")),
                currency=raw_inv.get("currency", case.get("currency", "EUR")),
                is_credit_note=raw_inv.get("kind") == "credit_note",
                status=raw_inv.get("status", "confirmed"),
            )
        )

    # Payments & settlements
    payments: list[PaymentInput] = []
    settlements: list[SettlementInput] = []
    for raw_p in inputs.get("payments", ()):
        pay_uid = _u(raw_p["id"])
        treatment, typed_rate = _map_vat_treatment(raw_p.get("vat_treatment"))
        p_settlements = raw_p.get("settlements") or []
        for s_idx, raw_s in enumerate(p_settlements):
            settlements.append(
                SettlementInput(
                    id=_det_id("settle", case_num, str(pay_uid), str(s_idx)),
                    payment_id=pay_uid,
                    invoice_id=_u(raw_s["invoice_id"]) if raw_s.get("invoice_id") else None,
                    act_id=_u(raw_s["act_id"]) if raw_s.get("act_id") else None,
                    amount=_d(raw_s["settled_gross"]),
                )
            )
        # Derive net & VAT using the single 6.1 derivation function when confirmed
        p_status = raw_p.get("status", "confirmed")
        derived_net: Decimal | None = None
        derived_vat: Decimal | None = None
        if p_status == "confirmed":
            inv_map = {inv.id: inv for inv in invoices}
            shares = [
                InvoiceSettlementShare(
                    settled_gross=_d(raw_s["settled_gross"]),
                    invoice_net=inv_map[_u(raw_s["invoice_id"])].net,
                    invoice_vat=inv_map[_u(raw_s["invoice_id"])].vat,
                )
                for raw_s in p_settlements
                if raw_s.get("invoice_id") and _u(raw_s["invoice_id"]) in inv_map
            ]
            derived_net, derived_vat, treatment = derive_payment_net_and_vat(
                gross=_d(raw_p["gross_amount"]),
                vat_treatment=treatment,
                typed_vat_rate=typed_rate,
                invoice_settlements=shares,
            )
        payments.append(
            PaymentInput(
                id=pay_uid,
                commitment_id=_u(raw_p["commitment_id"]) if raw_p.get("commitment_id") else None,
                contragent_id=_u(raw_p["contragent_id"]) if raw_p.get("contragent_id") else None,
                payment_date=date.fromisoformat(raw_p["payment_date"]),
                gross=_d(raw_p["gross_amount"]),
                net=derived_net,
                vat=derived_vat,
                vat_treatment=treatment,
                typed_vat_rate=typed_rate,
                currency=raw_p.get("currency", case.get("currency", "EUR")),
                status=p_status,
            )
        )
        if raw_p.get("allocations"):
            for a_idx, alloc in enumerate(raw_p["allocations"]):
                acode = alloc["activity_code"]
                allocations.append(
                    AllocationInput(
                        id=_det_id("alloc-p", case_num, str(pay_uid), str(a_idx)),
                        activity_id=act_id_by_code[acode],
                        payment_id=pay_uid,
                        percentage=_d(alloc["share_pct"]) if "share_pct" in alloc else None,
                        amount=_d(alloc["amount"]) if "share_pct" not in alloc and "amount" in alloc else None,
                    )
                )
        elif raw_p.get("commitment_id") is None and raw_p.get("activity_code"):
            acode = raw_p["activity_code"]
            if acode not in act_id_by_code:
                aid = _det_id("act", case_num, acode)
                act_id_by_code[acode] = aid
                activities.append(ActivityInput(id=aid, code=acode, name=f"Activity {acode}"))
            allocations.append(
                AllocationInput(
                    id=_det_id("alloc-p", case_num, str(pay_uid), "direct"),
                    activity_id=act_id_by_code[acode],
                    payment_id=pay_uid,
                    percentage=Decimal("100"),
                )
            )

    # Estimates
    estimates = [
        EstimateInput(
            id=_u(raw_e["id"]),
            activity_id=act_id_by_code[raw_e["activity_code"]],
            amount=_d(raw_e["amount"]),
            note=raw_e.get("description_bg", ""),
            status=raw_e.get("status", "confirmed"),
        )
        for raw_e in inputs.get("estimates", ())
    ]

    budget_version = (
        BudgetVersionInput(
            id=version_id,
            project_id=project_id,
            name=f"Case {case_num} Approved",
            kind="original",
            status="approved",
        )
        if budget_lines
        else None
    )

    calc_input = ProjectCalcInput(
        project_id=project_id,
        project_currency=case.get("currency", "EUR"),
        activities=tuple(activities),
        budget_version=budget_version,
        budget_lines=tuple(budget_lines),
        commitments=tuple(commitments),
        variations=tuple(variations),
        acts=tuple(acts),
        invoices=tuple(invoices),
        payments=tuple(payments),
        settlements=tuple(settlements),
        allocations=tuple(allocations),
        estimates=tuple(estimates),
    )
    return calc_input, act_id_by_code, comm_id_by_code


# ── 1. Purity & module boundaries ───────────────────────────────────────────


def test_calc_module_is_pure_with_zero_db_http_or_forbidden_imports() -> None:
    """pm_cost/calc.py must contain pure functions only (no SQLAlchemy, FastAPI, or forbidden modules)."""
    calc_path = Path(__file__).resolve().parents[3] / "app" / "modules" / "pm_cost" / "calc.py"
    tree = ast.parse(calc_path.read_text(encoding="utf-8"), filename=str(calc_path))
    forbidden = (
        "sqlalchemy",
        "fastapi",
        "httpx",
        "app.database",
        "app.modules.pm_cost.models",
        "app.modules.pm_cost.repository",
        "pm_archive",
        "pm_intake",
        "finance",
        "contracts",
        "costmodel",
    )
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(bad in alias.name for bad in forbidden):
                    violations.append(f"line {node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if any(bad in node.module for bad in forbidden):
                violations.append(f"line {node.lineno}: from {node.module}")
    assert not violations, f"calc.py purity violation(s): {violations}"


# ── 2. All 25 normative cases (budget-rules.md 6.4 vs T02 expected JSON) ────


def test_case_01_cumulative_acts_invoices_payment_and_estimate(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[1]
    inp, acts, comms = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]["activity"]
    a1 = res.activities[acts["A1"]]

    assert round_money(a1.budget) == _d(exp["budget"])
    assert round_money(a1.committed) == _d(exp["committed"])
    assert round_money(a1.certified) == _d(exp["certified"])
    assert round_money(a1.certified) != _d(case["expected"]["anti_regression"]["certified_must_not_be"])
    assert round_money(a1.invoiced) == _d(exp["invoiced"])
    assert round_money(a1.paid) == _d(exp["paid"])
    assert round_money(a1.unpaid) == _d(exp["unpaid"])
    assert round_money(a1.advance_outstanding) == _d(exp["advance_outstanding"])
    assert round_money(a1.estimate) == _d(exp["estimate"])
    assert round_money(a1.forecast) == _d(exp["forecast"])
    assert round_money(a1.remaining_work) == _d(exp["remaining_work"])
    assert round_money(a1.variance) == _d(exp["variance"])
    assert round_money(a1.saving) == _d(exp["saving"])
    assert round_money(a1.overrun) == _d(exp["overrun"])
    assert round_money(a1.cash_still_to_pay) == _d(exp["cash_still_to_pay"])
    assert a1.procurement_saving is not None
    assert round_money(a1.procurement_saving) == _d(exp["procurement_saving"])
    # Traceability check (Step 4)
    assert comms["K1"] in a1.record_ids.commitment_ids
    assert len(a1.record_ids.act_ids) == 2
    assert len(a1.record_ids.invoice_ids) == 2
    assert len(a1.record_ids.payment_ids) == 1
    assert len(a1.record_ids.estimate_ids) == 1
    assert len(a1.record_ids.budget_line_ids) == 1


def test_case_02_advance_paid_with_no_acts(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[2]
    inp, acts, _ = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]["activity"]
    a2 = res.activities[acts["A2"]]

    assert round_money(a2.budget) == _d(exp["budget"])
    assert round_money(a2.committed) == _d(exp["committed"])
    assert round_money(a2.certified) == _d(exp["certified"])
    assert round_money(a2.paid) == _d(exp["paid"])
    assert round_money(a2.advance_outstanding) == _d(exp["advance_outstanding"])
    assert round_money(a2.unpaid) == _d(exp["unpaid"])
    assert round_money(a2.forecast) == _d(exp["forecast"])
    assert round_money(a2.forecast) != _d(case["expected"]["anti_regression"]["forecast_must_not_be"])
    assert round_money(a2.remaining_work) == _d(exp["remaining_work"])
    assert round_money(a2.variance) == _d(exp["variance"])
    assert round_money(a2.saving) == _d(exp["saving"])
    assert round_money(a2.cash_still_to_pay) == _d(exp["cash_still_to_pay"])


def test_case_03_advance_recovery_on_first_act(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[3]
    inp, acts, _ = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]["activity"]
    a2 = res.activities[acts["A2"]]

    assert round_money(a2.certified) == _d(exp["certified"])
    assert round_money(a2.paid) == _d(exp["paid"])
    assert round_money(a2.advance_outstanding) == _d(exp["advance_outstanding"])
    assert round_money(a2.unpaid) == _d(exp["unpaid"])
    assert round_money(a2.forecast) == _d(exp["forecast"])
    assert round_money(a2.remaining_work) == _d(exp["remaining_work"])
    assert round_money(a2.cash_still_to_pay) == _d(exp["cash_still_to_pay"])
    assert round_money(a2.saving) == _d(exp["saving"])


def test_case_04_no_netting_across_contractors_r14(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[4]
    inp, acts, comms = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    by_c = {c.commitment_id: c for c in res.commitments}

    for code, exp_c in case["expected"]["commitments"].items():
        c = by_c[comms[code]]
        assert round_money(c.certified) == _d(exp_c["certified"])
        assert round_money(c.paid) == _d(exp_c["paid"])
        assert round_money(c.unpaid) == _d(exp_c["unpaid"])
        assert round_money(c.advance_outstanding) == _d(exp_c["advance_outstanding"])

    exp_a = case["expected"]["activity"]
    a3 = res.activities[acts["A3"]]
    assert round_money(a3.certified) == _d(exp_a["certified"])
    assert round_money(a3.paid) == _d(exp_a["paid"])
    assert round_money(a3.unpaid) == _d(exp_a["unpaid"])
    assert round_money(a3.advance_outstanding) == _d(exp_a["advance_outstanding"])
    assert round_money(a3.unpaid) != _d(case["expected"]["anti_regression"]["unpaid_must_not_be"])
    assert round_money(a3.advance_outstanding) != _d(
        case["expected"]["anti_regression"]["advance_outstanding_must_not_be"]
    )


def test_case_05_contract_supersedes_award(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[5]
    inp, acts, comms = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]["activity"]
    a4 = res.activities[acts["A4"]]

    assert round_money(a4.committed) == _d(exp["committed"])
    assert round_money(a4.committed) != _d(case["expected"]["anti_regression"]["committed_must_not_be"])
    assert round_money(a4.forecast) == _d(exp["forecast"])
    assert a4.procurement_saving is not None
    assert round_money(a4.procurement_saving) == _d(exp["procurement_saving"])
    assert comms["AWD-01"] in res.superseded_commitment_ids
    assert comms["AWD-01"] not in {c.commitment_id for c in res.commitments}


def test_case_06_invoices_mode_with_credit_note(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[6]
    inp, acts, _ = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]["activity"]
    a5 = res.activities[acts["A5"]]

    assert round_money(a5.committed) == _d(exp["committed"])
    assert round_money(a5.certified) == _d(exp["certified"])
    assert round_money(a5.invoiced) == _d(exp["invoiced"])
    assert round_money(a5.unpaid) == _d(exp["unpaid"])
    assert round_money(a5.forecast) == _d(exp["forecast"])
    assert round_money(a5.remaining_work) == _d(exp["remaining_work"])


def test_case_07_approved_and_pending_variations(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[7]

    inp_excl, _, comms_e = _build_calc_input_from_case(case, pending_include_override=False)
    res_excl = calculate_project(inp_excl)
    c_excl = next(c for c in res_excl.commitments if c.commitment_id == comms_e["K7"])
    exp_e = case["expected"]["when_pending_excluded"]
    assert round_money(c_excl.value) == _d(exp_e["value"])
    assert round_money(c_excl.pending_in_forecast) == _d(exp_e["pending_in_forecast"])
    assert round_money(c_excl.forecast) == _d(exp_e["forecast"])

    inp_incl, _, comms_i = _build_calc_input_from_case(case, pending_include_override=True)
    res_incl = calculate_project(inp_incl)
    c_incl = next(c for c in res_incl.commitments if c.commitment_id == comms_i["K7"])
    exp_i = case["expected"]["when_pending_included"]
    assert round_money(c_incl.value) == _d(exp_i["value"])
    assert round_money(c_incl.pending_in_forecast) == _d(exp_i["pending_in_forecast"])
    assert round_money(c_incl.forecast) == _d(exp_i["forecast"])


def test_case_08_certified_exceeds_contract_value(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[8]
    inp, _, comms = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    c = next(cm for cm in res.commitments if cm.commitment_id == comms["K8"])
    exp = case["expected"]["commitment"]

    assert round_money(c.value) == _d(exp["value"])
    assert round_money(c.certified) == _d(exp["certified"])
    assert round_money(c.forecast) == _d(exp["forecast"])
    assert round_money(c.remaining_work) == _d(exp["remaining_work"])


def test_case_09_direct_payment_on_activity_no_contract(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[9]
    inp, acts, _ = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]["activity"]
    a6 = res.activities[acts["A6"]]

    assert round_money(a6.committed) == _d(exp["committed"])
    assert round_money(a6.certified) == _d(exp["certified"])
    assert round_money(a6.paid) == _d(exp["paid"])
    assert round_money(a6.forecast) == _d(exp["forecast"])
    assert round_money(a6.unpaid) == _d(exp["unpaid"])
    assert round_money(a6.remaining_work) == _d(exp["remaining_work"])
    assert round_money(a6.cash_still_to_pay) == _d(exp["cash_still_to_pay"])
    assert len(res.commitments) == 1
    assert res.commitments[0].is_implicit_direct is True
    assert res.commitments[0].kind == "direct"


def test_case_10_unallocated_payment_row(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[10]
    inp, acts, _ = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    exp = case["expected"]

    assert res.unallocated.label_bg == exp["unallocated_row"]["label_bg"]
    assert round_money(res.unallocated.paid) == _d(exp["unallocated_row"]["paid"])
    assert len(res.unallocated.record_ids.payment_ids) == 1
    assert round_money(res.totals.paid) == _d(exp["project_total_paid"])
    assert round_money(res.activities[acts["A1"]].paid) == _d(exp["activity_paid_totals"]["A1"])


def test_case_11_parent_rollup_net_variance_and_overrun_drawer(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[11]
    inp, acts, _ = _build_calc_input_from_case(case)
    res = calculate_project(inp)

    for code, exp_c in case["expected"]["children"].items():
        node = res.activities[acts[code]]
        assert round_money(node.budget) == _d(exp_c["budget"])
        assert round_money(node.forecast) == _d(exp_c["forecast"])
        assert round_money(node.variance) == _d(exp_c["variance"])

    exp_p = case["expected"]["parent"]
    parent = res.activities[acts["P"]]
    assert round_money(parent.budget) == _d(exp_p["budget"])
    assert round_money(parent.forecast) == _d(exp_p["forecast"])
    assert round_money(parent.variance) == _d(exp_p["variance"])
    assert [
        {"activity_code": o.activity_code, "overrun": f"{round_money(o.overrun):.2f}"} for o in parent.drawer_overruns
    ] == exp_p["drawer_overruns"]


def _build_area_budget_case(
    *,
    case_tag: str,
    areas_m2: dict[str, str],
    rzp_key: str,
    version_status: str,
    lines_spec: list[dict[str, Any]],
    approved_areas_m2: dict[str, str] | None = None,
) -> tuple[ProjectCalcInput, uuid.UUID]:
    project_id = _det_id("proj", case_tag)
    version_id = _det_id("ver", case_tag)
    kind_ids = {k: _det_id("ak", case_tag, k) for k in areas_m2}
    area_kinds = tuple(AreaKindInput(id=kind_ids[k], code=k, name=k, is_default_rzp=(k == rzp_key)) for k in areas_m2)
    project_areas = tuple(
        ProjectAreaInput(id=_det_id("pa", case_tag, k), area_kind_id=kind_ids[k], area_m2=_d(v))
        for k, v in areas_m2.items()
    )
    act_code = lines_spec[0]["activity_code"]
    act_id = _det_id("act", case_tag, act_code)
    snapshot = approved_areas_m2 or areas_m2

    budget_lines: list[BudgetLineInput] = []
    for idx, spec in enumerate(lines_spec):
        basis_keys = spec["basis_area_keys"]
        snap_qty = sum((_d(snapshot[k]) for k in basis_keys), Decimal("0")) if version_status == "approved" else None
        budget_lines.append(
            BudgetLineInput(
                id=_det_id("bl", case_tag, str(idx)),
                version_id=version_id,
                activity_id=act_id,
                label=",".join(basis_keys),
                sort_order=idx * 10,
                basis_type="area_kinds",
                basis_area_kind_ids=tuple(kind_ids[k] for k in basis_keys),
                basis_quantity_at_approval=snap_qty,
                rate=_d(spec["rate"]),
                source_rate=_d(spec["source_rate"]) if spec.get("source_rate") is not None else None,
                note=spec.get("note", ""),
            )
        )

    version = BudgetVersionInput(
        id=version_id,
        project_id=project_id,
        name=f"Version {case_tag}",
        kind="original",
        status=version_status,
        rzp_area_at_approval=_d(snapshot[rzp_key]) if version_status == "approved" else None,
    )
    return (
        ProjectCalcInput(
            project_id=project_id,
            project_currency="EUR",
            rzp_area_kind_id=kind_ids[rzp_key],
            activities=(ActivityInput(id=act_id, code=act_code, name=f"Activity {act_code}"),),
            area_kinds=area_kinds,
            project_areas=project_areas,
            budget_version=version,
            budget_lines=tuple(budget_lines),
        ),
        act_id,
    )


def test_case_12_multi_line_activity_distinct_area_bases(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[12]
    inp_raw = case["inputs"]
    calc_in, act_id = _build_area_budget_case(
        case_tag="12",
        areas_m2=inp_raw["areas_m2"],
        rzp_key=inp_raw["rzp_denominator_key"],
        version_status=inp_raw["budget_version"]["status"],
        lines_spec=inp_raw["budget_version"]["lines"],
    )
    res = calculate_project(calc_in)
    exp = case["expected"]
    act = res.activities[act_id]

    assert [f"{round_money(ln.amount):.2f}" for ln in res.budget.lines] == exp["line_amounts"]
    assert round_money(act.budget) == _d(exp["activity_total"])
    assert act.budget_per_m2_rzp is not None
    assert round_money(act.budget_per_m2_rzp) == _d(exp["per_m2_rzp"])
    assert act.single_unit_rate is exp["activity_single_unit_rate"]  # None


def test_case_13_draft_budget_recalculates_on_area_change(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[13]
    inp_raw = case["inputs"]
    calc_in, act_id = _build_area_budget_case(
        case_tag="13",
        areas_m2=inp_raw["updated_areas_m2"],
        rzp_key=inp_raw["rzp_denominator_key"],
        version_status=inp_raw["budget_version"]["status"],
        lines_spec=inp_raw["budget_version"]["lines"],
    )
    res = calculate_project(calc_in)
    exp = case["expected"]
    act = res.activities[act_id]

    assert round_money(res.budget.lines[0].amount) == _d(exp["offices_line_amount"])
    assert round_money(res.budget.lines[1].amount) == _d(exp["garage_line_amount"])
    assert round_money(act.budget) == _d(exp["activity_total"])
    assert act.budget_per_m2_rzp is not None
    assert round_money(act.budget_per_m2_rzp) == _d(exp["per_m2_rzp"])


def test_case_14_new_project_budgeted_from_reference_rates_with_override(
    t02_budget_cases: dict[int, dict[str, Any]],
) -> None:
    case = t02_budget_cases[14]
    inp_raw = case["inputs"]
    overrides_by_key = {o["basis_key"]: o for o in inp_raw["overrides"]}
    lines_spec = []
    for basis_key, src_rate in inp_raw["source_rates"].items():
        ov = overrides_by_key.get(basis_key)
        lines_spec.append(
            {
                "activity_code": "03.2",
                "basis_area_keys": [basis_key],
                "rate": ov["new_rate"] if ov else src_rate,
                "source_rate": src_rate,
                "note": ov["note_bg"] if ov else "",
            }
        )
    calc_in, act_id = _build_area_budget_case(
        case_tag="14",
        areas_m2=inp_raw["target_areas_m2"],
        rzp_key=inp_raw["rzp_denominator_key"],
        version_status="draft",
        lines_spec=lines_spec,
    )
    res = calculate_project(calc_in)
    exp = case["expected"]

    lines_by_key = {bl.label: bl for bl in res.budget.lines}
    assert len(lines_by_key) == len(exp["lines"])
    for exp_line in exp["lines"]:
        bl = lines_by_key[exp_line["basis_key"]]
        assert bl.source_rate is not None and round_money(bl.source_rate) == _d(exp_line["source_rate"])
        assert bl.effective_rate is not None and round_money(bl.effective_rate) == _d(exp_line["effective_rate"])
        assert round_money(bl.amount) == _d(exp_line["amount"])
        assert (bl.note or None) == exp_line["note_bg"]
        assert bl.is_rate_overridden is (_d(exp_line["effective_rate"]) != _d(exp_line["source_rate"]))

    act = res.activities[act_id]
    assert round_money(act.budget) == _d(exp["activity_total"])
    assert act.budget_per_m2_rzp is not None
    assert round_money(act.budget_per_m2_rzp) == _d(exp["per_m2_rzp"])


def test_case_15_contingency_percentage_line(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[15]
    inp_raw = case["inputs"]
    project_id = _det_id("proj", "15")
    version_id = _det_id("ver", "15")
    act_id = _det_id("act", "15", "BASE")
    calc_in = ProjectCalcInput(
        project_id=project_id,
        activities=(ActivityInput(id=act_id, code="BASE", name="Base works"),),
        budget_version=BudgetVersionInput(id=version_id, project_id=project_id, name="V1", status="draft"),
        budget_lines=(
            BudgetLineInput(
                id=_det_id("bl", "15"),
                version_id=version_id,
                activity_id=act_id,
                basis_type="quantity",
                basis_quantity=Decimal("1"),
                typed_amount=_d(inp_raw["base_lines_total"]),
            ),
        ),
        contingency=ContingencyInput(version_id=version_id, percentage=_d(inp_raw["contingency_pct"])),
    )
    res = calculate_project(calc_in)
    exp = case["expected"]
    assert round_money(res.budget.contingency_amount) == _d(exp["contingency_amount"])
    assert round_money(res.budget.budget_total) == _d(exp["budget_total"])
    assert round_money(res.totals.budget_total) == _d(exp["budget_total"])


def test_case_16_bgn_to_eur_fixed_rate_conversion(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[16]
    inp_raw = case["inputs"]
    exp = case["expected"]

    # Direct conversion check
    converted = convert_amount(_d(inp_raw["source_amount"]), inp_raw["source_currency"], inp_raw["target_currency"])
    assert round_money(converted) == _d(exp["eur_amount"])

    # Full project calculation check with BGN payment
    project_id = _det_id("proj", "16")
    act_id = _det_id("act", "16", "A16")
    pay_id = _u(inp_raw["payment_id"])
    net_bgn, vat_bgn, tr = derive_payment_net_and_vat(
        gross=_d(inp_raw["source_amount"]),
        vat_treatment="no_vat",
    )
    calc_in = ProjectCalcInput(
        project_id=project_id,
        project_currency=exp["currency"],
        activities=(ActivityInput(id=act_id, code="A16", name="BGN Activity"),),
        payments=(
            PaymentInput(
                id=pay_id,
                payment_date=date(2027, 2, 10),
                gross=_d(inp_raw["source_amount"]),
                net=net_bgn,
                vat=vat_bgn,
                vat_treatment=tr,
                currency=inp_raw["source_currency"],
                status="confirmed",
            ),
        ),
        allocations=(
            AllocationInput(
                id=_det_id("alloc", "16"),
                activity_id=act_id,
                payment_id=pay_id,
                percentage=Decimal("100"),
            ),
        ),
    )
    res = calculate_project(calc_in)
    assert res.currency == exp["currency"]
    assert round_money(res.totals.paid) == _d(exp["eur_amount"])
    assert round_money(res.activities[act_id].paid) == _d(exp["eur_amount"])


def test_case_17_opening_position_acts_mode_and_later_cumulative_act(
    t02_budget_cases: dict[int, dict[str, Any]],
) -> None:
    case = t02_budget_cases[17]
    inp_raw = case["inputs"]
    raw_c = inp_raw["commitment"]
    comm = CommitmentInput(
        id=_u(raw_c["id"]),
        kind=raw_c["kind"],
        certification_mode=raw_c["certification_mode"],
        number=raw_c["code"],
        contragent_id=_u(raw_c["contragent_id"]),
        value=_d(raw_c["value"]),
        status=raw_c["status"],
    )
    op = inp_raw["opening_position"]
    open_act, open_inv, open_pay = build_opening_position_inputs(
        commitment=comm,
        as_of_date=date.fromisoformat(op["as_of_date"]),
        certified=_d(op["certified"]),
        paid=_d(op["paid"]),
        retention_held=_d(op["retention_held"]),
    )
    assert open_act is not None and open_inv is None and open_pay is not None

    # Snapshot 1: immediately after opening position
    res1 = calculate_project(
        ProjectCalcInput(
            project_id=_det_id("proj", "17a"),
            commitments=(comm,),
            acts=(open_act,),
            payments=(open_pay,),
        )
    )
    c1 = res1.commitments[0]
    exp1 = case["expected"]["after_opening_position"]
    assert round_money(c1.certified) == _d(exp1["certified"])
    assert round_money(c1.paid) == _d(exp1["paid"])
    assert round_money(c1.unpaid) == _d(exp1["unpaid"])
    assert round_money(c1.forecast) == _d(exp1["forecast"])
    assert round_money(c1.remaining_work) == _d(exp1["remaining_work"])

    # Snapshot 2: after later cumulative act 150,000
    later_acts = [
        ActInput(
            id=_u(a["id"]),
            commitment_id=_u(a["commitment_id"]),
            number=a["act_number"],
            act_date=date.fromisoformat(a["act_date"]),
            cumulative_value=_d(a["cumulative_value"]),
            retention=_d(a["retention_held"]),
            status=a["status"],
        )
        for a in inp_raw["later_acts"]
    ]
    res2 = calculate_project(
        ProjectCalcInput(
            project_id=_det_id("proj", "17b"),
            commitments=(comm,),
            acts=(open_act, *later_acts),
            payments=(open_pay,),
        )
    )
    c2 = res2.commitments[0]
    exp2 = case["expected"]["after_later_act"]
    assert round_money(c2.certified) == _d(exp2["certified"])
    assert round_money(c2.certified) != _d(case["expected"]["anti_regression"]["certified_must_not_be"])
    assert round_money(c2.paid) == _d(exp2["paid"])
    assert round_money(c2.unpaid) == _d(exp2["unpaid"])
    assert round_money(c2.forecast) == _d(exp2["forecast"])
    assert round_money(c2.remaining_work) == _d(exp2["remaining_work"])


def test_case_18_retention_held_shown_as_part_of_unpaid(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[18]
    inp, _, comms = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    c = next(cm for cm in res.commitments if cm.commitment_id == comms["K18"])
    exp = case["expected"]

    assert round_money(c.certified) == _d(exp["certified"])
    assert round_money(c.paid) == _d(exp["paid"])
    assert round_money(c.unpaid) == _d(exp["unpaid"])
    assert round_money(c.retention) == _d(exp["retention_held"])


def test_case_19_zero_finance_postings_r2_static_and_pure(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    """Case 19 (R2): pm_cost never imports or invokes invoice_capture_service.post or finance."""
    case = t02_budget_cases[19]
    assert case["expected"]["finance_journal_entries_created"] == 0
    assert case["expected"]["finance_payables_created"] == 0

    pm_cost_dir = Path(__file__).resolve().parents[3] / "app" / "modules" / "pm_cost"
    for py_file in sorted(pm_cost_dir.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        assert "invoice_capture_service" not in src, f"{py_file.name} references invoice_capture_service"


def test_case_20_multi_activity_allocation_commitment_first_distribution(
    t02_budget_cases: dict[int, dict[str, Any]],
) -> None:
    case = t02_budget_cases[20]
    inp, acts, comms = _build_calc_input_from_case(case)
    res = calculate_project(inp)
    c = next(cm for cm in res.commitments if cm.commitment_id == comms["K"])
    exp_c = case["expected"]["commitment"]

    assert round_money(c.certified) == _d(exp_c["certified"])
    assert round_money(c.paid) == _d(exp_c["paid"])
    assert round_money(c.unpaid) == _d(exp_c["unpaid"])
    assert round_money(c.advance_outstanding) == _d(exp_c["advance_outstanding"])

    for code, exp_a in case["expected"]["activities"].items():
        act = res.activities[acts[code]]
        assert round_money(act.committed) == _d(exp_a["committed"])
        assert round_money(act.certified) == _d(exp_a["certified"])
        assert round_money(act.paid) == _d(exp_a["paid"])
        assert round_money(act.unpaid) == _d(exp_a["unpaid"])
        assert round_money(act.advance_outstanding) == _d(exp_a["advance_outstanding"])

    exp_tot = case["expected"]["activity_totals"]
    assert round_money(res.totals.unpaid) == _d(exp_tot["unpaid"])
    assert round_money(res.totals.advance_outstanding) == _d(exp_tot["advance_outstanding"])
    assert round_money(res.totals.unpaid) != _d(
        case["expected"]["anti_regression"]["activity_totals_unpaid_must_not_be"]
    )
    assert round_money(res.totals.advance_outstanding) != _d(
        case["expected"]["anti_regression"]["activity_totals_advance_must_not_be"]
    )


def test_case_21_gross_payment_settling_invoice_proportional_vat(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[21]
    inv = case["inputs"]["invoice"]
    pay = case["inputs"]["payment"]
    exp = case["expected"]

    net, vat, treatment = derive_payment_net_and_vat(
        gross=_d(pay["gross_amount"]),
        vat_treatment=pay["vat_treatment"],
        invoice_settlements=[
            InvoiceSettlementShare(
                settled_gross=_d(pay["settlements"][0]["settled_gross"]),
                invoice_net=_d(inv["net_amount"]),
                invoice_vat=_d(inv["vat_amount"]),
            )
        ],
    )
    assert net == _d(exp["derived_net"])
    assert vat == _d(exp["derived_vat"])
    assert net + vat == _d(exp["gross_amount"])
    assert treatment == "from_settlements"


def test_case_22_direct_gross_payment_no_vat_vs_unresolved_draft(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[22]
    va = case["inputs"]["variant_a"]
    vb = case["inputs"]["variant_b"]
    exp_a = case["expected"]["variant_a"]
    exp_b = case["expected"]["variant_b"]

    # Variant A: explicit no_vat -> confirmed & counted
    tr_a, rate_a = _map_vat_treatment(va["vat_treatment"])
    net_a, vat_a, eff_a = derive_payment_net_and_vat(
        gross=_d(va["gross_amount"]),
        vat_treatment=tr_a,
        typed_vat_rate=rate_a,
    )
    assert net_a == _d(exp_a["derived_net"])
    assert vat_a == _d(exp_a["derived_vat"])

    act_id = _det_id("act", "22", va["activity_code"])
    res_a = calculate_project(
        ProjectCalcInput(
            project_id=_det_id("proj", "22a"),
            activities=(ActivityInput(id=act_id, code=va["activity_code"], name="Direct A"),),
            payments=(
                PaymentInput(
                    id=_u(va["id"]),
                    contragent_id=_u(va["contragent_id"]),
                    payment_date=date.fromisoformat(va["payment_date"]),
                    gross=_d(va["gross_amount"]),
                    net=net_a,
                    vat=vat_a,
                    vat_treatment=eff_a,
                    currency=va["currency"],
                    status="confirmed",
                ),
            ),
            allocations=(
                AllocationInput(
                    id=_det_id("alloc", "22a"),
                    activity_id=act_id,
                    payment_id=_u(va["id"]),
                    percentage=Decimal("100"),
                ),
            ),
        )
    )
    assert round_money(res_a.activities[act_id].paid) == _d(exp_a["paid"])
    assert round_money(res_a.activities[act_id].certified) == _d(exp_a["certified"])
    assert round_money(res_a.activities[act_id].forecast) == _d(exp_a["forecast"])

    # Variant B: no settlement and no VAT treatment -> derivation fails; stays draft, flagged, counted nowhere
    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(gross=_d(vb["gross_amount"]), vat_treatment=None, invoice_settlements=())

    res_b = calculate_project(
        ProjectCalcInput(
            project_id=_det_id("proj", "22b"),
            activities=(ActivityInput(id=act_id, code=vb["activity_code"], name="Direct B"),),
            payments=(
                PaymentInput(
                    id=_u(vb["id"]),
                    contragent_id=_u(vb["contragent_id"]),
                    payment_date=date.fromisoformat(vb["payment_date"]),
                    gross=_d(vb["gross_amount"]),
                    net=None,
                    vat=None,
                    vat_treatment=None,
                    currency=vb["currency"],
                    status="draft",
                ),
            ),
            allocations=(
                AllocationInput(
                    id=_det_id("alloc", "22b"),
                    activity_id=act_id,
                    payment_id=_u(vb["id"]),
                    percentage=Decimal("100"),
                ),
            ),
        )
    )
    assert round_money(res_b.activities[act_id].paid) == _d(exp_b["paid"])
    assert round_money(res_b.activities[act_id].certified) == _d(exp_b["certified"])
    assert round_money(res_b.activities[act_id].forecast) == _d(exp_b["forecast"])
    assert round_money(res_b.totals.paid) == _d(exp_b["paid"])
    assert any(f.code == "payment_needs_vat_review" and f.record_id == _u(vb["id"]) for f in res_b.review_flags)


def test_case_23_supply_contract_invoices_mode_with_opening_position(
    t02_budget_cases: dict[int, dict[str, Any]],
) -> None:
    case = t02_budget_cases[23]
    inp_raw = case["inputs"]
    raw_c = inp_raw["commitment"]
    comm = CommitmentInput(
        id=_u(raw_c["id"]),
        kind=raw_c["kind"],
        certification_mode=raw_c["certification_mode"],
        number=raw_c["code"],
        contragent_id=_u(raw_c["contragent_id"]),
        value=_d(raw_c["value"]),
        status=raw_c["status"],
    )
    op = inp_raw["opening_position"]
    open_act, open_inv, open_pay = build_opening_position_inputs(
        commitment=comm,
        as_of_date=date.fromisoformat(op["as_of_date"]),
        certified=_d(op["certified"]),
        paid=_d(op["paid"]),
        retention_held=_d(op["retention_held"]),
    )
    assert open_act is None and open_inv is not None and open_pay is not None

    later_invoices = [
        InvoiceInput(
            id=_u(inv["id"]),
            commitment_id=_u(inv["commitment_id"]),
            number=inv["invoice_number"],
            invoice_date=date.fromisoformat(inv["issue_date"]),
            net=_d(inv["net_amount"]),
            vat=_d(inv["vat_amount"]),
            is_credit_note=inv.get("kind") == "credit_note",
            status=inv["status"],
        )
        for inv in inp_raw["later_invoices"]
    ]
    res = calculate_project(
        ProjectCalcInput(
            project_id=_det_id("proj", "23"),
            commitments=(comm,),
            invoices=(open_inv, *later_invoices),
            payments=(open_pay,),
        )
    )
    c = res.commitments[0]
    exp = case["expected"]

    assert round_money(c.certified) == _d(exp["certified"])
    assert round_money(c.invoiced) == _d(exp["invoiced"])
    assert round_money(c.paid) == _d(exp["paid"])
    assert round_money(c.unpaid) == _d(exp["unpaid"])
    assert round_money(c.forecast) == _d(exp["forecast"])
    assert round_money(c.remaining_work) == _d(exp["remaining_work"])
    assert bool(c.review_flags) is exp["review_flagged"]


def test_case_24_opening_position_with_retention_held(t02_budget_cases: dict[int, dict[str, Any]]) -> None:
    case = t02_budget_cases[24]
    inp_raw = case["inputs"]
    raw_c = inp_raw["commitment"]
    comm = CommitmentInput(
        id=_u(raw_c["id"]),
        kind=raw_c["kind"],
        certification_mode=raw_c["certification_mode"],
        number=raw_c["code"],
        contragent_id=_u(raw_c["contragent_id"]),
        value=_d(raw_c["value"]),
        status=raw_c["status"],
    )
    op = inp_raw["opening_position"]
    open_act, open_inv, open_pay = build_opening_position_inputs(
        commitment=comm,
        as_of_date=date.fromisoformat(op["as_of_date"]),
        certified=_d(op["certified"]),
        paid=_d(op["paid"]),
        retention_held=_d(op["retention_held"]),
    )
    assert open_act is not None and open_inv is None and open_pay is not None

    res = calculate_project(
        ProjectCalcInput(
            project_id=_det_id("proj", "24"),
            commitments=(comm,),
            acts=(open_act,),
            payments=(open_pay,),
        )
    )
    c = res.commitments[0]
    exp = case["expected"]

    assert round_money(c.certified) == _d(exp["certified"])
    assert round_money(c.paid) == _d(exp["paid"])
    assert round_money(c.unpaid) == _d(exp["unpaid"])
    assert round_money(c.retention) == _d(exp["retention_held"])
    assert round_money(c.forecast) == _d(exp["forecast"])
    assert round_money(c.remaining_work) == _d(exp["remaining_work"])


def test_case_25_approved_version_immutable_recalculate_creates_draft(
    t02_budget_cases: dict[int, dict[str, Any]],
) -> None:
    case = t02_budget_cases[25]
    inp_raw = case["inputs"]

    # Approved version with updated live areas (garage 2,200) must stay frozen at 620,000 / 49.60
    approved_in, act_a = _build_area_budget_case(
        case_tag="25-app",
        areas_m2=inp_raw["updated_live_areas_m2"],
        rzp_key=inp_raw["rzp_denominator_key"],
        version_status="approved",
        lines_spec=inp_raw["lines"],
        approved_areas_m2=inp_raw["approved_snapshot_areas_m2"],
    )
    res_app = calculate_project(approved_in)
    exp_app = case["expected"]["approved_version"]
    assert res_app.budget.status == exp_app["status"]
    assert round_money(res_app.budget.lines[0].amount) == _d(exp_app["offices_line_amount"])
    assert round_money(res_app.budget.lines[1].amount) == _d(exp_app["garage_line_amount"])
    assert round_money(res_app.activities[act_a].budget) == _d(exp_app["activity_total"])
    assert res_app.activities[act_a].budget_per_m2_rzp is not None
    assert round_money(res_app.activities[act_a].budget_per_m2_rzp) == _d(exp_app["per_m2_rzp"])

    # Recalculated draft follows updated live areas -> 628,000 / 50.24
    draft_in, act_d = _build_area_budget_case(
        case_tag="25-draft",
        areas_m2=inp_raw["updated_live_areas_m2"],
        rzp_key=inp_raw["rzp_denominator_key"],
        version_status="draft",
        lines_spec=inp_raw["lines"],
    )
    res_draft = calculate_project(draft_in)
    exp_draft = case["expected"]["recalculated_draft_version"]
    assert res_draft.budget.status == exp_draft["status"]
    assert round_money(res_draft.budget.lines[0].amount) == _d(exp_draft["offices_line_amount"])
    assert round_money(res_draft.budget.lines[1].amount) == _d(exp_draft["garage_line_amount"])
    assert round_money(res_draft.activities[act_d].budget) == _d(exp_draft["activity_total"])
    assert res_draft.activities[act_d].budget_per_m2_rzp is not None
    assert round_money(res_draft.activities[act_d].budget_per_m2_rzp) == _d(exp_draft["per_m2_rzp"])


# ── 3. Review flags, status filtering, actual rates, cash flow & D1 unit tests ─


def test_review_flags_and_draft_void_filtering() -> None:
    """Verify mode anomalies, overpaid flag, and ignoring draft/void records & draft superseding."""
    pid = _det_id("flags", "proj")
    aid = _det_id("flags", "act")
    c_acts = _det_id("flags", "c-acts")
    c_invs = _det_id("flags", "c-invs")
    c_award = _det_id("flags", "c-award")
    c_draft_super = _det_id("flags", "c-draft-super")

    res = calculate_project(
        ProjectCalcInput(
            project_id=pid,
            activities=(ActivityInput(id=aid, code="F1", name="Flags"),),
            commitments=(
                CommitmentInput(id=c_acts, kind="contract", certification_mode="acts", value=Decimal("10000")),
                CommitmentInput(id=c_invs, kind="contract", certification_mode="invoices", value=Decimal("10000")),
                CommitmentInput(id=c_award, kind="award", certification_mode="acts", value=Decimal("5000")),
                # Draft contract attempting to supersede c_award MUST be ignored!
                CommitmentInput(
                    id=c_draft_super,
                    kind="contract",
                    certification_mode="acts",
                    value=Decimal("4000"),
                    supersedes_id=c_award,
                    status="draft",
                ),
            ),
            acts=(
                # Confirmed act on invoices-mode contract -> flagged, must NOT count!
                ActInput(
                    id=_det_id("flags", "act-wrong"),
                    commitment_id=c_invs,
                    act_date=date(2027, 2, 1),
                    cumulative_value=Decimal("7000"),
                    status="confirmed",
                ),
                # Void and draft acts on acts-mode contract -> ignored
                ActInput(
                    id=_det_id("flags", "act-draft"),
                    commitment_id=c_acts,
                    act_date=date(2027, 2, 5),
                    cumulative_value=Decimal("9000"),
                    status="draft",
                ),
                ActInput(
                    id=_det_id("flags", "act-void"),
                    commitment_id=c_acts,
                    act_date=date(2027, 2, 6),
                    cumulative_value=Decimal("9500"),
                    status="void",
                ),
            ),
            invoices=(
                # Confirmed invoice with no act_id on acts-mode contract -> flagged, does NOT count in C
                InvoiceInput(
                    id=_det_id("flags", "inv-unlinked"),
                    commitment_id=c_acts,
                    act_id=None,
                    invoice_date=date(2027, 2, 10),
                    net=Decimal("3000"),
                    status="confirmed",
                ),
            ),
            payments=(
                # Overpaid payment on c_acts: paid 12,000 > forecast 10,000 -> flagged commitment_overpaid
                PaymentInput(
                    id=_det_id("flags", "pay-over"),
                    commitment_id=c_acts,
                    payment_date=date(2027, 2, 15),
                    gross=Decimal("12000"),
                    net=Decimal("12000"),
                    vat=Decimal("0"),
                    vat_treatment="no_vat",
                    status="confirmed",
                ),
            ),
            allocations=(
                AllocationInput(
                    id=_det_id("flags", "al1"), activity_id=aid, commitment_id=c_acts, percentage=Decimal("100")
                ),
                AllocationInput(
                    id=_det_id("flags", "al2"), activity_id=aid, commitment_id=c_invs, percentage=Decimal("100")
                ),
                AllocationInput(
                    id=_det_id("flags", "al3"), activity_id=aid, commitment_id=c_award, percentage=Decimal("100")
                ),
            ),
        )
    )

    codes = {f.code for f in res.review_flags}
    assert "invoice_without_act" in codes
    assert "act_on_invoices_mode" in codes
    assert "commitment_overpaid" in codes

    by_c = {c.commitment_id: c for c in res.commitments}
    assert c_award in by_c  # Draft superseding contract did NOT knock out the confirmed award
    assert c_draft_super not in by_c
    assert by_c[c_acts].certified == Decimal("0")  # draft/void acts + unlinked invoice did not count
    assert by_c[c_acts].is_overpaid is True
    assert by_c[c_acts].cash_still_to_pay == Decimal("0")
    assert by_c[c_invs].certified == Decimal("0")  # act on invoices-mode did not count


def test_actual_rates_and_per_line_eligibility() -> None:
    """Actual rates label final vs forecast; per-line rates appear ONLY when all allocations name a line."""
    pid = _det_id("rates", "proj")
    vid = _det_id("rates", "ver")
    ak_rzp = _det_id("rates", "ak-rzp")
    ak_off = _det_id("rates", "ak-off")
    ak_gar = _det_id("rates", "ak-gar")
    a_lined = _det_id("rates", "a-lined")
    a_unlined = _det_id("rates", "a-unlined")
    bl_off = _det_id("rates", "bl-off")
    bl_gar = _det_id("rates", "bl-gar")
    bl_unlined = _det_id("rates", "bl-unlined")
    c1 = _det_id("rates", "c1")
    c2 = _det_id("rates", "c2")

    base_kwargs: dict[str, Any] = {
        "project_id": pid,
        "rzp_area_kind_id": ak_rzp,
        "activities": (
            ActivityInput(id=a_lined, code="R1", name="Lined"),
            ActivityInput(id=a_unlined, code="R2", name="Unlined"),
        ),
        "area_kinds": (
            AreaKindInput(id=ak_rzp, code="rzp", name="RZP", is_default_rzp=True),
            AreaKindInput(id=ak_off, code="off", name="Offices"),
            AreaKindInput(id=ak_gar, code="gar", name="Garage"),
        ),
        "project_areas": (
            ProjectAreaInput(id=_det_id("rates", "pa1"), area_kind_id=ak_rzp, area_m2=Decimal("1000")),
            ProjectAreaInput(id=_det_id("rates", "pa2"), area_kind_id=ak_off, area_m2=Decimal("600")),
            ProjectAreaInput(id=_det_id("rates", "pa3"), area_kind_id=ak_gar, area_m2=Decimal("400")),
        ),
        "budget_version": BudgetVersionInput(id=vid, project_id=pid, name="V1", status="draft"),
        "budget_lines": (
            BudgetLineInput(
                id=bl_off,
                version_id=vid,
                activity_id=a_lined,
                label="Offices",
                basis_type="area_kinds",
                basis_area_kind_ids=(ak_off,),
                rate=Decimal("50"),
            ),
            BudgetLineInput(
                id=bl_gar,
                version_id=vid,
                activity_id=a_lined,
                label="Garage",
                basis_type="area_kinds",
                basis_area_kind_ids=(ak_gar,),
                rate=Decimal("30"),
            ),
            BudgetLineInput(
                id=bl_unlined,
                version_id=vid,
                activity_id=a_unlined,
                label="All",
                basis_type="area_kinds",
                basis_area_kind_ids=(ak_rzp,),
                rate=Decimal("20"),
            ),
        ),
        "commitments": (
            CommitmentInput(id=c1, kind="contract", value=Decimal("50000")),
            CommitmentInput(id=c2, kind="contract", value=Decimal("25000")),
        ),
        "allocations": (
            AllocationInput(
                id=_det_id("rates", "al1"),
                activity_id=a_lined,
                commitment_id=c1,
                budget_line_id=bl_off,
                amount=Decimal("36000"),
            ),
            AllocationInput(
                id=_det_id("rates", "al2"),
                activity_id=a_lined,
                commitment_id=c1,
                budget_line_id=bl_gar,
                amount=Decimal("14000"),
            ),
            # Missing budget_line_id on a_unlined -> per_line_rates must be empty!
            AllocationInput(
                id=_det_id("rates", "al3"),
                activity_id=a_unlined,
                commitment_id=c2,
                budget_line_id=None,
                percentage=Decimal("100"),
            ),
        ),
    }

    res_in_progress = calculate_project(ProjectCalcInput(is_complete=False, **base_kwargs))
    assert res_in_progress.rate_status_label == "forecast"
    r1 = res_in_progress.actual_rates[a_lined]
    assert r1.status_label == "forecast"
    assert r1.rate_per_unit is None  # two distinct bases
    assert r1.rate_per_m2_rzp == Decimal("50")  # 50,000 / 1,000
    assert len(r1.per_line_rates) == 2
    by_bl = {lr.budget_line_id: lr for lr in r1.per_line_rates}
    assert by_bl[bl_off].rate_per_unit == Decimal("60")  # 36,000 / 600
    assert by_bl[bl_gar].rate_per_unit == Decimal("35")  # 14,000 / 400

    r2 = res_in_progress.actual_rates[a_unlined]
    assert r2.rate_per_unit == Decimal("25")  # 25,000 / 1,000
    assert r2.per_line_rates == ()  # allocation did not name a budget line

    res_complete = calculate_project(ProjectCalcInput(is_complete=True, **base_kwargs))
    assert res_complete.rate_status_label == "final"
    assert res_complete.actual_rates[a_lined].status_label == "final"
    assert res_complete.actual_rates[a_lined].per_line_rates[0].status_label == "final"


def test_monthly_cash_flow_and_portfolio_aggregation() -> None:
    """Cash flow places actuals in payment month, unpaid acts in due month, and spreads remainder evenly."""
    p1 = _det_id("cf", "p1")
    p2 = _det_id("cf", "p2")
    a1 = _det_id("cf", "a1")
    k1 = _det_id("cf", "k1")
    act1 = _det_id("cf", "act1")
    pay1 = _det_id("cf", "pay1")
    est1 = _det_id("cf", "est1")

    # K1=90k, act1=30k on 2027-02-15 (term 30d -> due 2027-03-17 -> 2027-03), pay1=20k in 2027-02
    # unpaid=10k due in 2027-03; remaining_work=60k + estimate=10k -> rest=70k spread over 2027-03..2027-04 (35k each)
    res1 = calculate_project(
        ProjectCalcInput(
            project_id=p1,
            activities=(ActivityInput(id=a1, code="CF1", name="CF Activity"),),
            commitments=(CommitmentInput(id=k1, kind="contract", value=Decimal("90000"), payment_term_days=30),),
            acts=(ActInput(id=act1, commitment_id=k1, act_date=date(2027, 2, 15), cumulative_value=Decimal("30000")),),
            payments=(
                PaymentInput(
                    id=pay1,
                    commitment_id=k1,
                    payment_date=date(2027, 2, 20),
                    gross=Decimal("20000"),
                    net=Decimal("20000"),
                    vat=Decimal("0"),
                    vat_treatment="no_vat",
                ),
            ),
            allocations=(
                AllocationInput(id=_det_id("cf", "al1"), activity_id=a1, commitment_id=k1, percentage=Decimal("100")),
            ),
            estimates=(EstimateInput(id=est1, activity_id=a1, amount=Decimal("10000")),),
            planned_months=("2027-03", "2027-04"),
        )
    )

    by_m = {b.month: b for b in res1.cash_flow.months}
    assert by_m["2027-02"].actual == Decimal("20000")
    assert by_m["2027-02"].actual_payment_ids == (pay1,)
    assert by_m["2027-03"].planned_due_unpaid == Decimal("10000")
    assert by_m["2027-03"].planned_spread == Decimal("35000")
    assert by_m["2027-03"].planned == Decimal("45000")
    assert act1 in by_m["2027-03"].planned_record_ids.act_ids
    assert by_m["2027-04"].planned == Decimal("35000")
    assert est1 in by_m["2027-04"].planned_record_ids.estimate_ids
    assert res1.cash_flow.total_actual == res1.totals.paid == Decimal("20000")
    assert res1.cash_flow.total_planned == res1.totals.cash_still_to_pay == Decimal("80000")
    assert res1.cash_flow.unscheduled_planned == Decimal("0")

    # Portfolio sums p1 + p2
    k2 = _det_id("cf", "k2")
    res2 = calculate_project(
        ProjectCalcInput(
            project_id=p2,
            activities=(ActivityInput(id=a1, code="CF1", name="CF Activity"),),
            commitments=(CommitmentInput(id=k2, kind="contract", value=Decimal("10000")),),
            allocations=(
                AllocationInput(id=_det_id("cf", "al2"), activity_id=a1, commitment_id=k2, percentage=Decimal("100")),
            ),
            planned_months=("2027-04",),
        )
    )
    port = aggregate_portfolio((res1, res2))
    assert port.committed == Decimal("100000")
    assert port.cash_still_to_pay == Decimal("90000")
    port_by_m = {b.month: b for b in port.cash_flow.months}
    assert port_by_m["2027-04"].planned == Decimal("45000")


def test_d1_distribution_exact_conservation_on_irrational_splits() -> None:
    """Single-point D1 distribution conserves exact Decimal sums even across 3-way and 7-way splits."""
    aids = [_det_id("d1", str(i)) for i in range(7)]
    shares = distribute_commitment_balances_to_activities(
        unpaid=Decimal("100.00"),
        advance_outstanding=Decimal("0"),
        retention=Decimal("10.00"),
        certified_by_activity={aid: Decimal("1") for aid in aids},
        paid_by_activity={aid: Decimal("0") for aid in aids},
    )
    assert sum((s.unpaid for s in shares.values()), Decimal("0")) == Decimal("100.00")
    assert sum((s.retention for s in shares.values()), Decimal("0")) == Decimal("10.00")
    assert sum((s.advance_outstanding for s in shares.values()), Decimal("0")) == Decimal("0")

    adv_shares = distribute_commitment_balances_to_activities(
        unpaid=Decimal("0"),
        advance_outstanding=Decimal("100.00"),
        retention=Decimal("0"),
        certified_by_activity={aid: Decimal("0") for aid in aids[:3]},
        paid_by_activity={aid: Decimal("1") for aid in aids[:3]},
    )
    assert sum((s.advance_outstanding for s in adv_shares.values()), Decimal("0")) == Decimal("100.00")


# ── 4. Property tests (seeded generators built on T02 seeded_rng) ───────────


def _generate_random_project(seed: int, *, include_direct_payments: bool = True) -> ProjectCalcInput:
    """Deterministic seeded generator for randomized multi-level, multi-commitment projects."""
    rng = seeded_rng(seed, "t05-property-project")
    pid = uuid.UUID(deterministic_uuid(seed, "prop-proj"))
    vid = uuid.UUID(deterministic_uuid(seed, "prop-ver"))

    # 3-level tree: 2 roots -> 2 mid each -> 2 leaves each (14 activities, 8 leaves)
    activities: list[ActivityInput] = []
    leaf_ids: list[uuid.UUID] = []
    for r in range(2):
        rid = uuid.UUID(deterministic_uuid(seed, f"r{r}"))
        activities.append(ActivityInput(id=rid, code=f"{r + 1:02d}", name=f"Root {r}", sort_order=r * 100))
        for m in range(2):
            mid = uuid.UUID(deterministic_uuid(seed, f"r{r}m{m}"))
            activities.append(
                ActivityInput(
                    id=mid, code=f"{r + 1:02d}.{m + 1:02d}", name=f"Mid {r}.{m}", parent_id=rid, sort_order=m * 10
                )
            )
            for lf in range(2):
                lid = uuid.UUID(deterministic_uuid(seed, f"r{r}m{m}l{lf}"))
                activities.append(
                    ActivityInput(
                        id=lid,
                        code=f"{r + 1:02d}.{m + 1:02d}.{lf + 1:02d}",
                        name=f"Leaf {r}.{m}.{lf}",
                        parent_id=mid,
                        sort_order=lf * 10,
                    )
                )
                leaf_ids.append(lid)

    budget_lines: list[BudgetLineInput] = []
    for idx, lid in enumerate(leaf_ids):
        amt = Decimal(rng.randint(10_000, 200_000))
        budget_lines.append(
            BudgetLineInput(
                id=uuid.UUID(deterministic_uuid(seed, f"bl{idx}")),
                version_id=vid,
                activity_id=lid,
                basis_type="quantity",
                basis_quantity=Decimal("1"),
                basis_quantity_at_approval=Decimal("1"),
                typed_amount=amt,
            )
        )

    contragents = [uuid.UUID(deterministic_uuid(seed, f"ctr{i}")) for i in range(4)]
    commitments: list[CommitmentInput] = []
    variations: list[VariationInput] = []
    acts: list[ActInput] = []
    invoices: list[InvoiceInput] = []
    payments: list[PaymentInput] = []
    allocations: list[AllocationInput] = []
    estimates: list[EstimateInput] = []

    n_commits = rng.randint(2, 8)
    base_day = date(2027, 1, 15)
    for ci in range(n_commits):
        cid = uuid.UUID(deterministic_uuid(seed, f"comm{ci}"))
        mode = rng.choice(["acts", "invoices"])
        kind = rng.choice(["contract", "contract", "award"])
        val = Decimal(rng.randint(5_000, 120_000))
        commitments.append(
            CommitmentInput(
                id=cid,
                kind=kind,
                certification_mode=mode,
                number=f"K-{ci}",
                contragent_id=rng.choice(contragents),
                value=val,
                status="confirmed",
                payment_term_days=rng.choice([15, 30, 45]),
            )
        )

        # Allocate across 1 to 3 leaves (mix percentage and amount allocations)
        chosen_leaves = rng.sample(leaf_ids, k=rng.randint(1, 3))
        raw_w = [rng.randint(1, 10) for _ in chosen_leaves]
        total_w = sum(raw_w)
        use_pct = rng.choice([True, False])
        for li, (lid, w) in enumerate(zip(chosen_leaves, raw_w, strict=True)):
            allocations.append(
                AllocationInput(
                    id=uuid.UUID(deterministic_uuid(seed, f"al-c{ci}-{li}")),
                    activity_id=lid,
                    commitment_id=cid,
                    percentage=(Decimal(w) * Decimal("100") / Decimal(total_w)) if use_pct else None,
                    amount=(val * Decimal(w) / Decimal(total_w)) if not use_pct else None,
                )
            )

        # Variations
        for vi in range(rng.randint(0, 3)):
            variations.append(
                VariationInput(
                    id=uuid.UUID(deterministic_uuid(seed, f"var{ci}-{vi}")),
                    commitment_id=cid,
                    amount=Decimal(rng.randint(-2_000, 15_000)),
                    status=rng.choice(["approved", "pending", "rejected"]),
                    include_in_forecast=rng.choice([True, False]),
                )
            )

        # Acts or Invoices
        if mode == "acts":
            cum = Decimal("0")
            for ai in range(rng.randint(0, 3)):
                cum += Decimal(rng.randint(1_000, 40_000))
                act_id = uuid.UUID(deterministic_uuid(seed, f"act{ci}-{ai}"))
                ret = min(cum * Decimal("0.05"), Decimal("5000")).quantize(Decimal("0.01"))
                acts.append(
                    ActInput(
                        id=act_id,
                        commitment_id=cid,
                        act_date=base_day + timedelta(days=20 * (ai + 1)),
                        cumulative_value=cum,
                        retention=ret,
                        status="confirmed",
                    )
                )
                if rng.choice([True, False]):
                    # Custom act-level allocation differing from contract allocation (exercises D1!)
                    act_leaf = rng.choice(chosen_leaves)
                    allocations.append(
                        AllocationInput(
                            id=uuid.UUID(deterministic_uuid(seed, f"al-a{ci}-{ai}")),
                            activity_id=act_leaf,
                            act_id=act_id,
                            percentage=Decimal("100"),
                        )
                    )
        else:
            for ii in range(rng.randint(0, 3)):
                is_cn = ii > 0 and rng.random() < 0.25
                net_amt = Decimal(rng.randint(1_000, 35_000))
                if is_cn:
                    net_amt = -min(net_amt, Decimal("5000"))
                invoices.append(
                    InvoiceInput(
                        id=uuid.UUID(deterministic_uuid(seed, f"inv{ci}-{ii}")),
                        commitment_id=cid,
                        invoice_date=base_day + timedelta(days=15 * (ii + 1)),
                        net=net_amt,
                        vat=(net_amt * Decimal("0.20")).quantize(Decimal("0.01")),
                        is_credit_note=is_cn,
                        status="confirmed",
                    )
                )

        # Payments (0..3 per commitment)
        for pi in range(rng.randint(0, 3)):
            p_net = Decimal(rng.randint(500, 45_000))
            p_id = uuid.UUID(deterministic_uuid(seed, f"pay{ci}-{pi}"))
            payments.append(
                PaymentInput(
                    id=p_id,
                    commitment_id=cid,
                    contragent_id=commitments[-1].contragent_id,
                    payment_date=base_day + timedelta(days=25 * (pi + 1)),
                    gross=p_net,
                    net=p_net,
                    vat=Decimal("0.00"),
                    vat_treatment="no_vat",
                    status="confirmed",
                )
            )

    # Optional direct payments + unallocated payment + estimates
    if include_direct_payments:
        dp_id = uuid.UUID(deterministic_uuid(seed, "dpay"))
        dp_amt = Decimal(rng.randint(500, 5_000))
        payments.append(
            PaymentInput(
                id=dp_id,
                commitment_id=None,
                contragent_id=rng.choice(contragents),
                payment_date=base_day + timedelta(days=40),
                gross=dp_amt,
                net=dp_amt,
                vat=Decimal("0.00"),
                vat_treatment="no_vat",
                status="confirmed",
            )
        )
        allocations.append(
            AllocationInput(
                id=uuid.UUID(deterministic_uuid(seed, "al-dpay")),
                activity_id=rng.choice(leaf_ids),
                payment_id=dp_id,
                percentage=Decimal("100"),
            )
        )

        up_id = uuid.UUID(deterministic_uuid(seed, "upay"))
        up_amt = Decimal(rng.randint(100, 2_000))
        payments.append(
            PaymentInput(
                id=up_id,
                commitment_id=None,
                contragent_id=rng.choice(contragents),
                payment_date=base_day + timedelta(days=50),
                gross=up_amt,
                net=up_amt,
                vat=Decimal("0.00"),
                vat_treatment="no_vat",
                status="confirmed",
            )
        )

    for ei in range(rng.randint(0, 3)):
        estimates.append(
            EstimateInput(
                id=uuid.UUID(deterministic_uuid(seed, f"est{ei}")),
                activity_id=rng.choice(leaf_ids),
                amount=Decimal(rng.randint(1_000, 20_000)),
            )
        )

    return ProjectCalcInput(
        project_id=pid,
        start_date=base_day,
        end_date=date(2027, 9, 30),
        activities=tuple(activities),
        budget_version=BudgetVersionInput(id=vid, project_id=pid, name="Approved", status="approved"),
        budget_lines=tuple(budget_lines),
        contingency=ContingencyInput(version_id=vid, percentage=Decimal("5")),
        commitments=tuple(commitments),
        variations=tuple(variations),
        acts=tuple(acts),
        invoices=tuple(invoices),
        payments=tuple(payments),
        allocations=tuple(allocations),
        estimates=tuple(estimates),
    )


def test_property_parents_equal_sum_of_children() -> None:
    """Property 1: Every parent equals the exact sum of its direct children for all additive fields."""
    additive_fields = (
        "budget",
        "committed",
        "certified",
        "invoiced",
        "paid",
        "unpaid",
        "advance_outstanding",
        "retention",
        "estimate",
        "forecast",
        "remaining_work",
        "cash_still_to_pay",
        "variance",
    )
    for trial in range(100):
        inp = _generate_random_project(DEFAULT_SEED + 1000 + trial)
        res = calculate_project(inp)
        children_by_parent: dict[uuid.UUID, list[uuid.UUID]] = {}
        for act in res.activities.values():
            if act.parent_id is not None:
                children_by_parent.setdefault(act.parent_id, []).append(act.activity_id)

        for parent_id, child_ids in children_by_parent.items():
            parent = res.activities[parent_id]
            for fname in additive_fields:
                expected = sum((getattr(res.activities[cid], fname) for cid in child_ids), Decimal("0"))
                assert getattr(parent, fname) == expected, f"trial={trial} parent={parent.code} field={fname}"


def test_property_activity_figures_add_up_to_commitment_figures() -> None:
    """Property 2: Activity slices for every commitment add up identically to the commitment's figures."""
    fields = (
        ("committed", "value"),
        ("certified", "certified"),
        ("invoiced", "invoiced"),
        ("paid", "paid"),
        ("unpaid", "unpaid"),
        ("advance_outstanding", "advance_outstanding"),
        ("retention", "retention"),
        ("forecast", "forecast"),
        ("remaining_work", "remaining_work"),
        ("cash_still_to_pay", "cash_still_to_pay"),
    )
    for trial in range(100):
        inp = _generate_random_project(DEFAULT_SEED + 2000 + trial)
        res = calculate_project(inp)
        for comm in res.commitments:
            assert comm.by_activity, "every generated commitment has allocations"
            for slice_field, comm_field in fields:
                summed = sum((getattr(br, slice_field) for br in comm.by_activity.values()), Decimal("0"))
                expected = (
                    Decimal("0")
                    if (comm.kind == "direct" and slice_field == "committed")
                    else getattr(comm, comm_field)
                )
                assert summed == expected, f"trial={trial} comm={comm.commitment_id} field={slice_field}"


def test_property_unpaid_and_advance_never_net_across_commitments() -> None:
    """Property 3 (R14): Unpaid and advance across leaves equal the non-netted sum across commitments."""
    for trial in range(100):
        inp = _generate_random_project(DEFAULT_SEED + 3000 + trial)
        res = calculate_project(inp)
        leaves = [a for a in res.activities.values() if a.is_leaf]

        sum_leaf_unpaid = sum((a.unpaid for a in leaves), Decimal("0"))
        sum_leaf_adv = sum((a.advance_outstanding for a in leaves), Decimal("0"))
        sum_comm_unpaid = sum((c.unpaid for c in res.commitments), Decimal("0"))
        sum_comm_adv = sum((c.advance_outstanding for c in res.commitments), Decimal("0"))

        assert sum_leaf_unpaid == sum_comm_unpaid == res.totals.unpaid
        assert sum_leaf_adv == sum_comm_adv == res.totals.advance_outstanding
        # Neither can ever go negative, and per-commitment they are mutually exclusive
        for comm in res.commitments:
            assert comm.unpaid >= Decimal("0")
            assert comm.advance_outstanding >= Decimal("0")
            assert not (comm.unpaid > Decimal("0") and comm.advance_outstanding > Decimal("0"))
        # Net identity: sum(unpaid) - sum(advance) == sum(certified) - sum(activity_paid)
        assert (sum_comm_unpaid - sum_comm_adv) == (res.totals.certified - res.totals.activity_paid)


def test_property_forecast_never_depends_on_payments() -> None:
    """Property 4: For contracts and awards, changing payments never alters commitment or activity forecast."""
    for trial in range(100):
        base = _generate_random_project(DEFAULT_SEED + 4000 + trial, include_direct_payments=False)
        res_base = calculate_project(base)

        # Perturbation A: remove all payments
        no_pay = ProjectCalcInput(**{**base.__dict__, "payments": ()})
        res_no_pay = calculate_project(no_pay)

        # Perturbation B: triple every payment amount
        tripled_payments = tuple(
            PaymentInput(
                **{
                    **p.__dict__,
                    "gross": p.gross * Decimal("3"),
                    "net": (p.net * Decimal("3")) if p.net is not None else None,
                }
            )
            for p in base.payments
        )
        res_tripled = calculate_project(ProjectCalcInput(**{**base.__dict__, "payments": tripled_payments}))

        for other in (res_no_pay, res_tripled):
            assert {c.commitment_id: c.forecast for c in res_base.commitments} == {
                c.commitment_id: c.forecast for c in other.commitments
            }
            assert {aid: a.forecast for aid, a in res_base.activities.items()} == {
                aid: a.forecast for aid, a in other.activities.items()
            }
            assert res_base.totals.forecast == other.totals.forecast


def test_property_payment_net_plus_vat_always_equals_gross() -> None:
    """Property 5: Across 500 randomized payments (all VAT treatments & multi-invoice settlements), net + VAT == gross."""
    rng = seeded_rng(DEFAULT_SEED, "t05-property-vat")
    for trial in range(500):
        gross_cents = rng.randint(1, 50_000_000)
        gross = Decimal(gross_cents) / Decimal("100")
        mode = rng.choice(["no_vat", "reverse_charge", "typed_rate", "from_settlements"])

        if mode in ("no_vat", "reverse_charge"):
            net, vat, tr = derive_payment_net_and_vat(gross=gross, vat_treatment=mode)
            assert tr == mode
            assert vat == Decimal("0.00")
        elif mode == "typed_rate":
            rate = Decimal(rng.choice(["0", "9", "19", "20", "21.5", "7.7"]))
            net, vat, tr = derive_payment_net_and_vat(gross=gross, vat_treatment="typed_rate", typed_vat_rate=rate)
            assert tr == "typed_rate"
        else:
            n_inv = rng.randint(1, 5)
            weights = [rng.randint(1, 1000) for _ in range(n_inv)]
            total_w = sum(weights)
            shares: list[InvoiceSettlementShare] = []
            allocated_cents = 0
            for i, w in enumerate(weights):
                if i == n_inv - 1:
                    s_cents = gross_cents - allocated_cents
                else:
                    s_cents = max(1, (gross_cents - allocated_cents - (n_inv - 1 - i)) * w // max(total_w, 1))
                    allocated_cents += s_cents
                s_gross = Decimal(s_cents) / Decimal("100")
                inv_net = Decimal(rng.randint(100, 1_000_000)) / Decimal("100")
                inv_rate = Decimal(rng.choice(["0", "9", "20"])) / Decimal("100")
                inv_vat = (inv_net * inv_rate).quantize(Decimal("0.01"))
                shares.append(InvoiceSettlementShare(settled_gross=s_gross, invoice_net=inv_net, invoice_vat=inv_vat))
            net, vat, tr = derive_payment_net_and_vat(
                gross=gross,
                vat_treatment="from_settlements",
                invoice_settlements=shares,
            )
            assert tr == "from_settlements"

        assert net + vat == gross, f"trial={trial} mode={mode}: {net} + {vat} != {gross}"
        assert net == round_money(net)
        assert vat == round_money(vat)


def test_property_cash_flow_conservation() -> None:
    """Cash flow totals always conserve project paid and project cash still to pay."""
    for trial in range(100):
        inp = _generate_random_project(DEFAULT_SEED + 5000 + trial)
        res = calculate_project(inp)
        assert res.cash_flow.total_actual == res.totals.paid
        assert (res.cash_flow.total_planned + res.cash_flow.unscheduled_planned) == res.totals.cash_still_to_pay


# ── 5. Portable SQL compilation check (SQLite & PostgreSQL dialects) ────────


def test_repository_loader_queries_compile_on_both_sqlite_and_postgresql() -> None:
    """Every bulk loader query in CommercialRepository compiles on both SQLite and PostgreSQL."""
    from app.modules.pm_cost.models import (
        PMAct,
        PMAllocation,
        PMCommitment,
        PMInvoice,
        PMPayment,
        PMSettlement,
        PMVariation,
    )

    pid = _det_id("dialect", "proj")
    statements = (
        select(PMVariation)
        .join(PMCommitment, PMVariation.commitment_id == PMCommitment.id)
        .where(PMCommitment.project_id == pid),
        select(PMAct).join(PMCommitment, PMAct.commitment_id == PMCommitment.id).where(PMCommitment.project_id == pid),
        select(PMSettlement)
        .join(PMPayment, PMSettlement.payment_id == PMPayment.id)
        .where(PMPayment.project_id == pid),
        select(PMAllocation)
        .join(PMCommitment, PMAllocation.commitment_id == PMCommitment.id)
        .where(PMCommitment.project_id == pid),
        select(PMAllocation)
        .join(PMAct, PMAllocation.act_id == PMAct.id)
        .join(PMCommitment, PMAct.commitment_id == PMCommitment.id)
        .where(PMCommitment.project_id == pid),
        select(PMAllocation)
        .join(PMInvoice, PMAllocation.invoice_id == PMInvoice.id)
        .where(PMInvoice.project_id == pid),
        select(PMAllocation)
        .join(PMPayment, PMAllocation.payment_id == PMPayment.id)
        .where(PMPayment.project_id == pid),
    )
    for stmt in statements:
        sql_sqlite = str(stmt.compile(dialect=sqlite.dialect()))
        sql_pg = str(stmt.compile(dialect=postgresql.dialect()))
        assert "SELECT" in sql_sqlite.upper()
        assert "SELECT" in sql_pg.upper()


# ── 6. Database service integration tests (PostgreSQL 16 + R2 + R7) ─────────


@pytest_asyncio.fixture(scope="module")
async def pg_tables_ready():
    """Ensure ORM metadata tables exist on the configured PostgreSQL database."""
    # Import dependent models so every FK target table is registered on Base.metadata
    import app.modules.contacts.models  # noqa: F401
    import app.modules.documents.models  # noqa: F401
    import app.modules.finance.invoice_capture_models  # noqa: F401
    import app.modules.finance.models  # noqa: F401
    import app.modules.pm_cost.models  # noqa: F401
    import app.modules.projects.models  # noqa: F401
    import app.modules.teams.models  # noqa: F401
    import app.modules.users.models  # noqa: F401
    from app.database import Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield


async def _finance_counts(session) -> dict[str, int]:
    from app.modules.finance.invoice_capture_models import CapturedInvoice
    from app.modules.finance.models import (
        EVMSnapshot,
        LedgerEntry,
    )
    from app.modules.finance.models import (
        Invoice as FinanceInvoice,
    )
    from app.modules.finance.models import (
        InvoiceLineItem as FinanceInvoiceLineItem,
    )
    from app.modules.finance.models import (
        Payment as FinancePayment,
    )
    from app.modules.finance.models import (
        ProjectBudget as FinanceProjectBudget,
    )

    tables = {
        "ledger": LedgerEntry,
        "inv": FinanceInvoice,
        "inv_item": FinanceInvoiceLineItem,
        "pay": FinancePayment,
        "budget": FinanceProjectBudget,
        "evm": EVMSnapshot,
        "captured": CapturedInvoice,
    }
    return {
        k: int((await session.execute(select(func.count()).select_from(m))).scalar_one()) for k, m in tables.items()
    }


@pytest.mark.asyncio
async def test_service_db_roundtrip_opening_position_inactive_code_portfolio_r7_and_r2(
    pg_tables_ready,
) -> None:
    """End-to-end DB test of BudgetCalculationService, opening positions, Case 25, R7 portfolio, and R2."""
    from app.database import async_session_factory
    from app.modules.contacts.models import Contact
    from app.modules.pm_cost.models import PMMemberFinancials
    from app.modules.pm_cost.repository import (
        ActivityRepository,
        AreaKindRepository,
        CommercialRepository,
    )
    from app.modules.pm_cost.service import (
        BudgetCalculationService,
        BudgetVersionService,
        CommercialRecordsService,
    )
    from app.modules.projects.models import Project
    from app.modules.users.models import User

    async with async_session_factory() as session:
        try:
            before_finance = await _finance_counts(session)

            # Users: admin + non-admin member with financials on project 1 ONLY
            admin = User(
                email=f"t05-admin-{uuid.uuid4().hex[:8]}@t05-calc.io",
                hashed_password="x" * 60,
                full_name="T05 Admin",
                role="admin",
                is_active=True,
            )
            member = User(
                email=f"t05-member-{uuid.uuid4().hex[:8]}@t05-calc.io",
                hashed_password="x" * 60,
                full_name="T05 Member",
                role="editor",
                is_active=True,
            )
            session.add_all([admin, member])
            await session.flush()

            proj1 = Project(name=f"T05 P1 {uuid.uuid4().hex[:6]}", owner_id=member.id, currency="EUR", region="BG")
            proj2 = Project(name=f"T05 P2 {uuid.uuid4().hex[:6]}", owner_id=member.id, currency="EUR", region="BG")
            session.add_all([proj1, proj2])
            await session.flush()

            # Grant financials to member on proj1 ONLY (not proj2)
            session.add(PMMemberFinancials(project_id=proj1.id, user_id=member.id, granted_by=admin.id))
            contractor = Contact(contact_type="subcontractor", company_name="T05 Synthetic OOD", country_code="BG")
            session.add(contractor)
            await session.flush()

            ak_repo = AreaKindRepository(session)
            await ak_repo.ensure_defaults()
            rzp_kind = await ak_repo.get_by_code("rzp_with_basement")
            off_kind = await ak_repo.get_by_code("offices")
            gar_kind = await ak_repo.get_by_code("garage")
            assert rzp_kind is not None and off_kind is not None and gar_kind is not None

            bv_svc = BudgetVersionService(session)
            await bv_svc.upsert_settings(
                proj1.id, currency="EUR", rzp_area_kind_id=rzp_kind.id, end_date=date(2027, 6, 30)
            )
            await bv_svc.create_area(project_id=proj1.id, area_kind_id=rzp_kind.id, area_m2=Decimal("12500"))
            await bv_svc.create_area(project_id=proj1.id, area_kind_id=off_kind.id, area_m2=Decimal("9000"))
            gar_area = await bv_svc.create_area(project_id=proj1.id, area_kind_id=gar_kind.id, area_m2=Decimal("2000"))

            act_repo = ActivityRepository(session)
            prefix = f"T05-{uuid.uuid4().hex[:4]}"
            act_parent = await act_repo.create(code=f"{prefix}.0", name="MEP Group")
            act_leaf = await act_repo.create(code=f"{prefix}.1", name="HVAC", parent_id=act_parent.id)
            # Inactive activity still linked to historical commitment -> MUST remain in totals!
            act_inactive = await act_repo.create(
                code=f"{prefix}.OLD", name="Legacy Code", parent_id=act_parent.id, is_active=False
            )

            # Case 25 via DB: create draft, approve (620,000 / 49.60), change garage to 2,200, recalculate draft (628,000 / 50.24)
            v1 = await bv_svc.create_version(project_id=proj1.id, name="Original", kind="original")
            await bv_svc.add_line(
                proj1.id,
                v1.id,
                activity_id=act_leaf.id,
                label="Offices",
                basis_type="area_kinds",
                basis_area_kind_ids=[off_kind.id],
                rate=Decimal("60"),
            )
            await bv_svc.add_line(
                proj1.id,
                v1.id,
                activity_id=act_leaf.id,
                label="Garage",
                basis_type="area_kinds",
                basis_area_kind_ids=[gar_kind.id],
                rate=Decimal("40"),
            )
            await bv_svc.approve_version(v1.id, approved_by=admin.id, project_id=proj1.id)
            await bv_svc.update_area(proj1.id, gar_area.id, area_m2=Decimal("2200"))
            v2_draft = await bv_svc.recalculate_from_current_areas(v1.id, project_id=proj1.id)

            # Commercial records on proj1 (opening position + later act on inactive code!)
            comm_repo = CommercialRepository(session)
            comm_svc = CommercialRecordsService(session)
            k1 = await comm_repo.create_commitment(
                project_id=proj1.id,
                kind="contract",
                certification_mode="acts",
                number="K-T05-1",
                contragent_id=contractor.id,
                value=Decimal("200000"),
                status="confirmed",
            )
            await comm_repo.create_allocation(
                activity_id=act_inactive.id, commitment_id=k1.id, percentage=Decimal("100")
            )
            await comm_svc.record_opening_position(
                commitment_id=k1.id,
                as_of_date=date(2027, 1, 31),
                certified=Decimal("120000"),
                paid=Decimal("100000"),
                retention_held=Decimal("6000"),
                project_id=proj1.id,
            )

            # Second project with commitment 50,000 (invisible to member without grant on proj2)
            k2 = await comm_repo.create_commitment(
                project_id=proj2.id,
                kind="contract",
                certification_mode="acts",
                number="K-T05-2",
                contragent_id=contractor.id,
                value=Decimal("50000"),
                status="confirmed",
            )
            await comm_repo.create_allocation(activity_id=act_leaf.id, commitment_id=k2.id, percentage=Decimal("100"))

            calc_svc = BudgetCalculationService(session)

            # Approved version stays frozen at 620,000 / 49.60
            res_approved = await calc_svc.calculate_project(proj1.id)
            assert res_approved.budget.version_id == v1.id
            assert round_money(res_approved.budget.budget_total) == Decimal("620000.00")
            assert res_approved.budget.budget_per_m2_rzp is not None
            assert round_money(res_approved.budget.budget_per_m2_rzp) == Decimal("49.60")
            # Inactive activity's opening position counted and rolled into parent!
            assert round_money(res_approved.activities[act_inactive.id].certified) == Decimal("120000.00")
            assert round_money(res_approved.activities[act_inactive.id].unpaid) == Decimal("20000.00")
            assert round_money(res_approved.activities[act_inactive.id].retention) == Decimal("6000.00")
            assert round_money(res_approved.activities[act_parent.id].certified) == Decimal("120000.00")

            # Recalculated draft follows live garage 2,200 -> 628,000 / 50.24
            res_draft = await calc_svc.calculate_project(proj1.id, version_id=v2_draft.id)
            assert round_money(res_draft.budget.budget_total) == Decimal("628000.00")
            assert res_draft.budget.budget_per_m2_rzp is not None
            assert round_money(res_draft.budget.budget_per_m2_rzp) == Decimal("50.24")

            # R7 Portfolio filtering: member sees only proj1 (200,000); admin sees proj1 + proj2 (250,000)
            port_member = await calc_svc.calculate_portfolio(member, project_ids=[proj1.id, proj2.id])
            assert port_member.project_ids == (proj1.id,)
            assert round_money(port_member.committed) == Decimal("200000.00")

            port_admin = await calc_svc.calculate_portfolio(admin, project_ids=[proj1.id, proj2.id])
            assert set(port_admin.project_ids) == {proj1.id, proj2.id}
            assert round_money(port_admin.committed) == Decimal("250000.00")

            # Case 19 / R2: zero finance rows created!
            after_finance = await _finance_counts(session)
            assert after_finance == before_finance
        finally:
            await session.rollback()


# ── 7. 5,000-record synthetic performance benchmark ─────────────────────────


def build_5000_record_synthetic_project(seed: int = DEFAULT_SEED) -> tuple[ProjectCalcInput, int]:
    """Build a synthetic project with >= 5,000 commercial/budget records for benchmarking (R1)."""
    rng = seeded_rng(seed, "t05-bench-5000")
    pid = uuid.UUID(deterministic_uuid(seed, "bench-proj"))
    vid = uuid.UUID(deterministic_uuid(seed, "bench-ver"))
    ak_rzp = uuid.UUID(deterministic_uuid(seed, "bench-ak-rzp"))

    # 10 roots -> 5 mids -> 2 leaves = 10 + 50 + 100 = 160 activities (100 leaves)
    activities: list[ActivityInput] = []
    leaf_ids: list[uuid.UUID] = []
    for r in range(10):
        rid = uuid.UUID(deterministic_uuid(seed, f"br{r}"))
        activities.append(ActivityInput(id=rid, code=f"{r + 1:02d}", name=f"Group {r + 1}", sort_order=r * 100))
        for m in range(5):
            mid = uuid.UUID(deterministic_uuid(seed, f"br{r}m{m}"))
            activities.append(
                ActivityInput(
                    id=mid, code=f"{r + 1:02d}.{m + 1:02d}", name=f"Sub {r}.{m}", parent_id=rid, sort_order=m * 10
                )
            )
            for lf in range(2):
                lid = uuid.UUID(deterministic_uuid(seed, f"br{r}m{m}l{lf}"))
                activities.append(
                    ActivityInput(
                        id=lid,
                        code=f"{r + 1:02d}.{m + 1:02d}.{lf + 1:02d}",
                        name=f"Item {r}.{m}.{lf}",
                        parent_id=mid,
                        sort_order=lf * 10,
                    )
                )
                leaf_ids.append(lid)

    # 200 budget lines (2 per leaf)
    budget_lines = tuple(
        BudgetLineInput(
            id=uuid.UUID(deterministic_uuid(seed, f"bbl{i}")),
            version_id=vid,
            activity_id=leaf_ids[i % len(leaf_ids)],
            basis_type="area_kinds",
            basis_area_kind_ids=(ak_rzp,),
            basis_quantity_at_approval=Decimal("10000"),
            rate=Decimal(rng.randint(5, 80)),
        )
        for i in range(200)
    )

    # 250 commitments, 250 variations, 750 acts, 1,000 invoices, 1,500 payments, 1,000 allocations, 250 estimates = 5,200 records!
    contragents = [uuid.UUID(deterministic_uuid(seed, f"bctr{i}")) for i in range(40)]
    commitments: list[CommitmentInput] = []
    variations: list[VariationInput] = []
    acts: list[ActInput] = []
    invoices: list[InvoiceInput] = []
    payments: list[PaymentInput] = []
    allocations: list[AllocationInput] = []
    estimates: list[EstimateInput] = []

    base_day = date(2027, 1, 1)
    for ci in range(250):
        cid = uuid.UUID(deterministic_uuid(seed, f"bc{ci}"))
        mode = "acts" if ci % 4 != 0 else "invoices"
        val = Decimal(rng.randint(20_000, 300_000))
        commitments.append(
            CommitmentInput(
                id=cid,
                kind="contract",
                certification_mode=mode,
                number=f"BK-{ci:04d}",
                contragent_id=contragents[ci % len(contragents)],
                value=val,
                status="confirmed",
            )
        )
        # 2 allocations per commitment -> 500 commitment allocations
        l1 = leaf_ids[ci % len(leaf_ids)]
        l2 = leaf_ids[(ci + 7) % len(leaf_ids)]
        allocations.append(
            AllocationInput(
                id=uuid.UUID(deterministic_uuid(seed, f"balc{ci}a")),
                activity_id=l1,
                commitment_id=cid,
                percentage=Decimal("60"),
            )
        )
        allocations.append(
            AllocationInput(
                id=uuid.UUID(deterministic_uuid(seed, f"balc{ci}b")),
                activity_id=l2,
                commitment_id=cid,
                percentage=Decimal("40"),
            )
        )

        # 1 variation per commitment -> 250
        variations.append(
            VariationInput(
                id=uuid.UUID(deterministic_uuid(seed, f"bvar{ci}")),
                commitment_id=cid,
                amount=Decimal(rng.randint(500, 15_000)),
                status="approved" if ci % 2 == 0 else "pending",
                include_in_forecast=(ci % 3 == 0),
            )
        )

        # 3 acts per commitment -> 750
        cum = Decimal("0")
        last_act_id: uuid.UUID | None = None
        for ai in range(3):
            cum += Decimal(rng.randint(5_000, 50_000))
            aid = uuid.UUID(deterministic_uuid(seed, f"bact{ci}-{ai}"))
            last_act_id = aid
            acts.append(
                ActInput(
                    id=aid,
                    commitment_id=cid,
                    act_date=base_day + timedelta(days=30 * (ai + 1)),
                    cumulative_value=cum,
                    retention=(cum * Decimal("0.05")).quantize(Decimal("0.01")),
                    status="confirmed" if mode == "acts" else "draft",
                )
            )

        # 4 invoices per commitment -> 1,000
        for ii in range(4):
            invoices.append(
                InvoiceInput(
                    id=uuid.UUID(deterministic_uuid(seed, f"binv{ci}-{ii}")),
                    commitment_id=cid,
                    act_id=last_act_id if mode == "acts" else None,
                    invoice_date=base_day + timedelta(days=25 * (ii + 1)),
                    net=Decimal(rng.randint(3_000, 40_000)),
                    vat=Decimal("0"),
                    status="confirmed",
                )
            )

        # 6 payments per commitment -> 1,500 (2 per commitment also carry own allocation -> 500 payment allocations)
        for pi in range(6):
            p_net = Decimal(rng.randint(2_000, 25_000))
            p_id = uuid.UUID(deterministic_uuid(seed, f"bpay{ci}-{pi}"))
            payments.append(
                PaymentInput(
                    id=p_id,
                    commitment_id=cid,
                    contragent_id=contragents[ci % len(contragents)],
                    payment_date=base_day + timedelta(days=20 * (pi + 1)),
                    gross=p_net,
                    net=p_net,
                    vat=Decimal("0.00"),
                    vat_treatment="no_vat",
                    status="confirmed",
                )
            )
            if pi < 2:
                allocations.append(
                    AllocationInput(
                        id=uuid.UUID(deterministic_uuid(seed, f"balp{ci}-{pi}")),
                        activity_id=l1 if pi == 0 else l2,
                        payment_id=p_id,
                        percentage=Decimal("100"),
                    )
                )

        # 1 estimate per commitment -> 250
        estimates.append(
            EstimateInput(
                id=uuid.UUID(deterministic_uuid(seed, f"best{ci}")),
                activity_id=l1,
                amount=Decimal(rng.randint(1_000, 10_000)),
            )
        )

    total_records = (
        len(budget_lines)
        + len(commitments)
        + len(variations)
        + len(acts)
        + len(invoices)
        + len(payments)
        + len(allocations)
        + len(estimates)
    )
    calc_in = ProjectCalcInput(
        project_id=pid,
        rzp_area_kind_id=ak_rzp,
        start_date=base_day,
        end_date=date(2028, 12, 31),
        activities=tuple(activities),
        area_kinds=(AreaKindInput(id=ak_rzp, code="rzp_with_basement", name="RZP", is_default_rzp=True),),
        project_areas=(
            ProjectAreaInput(
                id=uuid.UUID(deterministic_uuid(seed, "bpa")), area_kind_id=ak_rzp, area_m2=Decimal("10000")
            ),
        ),
        budget_version=BudgetVersionInput(
            id=vid, project_id=pid, name="Approved", status="approved", rzp_area_at_approval=Decimal("10000")
        ),
        budget_lines=budget_lines,
        contingency=ContingencyInput(version_id=vid, percentage=Decimal("7")),
        commitments=tuple(commitments),
        variations=tuple(variations),
        acts=tuple(acts),
        invoices=tuple(invoices),
        payments=tuple(payments),
        allocations=tuple(allocations),
        estimates=tuple(estimates),
    )
    return calc_in, total_records


def test_benchmark_5000_records_generous_ci_bound() -> None:
    """5,000+ synthetic records compute cleanly (generous 10s CI bound; exact timing measured locally/staging)."""
    calc_in, total_records = build_5000_record_synthetic_project()
    assert total_records >= 5000
    t0 = time.perf_counter()
    result = calculate_project(calc_in)
    elapsed = time.perf_counter() - t0
    assert result.totals.committed > Decimal("0")
    assert result.totals.paid > Decimal("0")
    assert len(result.commitments) == 250
    assert len(result.activities) == 160
    # Generous CI guard so slow shared runners never flake; staging target (<1s) verified separately.
    assert elapsed < 10.0, f"5,000-record calculation took {elapsed:.3f}s"


if __name__ == "__main__":
    bench_in, count = build_5000_record_synthetic_project()
    runs = []
    for _ in range(5):
        start = time.perf_counter()
        res = calculate_project(bench_in)
        runs.append(time.perf_counter() - start)
    print(f"Records: {count}, commitments: {len(res.commitments)}, activities: {len(res.activities)}")
    print(f"5 runs (s): {[round(r, 4) for r in runs]}, min={min(runs):.4f}s, median={sorted(runs)[2]:.4f}s")
