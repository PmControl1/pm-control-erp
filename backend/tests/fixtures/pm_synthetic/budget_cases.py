"""All 25 normative budget calculation acceptance cases (budget-rules.md section 6.4).

Every case provides structured synthetic inputs (activities, areas, budget versions,
commitments in both ``acts`` and ``invoices`` certification modes, variations,
opening positions, cumulative acts with retention/advance recovery, invoices and
credit notes, gross payments with settlements or explicit VAT treatments, BGN
conversions via ``app.core.euro_conversion.to_euro``) paired with exact ``Decimal``
expected outputs.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from app.core.euro_conversion import IRREVOCABLE_EURO_RATES, to_euro
from tests.fixtures.pm_synthetic.rng import anchor_date_for_seed, deterministic_uuid, money_str


def _payment_gross_from_net(
    *,
    payment_id: str,
    commitment_id: str | None,
    contragent_id: str | None,
    activity_code: str | None,
    net_amount: Decimal,
    vat_rate_pct: Decimal,
    payment_date: str,
    status: str = "confirmed",
    settlements: list[dict[str, Any]] | None = None,
    allocations: list[dict[str, Any]] | None = None,
    currency: str = "EUR",
) -> dict[str, Any]:
    """Build a gross-recorded payment record with explicit VAT treatment or settlements."""
    vat_amount = (net_amount * vat_rate_pct / Decimal("100")).quantize(Decimal("0.01"))
    gross_amount = net_amount + vat_amount
    vat_treatment: dict[str, Any] | None = None
    if settlements is None:
        if vat_rate_pct == Decimal("0"):
            vat_treatment = {"kind": "no_vat", "rate_pct": "0.00"}
        else:
            vat_treatment = {"kind": "explicit_rate", "rate_pct": money_str(vat_rate_pct)}
    return {
        "id": payment_id,
        "commitment_id": commitment_id,
        "contragent_id": contragent_id,
        "activity_code": activity_code,
        "payment_date": payment_date,
        "currency": currency,
        "gross_amount": money_str(gross_amount),
        "expected_net_amount": money_str(net_amount),
        "expected_vat_amount": money_str(vat_amount),
        "vat_treatment": vat_treatment,
        "settlements": settlements or [],
        "allocations": allocations,
        "status": status,
    }


def build_budget_rule_cases(
    seed: int,
    contragents: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build all 25 normative budget calculation cases (budget-rules.md 6.4)."""
    anchor = anchor_date_for_seed(seed)
    d1 = date(anchor.year, 2, 10).isoformat()
    d2 = date(anchor.year, 3, 10).isoformat()
    d3 = date(anchor.year, 4, 10).isoformat()

    c_beta = next(c for c in contragents if c["key"] == "contractor_beta")
    c_gamma = next(c for c in contragents if c["key"] == "contractor_gamma")
    c_delta = next(c for c in contragents if c["key"] == "contractor_delta")
    c_kappa = next(c for c in contragents if c["key"] == "supplier_kappa")
    c_zeta = next(c for c in contragents if c["key"] == "designer_zeta")

    def uid(*parts: str) -> str:
        return deterministic_uuid(seed, "budget_case", *parts)

    bgn_amount = Decimal("19558.30")
    bgn_eur_expected = to_euro(bgn_amount, "BGN")
    bgn_fixed_rate = IRREVOCABLE_EURO_RATES["BGN"].per_euro

    cases: list[dict[str, Any]] = [
        # ── Case 1 ───────────────────────────────────────────────────────
        {
            "case_number": 1,
            "slug": "cumulative_acts_invoices_payment_and_estimate",
            "title_en": "Cumulative acts, linked invoices, partial payment and uncontracted estimate",
            "title_bg": "Кумулативни актове, свързани фактури, частично плащане и оценка за недоговорени работи",
            "rule_refs": ["6.1", "6.2", "6.3", "6.4#1"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A1", "budget": "100000.00"}],
                "commitments": [
                    {
                        "id": uid("1", "K1"),
                        "code": "K1",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "value": "80000.00",
                        "allocations": [{"activity_code": "A1", "share_pct": "100.00", "amount": "80000.00"}],
                        "status": "confirmed",
                    }
                ],
                "acts": [
                    {
                        "id": uid("1", "ACT1"),
                        "commitment_id": uid("1", "K1"),
                        "act_number": "ACT-01",
                        "act_date": d1,
                        "cumulative_value": "30000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    },
                    {
                        "id": uid("1", "ACT2"),
                        "commitment_id": uid("1", "K1"),
                        "act_number": "ACT-02",
                        "act_date": d2,
                        "cumulative_value": "50000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    },
                ],
                "invoices": [
                    {
                        "id": uid("1", "INV1"),
                        "commitment_id": uid("1", "K1"),
                        "act_id": uid("1", "ACT1"),
                        "invoice_number": "INV-C01-01",
                        "issue_date": d1,
                        "net_amount": "30000.00",
                        "vat_amount": "6000.00",
                        "gross_amount": "36000.00",
                        "status": "confirmed",
                    },
                    {
                        "id": uid("1", "INV2"),
                        "commitment_id": uid("1", "K1"),
                        "act_id": uid("1", "ACT2"),
                        "invoice_number": "INV-C01-02",
                        "issue_date": d2,
                        "net_amount": "20000.00",
                        "vat_amount": "4000.00",
                        "gross_amount": "24000.00",
                        "status": "confirmed",
                    },
                ],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("1", "PAY1"),
                        commitment_id=uid("1", "K1"),
                        contragent_id=c_beta["id"],
                        activity_code="A1",
                        net_amount=Decimal("40000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d2,
                        settlements=[
                            {"invoice_id": uid("1", "INV1"), "settled_gross": "36000.00"},
                            {"invoice_id": uid("1", "INV2"), "settled_gross": "12000.00"},
                        ],
                    )
                ],
                "estimates": [
                    {
                        "id": uid("1", "EST1"),
                        "activity_code": "A1",
                        "description_bg": "Недоговорени допълнителни работи по A1",
                        "amount": "5000.00",
                        "status": "confirmed",
                    }
                ],
            },
            "expected": {
                "activity": {
                    "code": "A1",
                    "budget": "100000.00",
                    "committed": "80000.00",
                    "certified": "50000.00",
                    "invoiced": "50000.00",
                    "paid": "40000.00",
                    "unpaid": "10000.00",
                    "advance_outstanding": "0.00",
                    "estimate": "5000.00",
                    "forecast": "85000.00",
                    "remaining_work": "35000.00",
                    "variance": "15000.00",
                    "saving": "15000.00",
                    "overrun": "0.00",
                    "cash_still_to_pay": "45000.00",
                    "procurement_saving": "20000.00",
                },
                "anti_regression": {"certified_must_not_be": "100000.00"},
            },
        },
        # ── Case 2 ───────────────────────────────────────────────────────
        {
            "case_number": 2,
            "slug": "advance_paid_with_no_acts",
            "title_en": "Advance payment on contract with no acts yet",
            "title_bg": "Платен аванс по договор без издадени актове",
            "rule_refs": ["6.2", "6.3", "6.4#2"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A2", "budget": "120000.00"}],
                "commitments": [
                    {
                        "id": uid("2", "K2"),
                        "code": "K2",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_gamma["id"],
                        "value": "100000.00",
                        "allocations": [{"activity_code": "A2", "share_pct": "100.00", "amount": "100000.00"}],
                        "status": "confirmed",
                    }
                ],
                "acts": [],
                "invoices": [],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("2", "PAY_ADV"),
                        commitment_id=uid("2", "K2"),
                        contragent_id=c_gamma["id"],
                        activity_code="A2",
                        net_amount=Decimal("20000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d1,
                    )
                ],
            },
            "expected": {
                "activity": {
                    "code": "A2",
                    "budget": "120000.00",
                    "committed": "100000.00",
                    "certified": "0.00",
                    "paid": "20000.00",
                    "advance_outstanding": "20000.00",
                    "unpaid": "0.00",
                    "forecast": "100000.00",
                    "remaining_work": "100000.00",
                    "variance": "20000.00",
                    "saving": "20000.00",
                    "cash_still_to_pay": "80000.00",
                },
                "anti_regression": {"forecast_must_not_be": "120000.00"},
            },
        },
        # ── Case 3 ───────────────────────────────────────────────────────
        {
            "case_number": 3,
            "slug": "advance_recovery_on_first_act",
            "title_en": "Case 2 followed by cumulative act 30,000 with 6,000 advance recovery and 24,000 paid",
            "title_bg": "Случай 2, последван от кумулативен акт 30 000 с удръжка на аванс 6 000 и плащане 24 000",
            "rule_refs": ["6.2", "6.3", "6.4#3"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A2", "budget": "120000.00"}],
                "commitments": [
                    {
                        "id": uid("3", "K2"),
                        "code": "K2",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_gamma["id"],
                        "value": "100000.00",
                        "allocations": [{"activity_code": "A2", "share_pct": "100.00", "amount": "100000.00"}],
                        "status": "confirmed",
                    }
                ],
                "acts": [
                    {
                        "id": uid("3", "ACT1"),
                        "commitment_id": uid("3", "K2"),
                        "act_number": "ACT-01",
                        "act_date": d2,
                        "cumulative_value": "30000.00",
                        "advance_recovery": "6000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    }
                ],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("3", "PAY_ADV"),
                        commitment_id=uid("3", "K2"),
                        contragent_id=c_gamma["id"],
                        activity_code="A2",
                        net_amount=Decimal("20000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d1,
                    ),
                    _payment_gross_from_net(
                        payment_id=uid("3", "PAY_ACT1"),
                        commitment_id=uid("3", "K2"),
                        contragent_id=c_gamma["id"],
                        activity_code="A2",
                        net_amount=Decimal("24000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d2,
                    ),
                ],
            },
            "expected": {
                "activity": {
                    "code": "A2",
                    "certified": "30000.00",
                    "paid": "44000.00",
                    "advance_outstanding": "14000.00",
                    "unpaid": "0.00",
                    "forecast": "100000.00",
                    "remaining_work": "70000.00",
                    "cash_still_to_pay": "56000.00",
                    "saving": "20000.00",
                }
            },
        },
        # ── Case 4 ───────────────────────────────────────────────────────
        {
            "case_number": 4,
            "slug": "no_netting_across_contractors_r14",
            "title_en": "Two contractors on same activity: balances never net across commitments (R14)",
            "title_bg": "Двама изпълнители по една дейност: салдата не се нетират помежду си (R14)",
            "rule_refs": ["R14", "6.2", "6.3", "6.4#4"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A3", "budget": "120000.00"}],
                "commitments": [
                    {
                        "id": uid("4", "KX"),
                        "code": "KX",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "value": "60000.00",
                        "allocations": [{"activity_code": "A3", "share_pct": "100.00", "amount": "60000.00"}],
                        "status": "confirmed",
                    },
                    {
                        "id": uid("4", "KY"),
                        "code": "KY",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_delta["id"],
                        "value": "60000.00",
                        "allocations": [{"activity_code": "A3", "share_pct": "100.00", "amount": "60000.00"}],
                        "status": "confirmed",
                    },
                ],
                "acts": [
                    {
                        "id": uid("4", "ACT_X"),
                        "commitment_id": uid("4", "KX"),
                        "act_number": "ACT-X1",
                        "act_date": d1,
                        "cumulative_value": "50000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    },
                    {
                        "id": uid("4", "ACT_Y"),
                        "commitment_id": uid("4", "KY"),
                        "act_number": "ACT-Y1",
                        "act_date": d1,
                        "cumulative_value": "40000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    },
                ],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("4", "PAY_X"),
                        commitment_id=uid("4", "KX"),
                        contragent_id=c_beta["id"],
                        activity_code="A3",
                        net_amount=Decimal("40000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d2,
                    ),
                    _payment_gross_from_net(
                        payment_id=uid("4", "PAY_Y"),
                        commitment_id=uid("4", "KY"),
                        contragent_id=c_delta["id"],
                        activity_code="A3",
                        net_amount=Decimal("50000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d2,
                    ),
                ],
            },
            "expected": {
                "commitments": {
                    "KX": {
                        "certified": "50000.00",
                        "paid": "40000.00",
                        "unpaid": "10000.00",
                        "advance_outstanding": "0.00",
                    },
                    "KY": {
                        "certified": "40000.00",
                        "paid": "50000.00",
                        "unpaid": "0.00",
                        "advance_outstanding": "10000.00",
                    },
                },
                "activity": {
                    "code": "A3",
                    "certified": "90000.00",
                    "paid": "90000.00",
                    "unpaid": "10000.00",
                    "advance_outstanding": "10000.00",
                },
                "anti_regression": {"unpaid_must_not_be": "0.00", "advance_outstanding_must_not_be": "0.00"},
            },
        },
        # ── Case 5 ───────────────────────────────────────────────────────
        {
            "case_number": 5,
            "slug": "contract_supersedes_award",
            "title_en": "Contract supersedes prior award so award is ignored in committed total",
            "title_bg": "Договор заменя възлагане и възлагането не се сумира в договореното",
            "rule_refs": ["6.2", "6.3", "6.4#5"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A4", "budget": "95000.00"}],
                "commitments": [
                    {
                        "id": uid("5", "AWD1"),
                        "code": "AWD-01",
                        "kind": "award",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "value": "90000.00",
                        "allocations": [{"activity_code": "A4", "share_pct": "100.00", "amount": "90000.00"}],
                        "status": "confirmed",
                    },
                    {
                        "id": uid("5", "K4"),
                        "code": "K4",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "supersedes_commitment_id": uid("5", "AWD1"),
                        "value": "85000.00",
                        "allocations": [{"activity_code": "A4", "share_pct": "100.00", "amount": "85000.00"}],
                        "status": "confirmed",
                    },
                ],
            },
            "expected": {
                "activity": {
                    "code": "A4",
                    "committed": "85000.00",
                    "forecast": "85000.00",
                    "procurement_saving": "10000.00",
                },
                "anti_regression": {"committed_must_not_be": "175000.00"},
            },
        },
        # ── Case 6 ───────────────────────────────────────────────────────
        {
            "case_number": 6,
            "slug": "invoices_mode_with_credit_note",
            "title_en": "Contract in mode invoices with invoice and negative credit note",
            "title_bg": "Договор в режим фактури с фактура и кредитно известие",
            "rule_refs": ["6.2", "6.4#6"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A5", "budget": "12000.00"}],
                "commitments": [
                    {
                        "id": uid("6", "K5"),
                        "code": "K5",
                        "kind": "contract",
                        "certification_mode": "invoices",
                        "contragent_id": c_zeta["id"],
                        "value": "10000.00",
                        "allocations": [{"activity_code": "A5", "share_pct": "100.00", "amount": "10000.00"}],
                        "status": "confirmed",
                    }
                ],
                "invoices": [
                    {
                        "id": uid("6", "INV1"),
                        "commitment_id": uid("6", "K5"),
                        "kind": "invoice",
                        "invoice_number": "INV-C06-01",
                        "issue_date": d1,
                        "net_amount": "10000.00",
                        "vat_amount": "2000.00",
                        "gross_amount": "12000.00",
                        "status": "confirmed",
                    },
                    {
                        "id": uid("6", "CN1"),
                        "commitment_id": uid("6", "K5"),
                        "kind": "credit_note",
                        "invoice_number": "CN-C06-01",
                        "issue_date": d2,
                        "net_amount": "-2000.00",
                        "vat_amount": "-400.00",
                        "gross_amount": "-2400.00",
                        "status": "confirmed",
                    },
                ],
                "payments": [],
            },
            "expected": {
                "activity": {
                    "code": "A5",
                    "committed": "10000.00",
                    "certified": "8000.00",
                    "invoiced": "8000.00",
                    "unpaid": "8000.00",
                    "forecast": "10000.00",
                    "remaining_work": "2000.00",
                }
            },
        },
        # ── Case 7 ───────────────────────────────────────────────────────
        {
            "case_number": 7,
            "slug": "approved_and_pending_variations",
            "title_en": "Contract with approved variation and pending variation toggled in forecast",
            "title_bg": "Договор с одобрен анекс и висящ анекс (със и без включване в прогнозата)",
            "rule_refs": ["6.2", "6.4#7"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A7", "budget": "65000.00"}],
                "commitments": [
                    {
                        "id": uid("7", "K7"),
                        "code": "K7",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "value": "50000.00",
                        "allocations": [{"activity_code": "A7", "share_pct": "100.00", "amount": "50000.00"}],
                        "status": "confirmed",
                    }
                ],
                "variations": [
                    {
                        "id": uid("7", "VAR_APP"),
                        "commitment_id": uid("7", "K7"),
                        "code": "VAR-01",
                        "amount": "6000.00",
                        "approval_status": "approved",
                        "include_in_forecast": True,
                    },
                    {
                        "id": uid("7", "VAR_PND"),
                        "commitment_id": uid("7", "K7"),
                        "code": "VAR-02",
                        "amount": "4000.00",
                        "approval_status": "pending",
                        "include_in_forecast_variants": [False, True],
                    },
                ],
            },
            "expected": {
                "when_pending_excluded": {
                    "value": "56000.00",
                    "pending_in_forecast": "0.00",
                    "forecast": "56000.00",
                },
                "when_pending_included": {
                    "value": "56000.00",
                    "pending_in_forecast": "4000.00",
                    "forecast": "60000.00",
                },
            },
        },
        # ── Case 8 ───────────────────────────────────────────────────────
        {
            "case_number": 8,
            "slug": "certified_exceeds_contract_value",
            "title_en": "Cumulative act exceeds contract value: forecast rises to certified, remaining is zero",
            "title_bg": "Кумулативен акт надвишава стойността на договора: прогнозата става актуваното, остатък 0",
            "rule_refs": ["6.2", "6.4#8"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A8", "budget": "25000.00"}],
                "commitments": [
                    {
                        "id": uid("8", "K8"),
                        "code": "K8",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "value": "20000.00",
                        "allocations": [{"activity_code": "A8", "share_pct": "100.00", "amount": "20000.00"}],
                        "status": "confirmed",
                    }
                ],
                "acts": [
                    {
                        "id": uid("8", "ACT1"),
                        "commitment_id": uid("8", "K8"),
                        "act_number": "ACT-08-01",
                        "act_date": d1,
                        "cumulative_value": "23000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    }
                ],
            },
            "expected": {
                "commitment": {
                    "value": "20000.00",
                    "certified": "23000.00",
                    "forecast": "23000.00",
                    "remaining_work": "0.00",
                }
            },
        },
        # ── Case 9 ───────────────────────────────────────────────────────
        {
            "case_number": 9,
            "slug": "direct_payment_on_activity_no_contract",
            "title_en": "Direct payment with no contract creates a direct commitment (C = P = F)",
            "title_bg": "Директно плащане към контрагент по дейност без договор",
            "rule_refs": ["6.2", "6.3", "6.4#9"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A6", "budget": "10000.00"}],
                "commitments": [],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("9", "PAY1"),
                        commitment_id=None,
                        contragent_id=c_kappa["id"],
                        activity_code="A6",
                        net_amount=Decimal("3000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d1,
                    )
                ],
            },
            "expected": {
                "activity": {
                    "code": "A6",
                    "committed": "0.00",
                    "certified": "3000.00",
                    "paid": "3000.00",
                    "forecast": "3000.00",
                    "unpaid": "0.00",
                    "remaining_work": "0.00",
                    "cash_still_to_pay": "0.00",
                }
            },
        },
        # ── Case 10 ──────────────────────────────────────────────────────
        {
            "case_number": 10,
            "slug": "unallocated_payment_row",
            "title_en": "Payment with neither commitment nor activity goes to unallocated row",
            "title_bg": "Плащане без договор и без дейност попада в ред „Неразпределени“",
            "rule_refs": ["6.3", "6.4#10"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A1", "budget": "50000.00"}],
                "commitments": [],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("10", "PAY_UNALLOC"),
                        commitment_id=None,
                        contragent_id=c_kappa["id"],
                        activity_code=None,
                        net_amount=Decimal("4000.00"),
                        vat_rate_pct=Decimal("0.00"),
                        payment_date=d1,
                    )
                ],
            },
            "expected": {
                "unallocated_row": {"label_bg": "Неразпределени", "paid": "4000.00"},
                "project_total_paid": "4000.00",
                "activity_paid_totals": {"A1": "0.00"},
            },
        },
        # ── Case 11 ──────────────────────────────────────────────────────
        {
            "case_number": 11,
            "slug": "parent_rollup_net_variance_and_overrun_drawer",
            "title_en": "Parent activity sums child variances (+15,000 and -5,000) and lists child overruns",
            "title_bg": "Родителската дейност сумира отклоненията (+15 000 и -5 000) и показва преразхода в детайлите",
            "rule_refs": ["6.3", "6.4#11"],
            "currency": "EUR",
            "inputs": {
                "activities": [
                    {"code": "P", "parent_code": None, "budget": None},
                    {"code": "P.1", "parent_code": "P", "budget": "100000.00"},
                    {"code": "P.2", "parent_code": "P", "budget": "50000.00"},
                ],
                "commitments": [
                    {
                        "id": uid("11", "K_P1"),
                        "code": "K-P1",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_beta["id"],
                        "value": "85000.00",
                        "allocations": [{"activity_code": "P.1", "share_pct": "100.00", "amount": "85000.00"}],
                        "status": "confirmed",
                    },
                    {
                        "id": uid("11", "K_P2"),
                        "code": "K-P2",
                        "kind": "contract",
                        "certification_mode": "acts",
                        "contragent_id": c_gamma["id"],
                        "value": "55000.00",
                        "allocations": [{"activity_code": "P.2", "share_pct": "100.00", "amount": "55000.00"}],
                        "status": "confirmed",
                    },
                ],
            },
            "expected": {
                "children": {
                    "P.1": {"budget": "100000.00", "forecast": "85000.00", "variance": "15000.00"},
                    "P.2": {"budget": "50000.00", "forecast": "55000.00", "variance": "-5000.00"},
                },
                "parent": {
                    "code": "P",
                    "budget": "150000.00",
                    "forecast": "140000.00",
                    "variance": "10000.00",
                    "drawer_overruns": [{"activity_code": "P.2", "overrun": "5000.00"}],
                },
            },
        },
        # ── Case 12 ──────────────────────────────────────────────────────
        {
            "case_number": 12,
            "slug": "multi_line_activity_distinct_area_bases",
            "title_en": "Activity with two lines on distinct area bases: total, per m2 RZP, no single unit rate",
            "title_bg": "Дейност с два реда на различни площни бази: сума, на м² РЗП, без обща единична цена",
            "rule_refs": ["6.3", "6.4#12"],
            "currency": "EUR",
            "inputs": {
                "areas_m2": {"offices": "9000.00", "garage": "2000.00", "rzp": "12500.00"},
                "rzp_denominator_key": "rzp",
                "budget_version": {
                    "status": "approved",
                    "lines": [
                        {"activity_code": "03.2", "basis_area_keys": ["offices"], "rate": "60.00"},
                        {"activity_code": "03.2", "basis_area_keys": ["garage"], "rate": "40.00"},
                    ],
                },
            },
            "expected": {
                "line_amounts": ["540000.00", "80000.00"],
                "activity_total": "620000.00",
                "per_m2_rzp": "49.60",
                "activity_single_unit_rate": None,
            },
        },
        # ── Case 13 ──────────────────────────────────────────────────────
        {
            "case_number": 13,
            "slug": "draft_budget_recalculates_on_area_change",
            "title_en": "Draft version recalculates when garage area increases from 2,000 to 2,200 m2",
            "title_bg": "Черновата преизчислява при промяна на площта на гаража от 2 000 на 2 200 м²",
            "rule_refs": ["6.3", "6.4#13"],
            "currency": "EUR",
            "inputs": {
                "initial_areas_m2": {"offices": "9000.00", "garage": "2000.00", "rzp": "12500.00"},
                "updated_areas_m2": {"offices": "9000.00", "garage": "2200.00", "rzp": "12500.00"},
                "rzp_denominator_key": "rzp",
                "budget_version": {
                    "status": "draft",
                    "lines": [
                        {"activity_code": "03.2", "basis_area_keys": ["offices"], "rate": "60.00"},
                        {"activity_code": "03.2", "basis_area_keys": ["garage"], "rate": "40.00"},
                    ],
                },
            },
            "expected": {
                "offices_line_amount": "540000.00",
                "garage_line_amount": "88000.00",
                "activity_total": "628000.00",
                "per_m2_rzp": "50.24",
            },
        },
        # ── Case 14 ──────────────────────────────────────────────────────
        {
            "case_number": 14,
            "slug": "new_project_budgeted_from_reference_rates_with_override",
            "title_en": "New project seeded from Case 12 rates with offices rate overridden to 65 and note preserved",
            "title_bg": "Нов обект по норми от случай 12 с корекция на цената за офиси на 65 и запазена бележка",
            "rule_refs": ["6.3", "6.4#14"],
            "currency": "EUR",
            "inputs": {
                "source_reference_case": 12,
                "source_rates": {"offices": "60.00", "garage": "40.00"},
                "target_areas_m2": {"offices": "6000.00", "garage": "1500.00", "rzp": "8000.00"},
                "rzp_denominator_key": "rzp",
                "overrides": [
                    {
                        "basis_key": "offices",
                        "new_rate": "65.00",
                        "note_bg": "По-висока спецификация за климатизация на офисите.",
                    }
                ],
            },
            "expected": {
                "lines": [
                    {
                        "basis_key": "offices",
                        "source_rate": "60.00",
                        "effective_rate": "65.00",
                        "amount": "390000.00",
                        "note_bg": "По-висока спецификация за климатизация на офисите.",
                    },
                    {
                        "basis_key": "garage",
                        "source_rate": "40.00",
                        "effective_rate": "40.00",
                        "amount": "60000.00",
                        "note_bg": None,
                    },
                ],
                "activity_total": "450000.00",
                "per_m2_rzp": "56.25",
            },
        },
        # ── Case 15 ──────────────────────────────────────────────────────
        {
            "case_number": 15,
            "slug": "contingency_percentage_line",
            "title_en": "Contingency line at 7% over base lines totalling 620,000",
            "title_bg": "Ред за непредвидени разходи 7% върху сума 620 000",
            "rule_refs": ["6.3", "6.4#15"],
            "currency": "EUR",
            "inputs": {
                "base_lines_total": "620000.00",
                "contingency_pct": "7.00",
            },
            "expected": {
                "contingency_amount": "43400.00",
                "budget_total": "663400.00",
            },
        },
        # ── Case 16 ──────────────────────────────────────────────────────
        {
            "case_number": 16,
            "slug": "bgn_to_eur_fixed_rate_conversion",
            "title_en": "BGN payment 19,558.30 converts to 10,000.00 EUR at fixed rate 1.95583",
            "title_bg": "Плащане 19 558,30 лв. се превалутира на 10 000,00 EUR по фиксиран курс 1,95583",
            "rule_refs": ["6.1", "6.4#16"],
            "currency": "EUR",
            "inputs": {
                "payment_id": uid("16", "PAY_BGN"),
                "source_amount": money_str(bgn_amount),
                "source_currency": "BGN",
                "target_currency": "EUR",
                "fixed_rate_bgn_per_eur": str(bgn_fixed_rate),
                "vat_treatment": {"kind": "no_vat", "rate_pct": "0.00"},
            },
            "expected": {
                "eur_amount": money_str(bgn_eur_expected),
                "currency": "EUR",
            },
        },
        # ── Case 17 ──────────────────────────────────────────────────────
        {
            "case_number": 17,
            "slug": "opening_position_acts_mode_and_later_cumulative_act",
            "title_en": "Contract 200,000 (mode acts) with opening position 120,000/100,000 and later cumulative act 150,000",
            "title_bg": "Договор 200 000 (актове) с начално салдо 120 000/100 000 и последващ кумулативен акт 150 000",
            "rule_refs": ["6.2", "6.4#17"],
            "currency": "EUR",
            "inputs": {
                "commitment": {
                    "id": uid("17", "K17"),
                    "code": "K17",
                    "kind": "contract",
                    "certification_mode": "acts",
                    "contragent_id": c_beta["id"],
                    "value": "200000.00",
                    "status": "confirmed",
                },
                "opening_position": {
                    "as_of_date": d1,
                    "certified": "120000.00",
                    "paid": "100000.00",
                    "retention_held": "0.00",
                },
                "later_acts": [
                    {
                        "id": uid("17", "ACT_LATER"),
                        "commitment_id": uid("17", "K17"),
                        "act_number": "ACT-17-02",
                        "act_date": d2,
                        "cumulative_value": "150000.00",
                        "retention_held": "0.00",
                        "status": "confirmed",
                    }
                ],
            },
            "expected": {
                "after_opening_position": {
                    "certified": "120000.00",
                    "paid": "100000.00",
                    "unpaid": "20000.00",
                    "forecast": "200000.00",
                    "remaining_work": "80000.00",
                },
                "after_later_act": {
                    "certified": "150000.00",
                    "paid": "100000.00",
                    "unpaid": "50000.00",
                    "forecast": "200000.00",
                    "remaining_work": "50000.00",
                },
                "anti_regression": {"certified_must_not_be": "270000.00"},
            },
        },
        # ── Case 18 ──────────────────────────────────────────────────────
        {
            "case_number": 18,
            "slug": "retention_held_shown_as_part_of_unpaid",
            "title_en": "Act 50,000 with retention 2,500 and payment 47,500 leaves unpaid 2,500 of which retention 2,500",
            "title_bg": "Акт 50 000 с гаранция 2 500 и плащане 47 500 оставя неплатено 2 500, от които гаранция 2 500",
            "rule_refs": ["6.2", "6.4#18"],
            "currency": "EUR",
            "inputs": {
                "commitment": {
                    "id": uid("18", "K18"),
                    "code": "K18",
                    "kind": "contract",
                    "certification_mode": "acts",
                    "contragent_id": c_beta["id"],
                    "value": "100000.00",
                    "status": "confirmed",
                },
                "acts": [
                    {
                        "id": uid("18", "ACT1"),
                        "commitment_id": uid("18", "K18"),
                        "act_number": "ACT-18-01",
                        "act_date": d1,
                        "cumulative_value": "50000.00",
                        "retention_held": "2500.00",
                        "status": "confirmed",
                    }
                ],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("18", "PAY1"),
                        commitment_id=uid("18", "K18"),
                        contragent_id=c_beta["id"],
                        activity_code="02.2",
                        net_amount=Decimal("47500.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d2,
                    )
                ],
            },
            "expected": {
                "certified": "50000.00",
                "paid": "47500.00",
                "unpaid": "2500.00",
                "retention_held": "2500.00",
                "display_note_en": "of which retention 2,500",
                "display_note_bg": "от които гаранционно задържане 2 500,00",
            },
        },
        # ── Case 19 ──────────────────────────────────────────────────────
        {
            "case_number": 19,
            "slug": "zero_finance_postings_r2",
            "title_en": "Supervision records create zero finance journal entries and zero payables (R2)",
            "title_bg": "Надзорните записи не създават счетоводни статии и задължения в модул Финанси (R2)",
            "rule_refs": ["R2", "6.4#19"],
            "currency": "EUR",
            "inputs": {
                "applies_to_cases": list(range(1, 26)),
                "forbidden_call_target": "invoice_capture_service.post",
            },
            "expected": {
                "finance_journal_entries_created": 0,
                "finance_payables_created": 0,
            },
        },
        # ── Case 20 ──────────────────────────────────────────────────────
        {
            "case_number": 20,
            "slug": "multi_activity_allocation_commitment_first_distribution",
            "title_en": "Multi-activity contract: unpaid/advance computed per commitment first, then distributed",
            "title_bg": "Договор по две дейности: неплатено и аванс се изчисляват на договор и после се разпределят",
            "rule_refs": ["R14", "6.2", "6.3", "6.4#20"],
            "currency": "EUR",
            "inputs": {
                "activities": [{"code": "A1"}, {"code": "A2"}],
                "commitment": {
                    "id": uid("20", "K20"),
                    "code": "K",
                    "kind": "contract",
                    "certification_mode": "acts",
                    "contragent_id": c_beta["id"],
                    "value": "100000.00",
                    "allocations": [
                        {"activity_code": "A1", "share_pct": "60.00", "amount": "60000.00"},
                        {"activity_code": "A2", "share_pct": "40.00", "amount": "40000.00"},
                    ],
                    "status": "confirmed",
                },
                "acts": [
                    {
                        "id": uid("20", "ACT1"),
                        "commitment_id": uid("20", "K20"),
                        "act_number": "ACT-20-01",
                        "act_date": d2,
                        "cumulative_value": "50000.00",
                        "retention_held": "0.00",
                        "allocations": [
                            {"activity_code": "A1", "share_pct": "100.00", "amount": "50000.00"},
                            {"activity_code": "A2", "share_pct": "0.00", "amount": "0.00"},
                        ],
                        "status": "confirmed",
                    }
                ],
                "payments": [
                    _payment_gross_from_net(
                        payment_id=uid("20", "PAY_ADV"),
                        commitment_id=uid("20", "K20"),
                        contragent_id=c_beta["id"],
                        activity_code=None,
                        net_amount=Decimal("40000.00"),
                        vat_rate_pct=Decimal("20.00"),
                        payment_date=d1,
                        allocations=[
                            {"activity_code": "A1", "share_pct": "60.00", "amount": "24000.00"},
                            {"activity_code": "A2", "share_pct": "40.00", "amount": "16000.00"},
                        ],
                    )
                ],
            },
            "expected": {
                "commitment": {
                    "certified": "50000.00",
                    "paid": "40000.00",
                    "unpaid": "10000.00",
                    "advance_outstanding": "0.00",
                },
                "activities": {
                    "A1": {
                        "committed": "60000.00",
                        "certified": "50000.00",
                        "paid": "24000.00",
                        "unpaid": "10000.00",
                        "advance_outstanding": "0.00",
                    },
                    "A2": {
                        "committed": "40000.00",
                        "certified": "0.00",
                        "paid": "16000.00",
                        "unpaid": "0.00",
                        "advance_outstanding": "0.00",
                    },
                },
                "activity_totals": {
                    "unpaid": "10000.00",
                    "advance_outstanding": "0.00",
                },
                "anti_regression": {
                    "activity_totals_unpaid_must_not_be": "26000.00",
                    "activity_totals_advance_must_not_be": "16000.00",
                },
            },
        },
        # ── Case 21 ──────────────────────────────────────────────────────
        {
            "case_number": 21,
            "slug": "gross_payment_settling_invoice_proportional_vat",
            "title_en": "Gross payment 6,000 settling invoice (net 10,000, VAT 2,000) derives net 5,000 and VAT 1,000",
            "title_bg": "Брутно плащане 6 000 по фактура (нето 10 000, ДДС 2 000) извежда нето 5 000 и ДДС 1 000",
            "rule_refs": ["6.1", "6.4#21"],
            "currency": "EUR",
            "inputs": {
                "invoice": {
                    "id": uid("21", "INV1"),
                    "invoice_number": "INV-C21-01",
                    "issue_date": d1,
                    "net_amount": "10000.00",
                    "vat_amount": "2000.00",
                    "gross_amount": "12000.00",
                    "status": "confirmed",
                },
                "payment": {
                    "id": uid("21", "PAY1"),
                    "payment_date": d2,
                    "currency": "EUR",
                    "gross_amount": "6000.00",
                    "vat_treatment": None,
                    "settlements": [{"invoice_id": uid("21", "INV1"), "settled_gross": "6000.00"}],
                    "status": "confirmed",
                },
            },
            "expected": {
                "gross_amount": "6000.00",
                "derived_net": "5000.00",
                "derived_vat": "1000.00",
                "status": "confirmed",
            },
        },
        # ── Case 22 ──────────────────────────────────────────────────────
        {
            "case_number": 22,
            "slug": "direct_gross_payment_no_vat_vs_unresolved_draft",
            "title_en": "Direct payment 5,000 gross: (a) explicit no-VAT counts; (b) no settlement/treatment stays draft",
            "title_bg": "Директно плащане 5 000 бруто: (а) без ДДС се отчита; (б) без третиране остава чернова за проверка",
            "rule_refs": ["6.1", "6.4#22"],
            "currency": "EUR",
            "inputs": {
                "variant_a": {
                    "id": uid("22", "PAY_A"),
                    "contragent_id": c_kappa["id"],
                    "activity_code": "06.1",
                    "payment_date": d1,
                    "currency": "EUR",
                    "gross_amount": "5000.00",
                    "settlements": [],
                    "vat_treatment": {"kind": "no_vat", "rate_pct": "0.00"},
                    "status": "confirmed",
                },
                "variant_b": {
                    "id": uid("22", "PAY_B"),
                    "contragent_id": c_kappa["id"],
                    "activity_code": "06.1",
                    "payment_date": d1,
                    "currency": "EUR",
                    "gross_amount": "5000.00",
                    "settlements": [],
                    "vat_treatment": None,
                    "status": "draft",
                },
            },
            "expected": {
                "variant_a": {
                    "status": "confirmed",
                    "derived_net": "5000.00",
                    "derived_vat": "0.00",
                    "counted_in_totals": True,
                    "paid": "5000.00",
                    "certified": "5000.00",
                    "forecast": "5000.00",
                },
                "variant_b": {
                    "status": "draft",
                    "needs_review": True,
                    "derived_net": None,
                    "derived_vat": None,
                    "counted_in_totals": False,
                    "paid": "0.00",
                    "certified": "0.00",
                    "forecast": "0.00",
                },
            },
        },
        # ── Case 23 ──────────────────────────────────────────────────────
        {
            "case_number": 23,
            "slug": "supply_contract_invoices_mode_with_opening_position",
            "title_en": "Supply contract 40,000 (mode invoices) with opening position 30,000/30,000 and later invoice 10,000",
            "title_bg": "Договор за доставка 40 000 (фактури) с начално салдо 30 000/30 000 и фактура 10 000",
            "rule_refs": ["6.2", "6.4#23"],
            "currency": "EUR",
            "inputs": {
                "commitment": {
                    "id": uid("23", "K23"),
                    "code": "K23",
                    "kind": "contract",
                    "certification_mode": "invoices",
                    "contragent_id": c_kappa["id"],
                    "value": "40000.00",
                    "status": "confirmed",
                },
                "opening_position": {
                    "as_of_date": d1,
                    "certified": "30000.00",
                    "paid": "30000.00",
                    "retention_held": "0.00",
                },
                "later_invoices": [
                    {
                        "id": uid("23", "INV_LATER"),
                        "commitment_id": uid("23", "K23"),
                        "kind": "invoice",
                        "invoice_number": "INV-C23-02",
                        "issue_date": d3,
                        "net_amount": "10000.00",
                        "vat_amount": "2000.00",
                        "gross_amount": "12000.00",
                        "status": "confirmed",
                    }
                ],
            },
            "expected": {
                "certified": "40000.00",
                "invoiced": "40000.00",
                "paid": "30000.00",
                "unpaid": "10000.00",
                "forecast": "40000.00",
                "remaining_work": "0.00",
                "review_flagged": False,
            },
        },
        # ── Case 24 ──────────────────────────────────────────────────────
        {
            "case_number": 24,
            "slug": "opening_position_with_retention_held",
            "title_en": "Contract 200,000 (mode acts) with opening position 120,000/100,000 and retention held 6,000",
            "title_bg": "Договор 200 000 (актове) с начално салдо 120 000/100 000 и задържана гаранция 6 000",
            "rule_refs": ["6.2", "6.4#24"],
            "currency": "EUR",
            "inputs": {
                "commitment": {
                    "id": uid("24", "K24"),
                    "code": "K24",
                    "kind": "contract",
                    "certification_mode": "acts",
                    "contragent_id": c_beta["id"],
                    "value": "200000.00",
                    "status": "confirmed",
                },
                "opening_position": {
                    "as_of_date": d1,
                    "certified": "120000.00",
                    "paid": "100000.00",
                    "retention_held": "6000.00",
                },
            },
            "expected": {
                "certified": "120000.00",
                "paid": "100000.00",
                "unpaid": "20000.00",
                "retention_held": "6000.00",
                "forecast": "200000.00",
                "remaining_work": "80000.00",
                "display_note_en": "of which retention 6,000",
                "display_note_bg": "от които гаранционно задържане 6 000,00",
            },
        },
        # ── Case 25 ──────────────────────────────────────────────────────
        {
            "case_number": 25,
            "slug": "approved_version_immutable_on_area_change_recalculate_creates_draft",
            "title_en": "Approved Case 12 stays unchanged when garage becomes 2,200 m2; recalculate creates draft 628,000",
            "title_bg": "Одобреният бюджет от случай 12 не се променя при гараж 2 200 м²; преизчисляването създава чернова 628 000",
            "rule_refs": ["6.3", "6.4#25"],
            "currency": "EUR",
            "inputs": {
                "approved_snapshot_areas_m2": {"offices": "9000.00", "garage": "2000.00", "rzp": "12500.00"},
                "updated_live_areas_m2": {"offices": "9000.00", "garage": "2200.00", "rzp": "12500.00"},
                "rzp_denominator_key": "rzp",
                "lines": [
                    {"activity_code": "03.2", "basis_area_keys": ["offices"], "rate": "60.00"},
                    {"activity_code": "03.2", "basis_area_keys": ["garage"], "rate": "40.00"},
                ],
                "action": "recalculate_from_current_areas",
            },
            "expected": {
                "approved_version": {
                    "status": "approved",
                    "offices_line_amount": "540000.00",
                    "garage_line_amount": "80000.00",
                    "activity_total": "620000.00",
                    "per_m2_rzp": "49.60",
                },
                "recalculated_draft_version": {
                    "status": "draft",
                    "offices_line_amount": "540000.00",
                    "garage_line_amount": "88000.00",
                    "activity_total": "628000.00",
                    "per_m2_rzp": "50.24",
                },
            },
        },
    ]

    return cases
