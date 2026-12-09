"""A Bulgarian progress claim prints as its protocol, акт обр. 19 (AUD-050).

An interim payment in Bulgaria is certified on the КСС quantities with a
protocol for the works carried out: per bill item the quantity, unit price and
value under the contract, what was done in the period and since the start,
then the totals, the VAT and the signatures. The claim held all of that, but
nothing printed it. All names and numbers below are synthetic.
"""

from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from pypdf import PdfReader

from app.modules.contracts.act19 import bg_date, bg_number, bg_quantity, build_act19, file_name, render_act19_pdf

L1, L2, L3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _line(line_id, code, description, unit, qty, rate, *, section="", order=0):
    qty, rate = Decimal(qty), Decimal(rate)
    return SimpleNamespace(
        id=line_id,
        code=code,
        description=description,
        unit=unit,
        quantity=qty,
        unit_rate=rate,
        total_value=qty * rate,
        scope_section=section,
        order_index=order,
    )


def _claim_line(line_id, qty, value, cumulative=None):
    return SimpleNamespace(
        contract_line_id=line_id,
        period_completed_qty=Decimal(qty),
        period_completed_value=Decimal(value),
        cumulative_completed_value=None if cumulative is None else Decimal(cumulative),
    )


def _party(role, name, primary=True):
    return SimpleNamespace(party_role=role, display_name=name, is_primary=primary)


def _fixture(**overrides):
    claim = SimpleNamespace(
        claim_number="PC-0002",
        application_date=date(2026, 11, 30),
        claim_date=None,
        period_from=date(2026, 11, 1),
        period_to=date(2026, 11, 30),
        gross_amount=Decimal("13000.00"),
        retention_amount=Decimal("650.00"),
        currency="EUR",
    )
    contract = SimpleNamespace(
        code="Д-2026-014",
        title="Груб строеж, жилищна сграда",
        total_value=Decimal("60500.00"),
        counterparty_type="client",
        currency="EUR",
    )
    project = SimpleNamespace(name="Жилищна сграда Лозенец", address={"street": "ул. Тестова 5", "city": "София"})
    lines = [
        _line(L1, "01.01", "Изкоп с багер", "м3", "1200", "8.50", section="Земни работи", order=1),
        _line(L2, "02.01", "Бетон C25/30 за фундаменти", "м3", "300", "160.00", section="Бетонови работи", order=2),
        _line(L3, "02.02", "Кофраж", "м2", "500", "12.00", section="Бетонови работи", order=3),
    ]
    kwargs = dict(
        claim=claim,
        contract=contract,
        project=project,
        contract_lines=lines,
        claim_lines=[_claim_line(L2, "75", "12000.00"), _claim_line(L3, "0", "0")],
        prior_qty_by_line={L1: Decimal("1200"), L2: Decimal("50")},
        prior_value_by_line={L1: Decimal("10200.00"), L2: Decimal("8000.00")},
        parties=[
            _party("employer", "Възложител Тест ЕООД"),
            _party("consultant", "Надзор Тест ООД"),
        ],
        vat_rate=Decimal("20"),
        own_company="Строител Тест АД",
    )
    kwargs.update(overrides)
    return kwargs


def test_the_rows_carry_contract_period_and_running_totals() -> None:
    act = build_act19(**_fixture())
    # L3 moved in no claim, so the protocol does not list it.
    assert [r.code for r in act.rows] == ["01.01", "02.01"]
    excavation, concrete = act.rows
    assert excavation.period_qty == 0 and excavation.cumulative_qty == Decimal("1200")
    assert excavation.cumulative_value == Decimal("10200.00")
    assert concrete.contract_qty == Decimal("300") and concrete.unit_rate == Decimal("160.00")
    assert concrete.contract_value == Decimal("48000.00")
    assert concrete.period_qty == Decimal("75") and concrete.period_value == Decimal("12000.00")
    assert concrete.cumulative_qty == Decimal("125") and concrete.cumulative_value == Decimal("20000.00")
    assert [r.section for r in act.rows] == ["Земни работи", "Бетонови работи"]


def test_the_totals_and_vat() -> None:
    act = build_act19(**_fixture())
    # The table totals what it lists; the whole contract is in the header.
    assert act.contract_total == Decimal("58200.00")
    assert act.contract_value == Decimal("60500.00")
    assert act.period_total == Decimal("12000.00")
    assert act.cumulative_total == Decimal("30200.00")
    assert act.vat_amount == Decimal("2400.00")
    assert act.period_total_with_vat == Decimal("14400.00")
    assert act.retention == Decimal("650.00")


def test_without_a_rate_there_is_no_vat_line() -> None:
    act = build_act19(**_fixture(vat_rate=None))
    assert act.vat_amount is None and act.period_total_with_vat is None


def test_the_parties_and_the_blank_for_one_not_named() -> None:
    act = build_act19(**_fixture())
    assert act.employer == "Възложител Тест ЕООД"
    # The contract is with a client, so this installation is the contractor.
    assert act.contractor == "Строител Тест АД"
    assert act.supervisor == "Надзор Тест ООД"

    sub = build_act19(
        **_fixture(
            parties=[],
            contract=SimpleNamespace(**{**vars(_fixture()["contract"]), "counterparty_type": "subcontractor"}),
        )
    )
    # On a subcontract this installation is the employer and the contractor
    # is left to be written in.
    assert sub.employer == "Строител Тест АД" and sub.contractor == "" and sub.supervisor == ""


def test_a_claim_billed_off_cost_prints_one_row() -> None:
    act = build_act19(**_fixture(claim_lines=[], prior_qty_by_line={}, prior_value_by_line={}))
    assert len(act.rows) == 1
    assert act.rows[0].period_value == Decimal("13000.00")
    assert act.rows[0].period_qty is None


def test_numbers_and_dates_read_the_bulgarian_way() -> None:
    assert bg_number(Decimal("1234567.5")) == "1 234 567,50"
    assert bg_quantity(Decimal("125")) == "125"
    assert bg_quantity(Decimal("12.5")) == "12,5"
    assert bg_quantity(Decimal("0.1234")) == "0,123"
    assert bg_date(date(2026, 11, 30)) == "30.11.2026"
    assert bg_date("2026-11-01") == "01.11.2026"


def test_the_pdf_reads_as_the_protocol() -> None:
    act = build_act19(**_fixture())
    pdf = render_act19_pdf(act)
    assert pdf.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(pdf))
    text = "\n".join(page.extract_text() for page in reader.pages).replace(" ", " ")
    for expected in (
        "ПРОТОКОЛ",
        "акт обр. 19",
        "№ PC-0002 от 30.11.2026, за периода от 01.11.2026 до 30.11.2026",
        "Жилищна сграда Лозенец, ул. Тестова 5, София",
        "Д-2026-014 – Груб строеж, жилищна сграда, стойност 60 500,00 EUR",
        "Възложител Тест ЕООД",
        "Строител Тест АД",
        "Надзор Тест ООД",
        "Бетон C25/30 за фундаменти",
        "12 000,00",
        "ДДС 20 %",
        "2 400,00",
        "14 400,00 EUR",
        "Задържана гаранция",
        "Строителен надзор",
    ):
        assert expected in text, expected
    assert file_name(act) == "Akt19_PC-0002.pdf"


def test_a_long_bill_runs_over_pages_with_the_header_repeated() -> None:
    lines = [_line(uuid.uuid4(), f"{i:03d}", f"Позиция {i}", "бр", "10", "5", order=i) for i in range(120)]
    claim_lines = [_claim_line(line.id, "1", "5.00") for line in lines]
    act = build_act19(
        **_fixture(contract_lines=lines, claim_lines=claim_lines, prior_qty_by_line={}, prior_value_by_line={})
    )
    reader = PdfReader(io.BytesIO(render_act19_pdf(act)))
    assert len(reader.pages) >= 3
    for page in reader.pages:
        assert "Наименование на СМР" in page.extract_text()
    assert "Подписали" in reader.pages[-1].extract_text()
