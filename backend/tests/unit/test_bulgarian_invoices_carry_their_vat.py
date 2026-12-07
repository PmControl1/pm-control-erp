# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Invoices on a Bulgarian project carry ДДС (AUD-050).

An invoice raised from a certified claim took its VAT from the contract's
``metadata.einvoice.vat_rate`` and nothing else. Bulgarian contracts do not
carry one, so every such invoice said 0.00 ДДС. It now takes the project's own
rate, and on a Bulgarian project without one the Bulgarian rate on the claim
date. A rate the contract states, 0 included, still wins, and outside Bulgaria
no rate is invented (``test_a_claim_invoice_outside_a_certificate_country_keeps_its_vat``).

An invoice typed in with a tax configuration and no tax amount was stored with
0.00 tax and the configuration ignored. The tax is now worked out from it.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select

from app.modules.contracts.models import Contract, ProgressClaim
from app.modules.finance.schemas import InvoiceCreate
from app.modules.finance.service import FinanceService
from app.modules.i18n_foundation.models import TaxConfiguration
from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import transactional_session

OWNER_ID = uuid.uuid4()


@pytest_asyncio.fixture
async def session():
    async with transactional_session() as s:
        s.add(User(id=OWNER_ID, email=f"bg-vat-{uuid.uuid4().hex[:6]}@test.io", hashed_password="x", full_name="O"))
        await s.flush()
        yield s


async def _project(s, *, vat: str | None = None) -> Project:
    project = Project(
        id=uuid.uuid4(),
        name="Жилищна сграда Лозенец",
        owner_id=OWNER_ID,
        currency="EUR",
        country_code="BG",
        status="active",
        default_vat_rate=vat,
    )
    s.add(project)
    await s.flush()
    return project


async def _certified_claim(s, project: Project, *, einvoice: dict | None = None, gross: str = "10000.00"):
    contract = Contract(
        id=uuid.uuid4(),
        code=f"C-{uuid.uuid4().hex[:8]}",
        title="Груб строеж",
        project_id=project.id,
        currency="EUR",
        retention_percent=Decimal("0"),
        status="active",
        terms={},
        metadata_={"einvoice": einvoice} if einvoice else {},
    )
    s.add(contract)
    await s.flush()
    claim = ProgressClaim(
        id=uuid.uuid4(),
        contract_id=contract.id,
        claim_number="Акт 3",
        claim_date="2026-11-30",
        gross_amount=Decimal(gross),
        retention_amount=Decimal("0"),
        net_due=Decimal(gross),
        currency="EUR",
        status="certified",
    )
    s.add(claim)
    await s.flush()
    return claim


@pytest.mark.asyncio
async def test_a_claim_invoice_on_a_bulgarian_project_carries_20_percent(session) -> None:
    await _bulgarian_vat_config(session)  # as the registry seed holds it
    claim = await _certified_claim(session, await _project(session))

    invoice = await FinanceService(session).create_receivable_from_claim(claim.id)

    assert Decimal(str(invoice.tax_amount)) == Decimal("2000.00")
    assert Decimal(str(invoice.amount_total)) == Decimal("12000.00")


@pytest.mark.asyncio
async def test_the_projects_own_rate_comes_first(session) -> None:
    claim = await _certified_claim(session, await _project(session, vat="9"))

    invoice = await FinanceService(session).create_receivable_from_claim(claim.id)

    assert Decimal(str(invoice.tax_amount)) == Decimal("900.00")


@pytest.mark.asyncio
async def test_a_rate_the_contract_states_is_kept_even_when_it_is_zero(session) -> None:
    # An exempt or reverse-charge supply is agreed on the contract as 0.
    claim = await _certified_claim(session, await _project(session), einvoice={"vat_rate": "0"})

    invoice = await FinanceService(session).create_receivable_from_claim(claim.id)

    assert Decimal(str(invoice.tax_amount)) == Decimal("0")


async def _bulgarian_vat_config(s) -> TaxConfiguration:
    row = (
        (
            await s.execute(
                select(TaxConfiguration).where(
                    TaxConfiguration.country_code == "BG", TaxConfiguration.tax_type == "vat"
                )
            )
        )
        .scalars()
        .first()
    )
    if row is None:  # the registry seed is absent: make the one this needs
        row = TaxConfiguration(
            country_code="BG", tax_name="ДДС", rate_pct="20.0", tax_type="vat", effective_from="1999-01-01"
        )
        s.add(row)
        await s.flush()
    return row


def _manual(project: Project, **extra) -> InvoiceCreate:
    return InvoiceCreate(
        project_id=project.id,
        invoice_direction="receivable",
        invoice_date="2026-11-30",
        currency_code="EUR",
        amount_subtotal="1234.50",
        **extra,
    )


@pytest.mark.asyncio
async def test_a_typed_invoice_takes_its_tax_from_the_tax_configuration_it_names(session) -> None:
    project = await _project(session)
    config = await _bulgarian_vat_config(session)

    invoice = await FinanceService(session).create_invoice(_manual(project, tax_config_id=str(config.id)))

    assert Decimal(str(invoice.tax_amount)) == Decimal("246.90")
    assert Decimal(str(invoice.amount_total)) == Decimal("1481.40")


@pytest.mark.asyncio
async def test_a_tax_amount_the_caller_sends_is_kept(session) -> None:
    project = await _project(session)
    config = await _bulgarian_vat_config(session)

    invoice = await FinanceService(session).create_invoice(
        _manual(project, tax_config_id=str(config.id), tax_amount="0")
    )

    assert Decimal(str(invoice.tax_amount)) == Decimal("0")


@pytest.mark.asyncio
async def test_an_unknown_tax_configuration_is_refused(session) -> None:
    project = await _project(session)

    with pytest.raises(HTTPException) as refused:
        await FinanceService(session).create_invoice(_manual(project, tax_config_id=str(uuid.uuid4())))

    assert refused.value.status_code == 400
