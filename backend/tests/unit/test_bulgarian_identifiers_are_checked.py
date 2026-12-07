"""Bulgarian party identifiers are checked, not only stored (AUD-048).

- ``check_eik("000000000")`` passed: its check digit is 0.
- ``POST /subcontractors/tax-id/validate`` matched BG against ``\\d{9,10}``
  with no checksum, so it refused a valid 13-digit branch ЕИК and accepted
  a mistyped one.
- Subcontractors, contacts and legal entities stored whatever digits came.

Every number here is synthetic: built from a made-up body and its computed
check digit, never a real firm's or person's.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.party_identifiers.bg import (
    branch_check_digit,
    bulgarian_party_id_problem,
    check_eik,
    egn_is_valid,
    eik_check_digit,
)
from app.modules.subcontractors.tax_id import validate_tax_id
from tests._pg import transactional_session

EIK = "12345678" + str(eik_check_digit("12345678"))  # 123456786
BAD_EIK = EIK[:8] + str((int(EIK[8]) + 1) % 10)
BRANCH = EIK + "001" + str(branch_check_digit(EIK[8] + "001"))
EGN = "9901011230"  # 1999-01-01, made-up serial, valid check digit


def test_the_synthetic_numbers_are_what_they_claim() -> None:
    assert check_eik(EIK).valid and not check_eik(BAD_EIK).valid
    assert check_eik(BRANCH).valid and len(BRANCH) == 13
    assert egn_is_valid(EGN)


def test_the_all_zeros_eik_is_refused() -> None:
    assert not check_eik("000000000").valid
    assert bulgarian_party_id_problem("000000000") is not None


@pytest.mark.parametrize("egn", ["9913011234", "9902301234", "9901011231"])
def test_an_egn_needs_a_real_date_and_its_check_digit(egn: str) -> None:
    assert not egn_is_valid(egn)


@pytest.mark.parametrize("value", [EIK, f"BG{EIK}", f"BG {EIK}", BRANCH, EGN])
def test_the_endpoint_accepts_every_valid_shape(value: str) -> None:
    assert validate_tax_id("BG", value).format_valid


@pytest.mark.parametrize("value", [BAD_EIK, "000000000", BRANCH[:12] + str((int(BRANCH[12]) + 1) % 10), "9901011231"])
def test_the_endpoint_refuses_a_failed_check_digit(value: str) -> None:
    result = validate_tax_id("BG", value)
    assert not result.format_valid
    assert (result.reason or "").startswith("checksum_mismatch")


# -- the forms ----------------------------------------------------------------------------


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


def _unprocessable(exc: pytest.ExceptionInfo[HTTPException], field: str) -> None:
    assert exc.value.status_code == 422
    assert exc.value.detail["field"] == field


@pytest.mark.asyncio
async def test_a_subcontractor_with_a_mistyped_eik_is_refused(session: AsyncSession) -> None:
    from app.modules.subcontractors.schemas import SubcontractorCreate, SubcontractorUpdate
    from app.modules.subcontractors.service import SubcontractorService

    service = SubcontractorService(session)
    with pytest.raises(HTTPException) as refused:
        await service.create_subcontractor(SubcontractorCreate(legal_name="Строй ООД", country="BG", tax_id=BAD_EIK))
    _unprocessable(refused, "tax_id")

    sub = await service.create_subcontractor(SubcontractorCreate(legal_name="Строй ООД", country="BG", tax_id=EIK))
    with pytest.raises(HTTPException) as refused_update:
        await service.update_subcontractor(sub.id, SubcontractorUpdate(tax_id="000000000"))
    _unprocessable(refused_update, "tax_id")

    # Another country keeps its own rules: the BG check doesn't apply.
    await service.create_subcontractor(SubcontractorCreate(legal_name="Bau GmbH", country="DE", tax_id=BAD_EIK))


@pytest.mark.asyncio
async def test_a_contact_with_a_mistyped_vat_number_is_refused(session: AsyncSession) -> None:
    from app.modules.contacts.schemas import ContactCreate, ContactUpdate
    from app.modules.contacts.service import ContactService

    service = ContactService(session)
    with pytest.raises(HTTPException) as refused:
        await service.create_contact(
            ContactCreate(contact_type="supplier", company_name="Доставки ЕООД", country_code="BG", vat_number=BAD_EIK)
        )
    _unprocessable(refused, "vat_number")

    contact = await service.create_contact(
        ContactCreate(contact_type="supplier", company_name="Доставки ЕООД", country_code="BG", vat_number=f"BG{EIK}")
    )
    with pytest.raises(HTTPException) as refused_update:
        await service.update_contact(contact.id, ContactUpdate(vat_number=BAD_EIK))
    _unprocessable(refused_update, "vat_number")


@pytest.mark.asyncio
async def test_a_legal_entity_with_a_mistyped_eik_is_refused(session: AsyncSession) -> None:
    from app.modules.legal_entities.service import LegalEntityService

    service = LegalEntityService(session)
    base = {
        "code": f"BG-{uuid.uuid4().hex[:6]}",
        "name": "ПМ Проект ООД",
        "country_code": "BG",
        "functional_currency": "EUR",
    }
    with pytest.raises(HTTPException) as refused:
        await service.create_entity({**base, "registration_number": BAD_EIK})
    _unprocessable(refused, "registration_number")

    entity = await service.create_entity({**base, "registration_number": EIK, "tax_id": f"BG{EIK}"})
    with pytest.raises(HTTPException) as refused_update:
        await service.update_entity(entity.id, {"tax_id": f"BG{BAD_EIK}"})
    _unprocessable(refused_update, "tax_id")
