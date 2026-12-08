"""AUD-094: the duplicate-email check looked at every tenant's contacts.

Contacts are scoped to the user who created them (admins see all), but the
409 on create and update searched the whole table, so a user learned that
somebody else had a contact with that address and was handed its id - and
could not file their own contact under an address another tenant used.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.contacts.schemas import ContactCreate, ContactUpdate
from app.modules.contacts.service import ContactService
from tests._pg import transactional_session

EMAIL = "office@synthetic-supplier.example"


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


def _new(email: str | None = EMAIL) -> ContactCreate:
    return ContactCreate(contact_type="supplier", company_name="Synthetic Supplier", primary_email=email)


async def test_another_users_contact_neither_blocks_nor_leaks(session) -> None:
    service = ContactService(session)
    alice, bob = str(uuid.uuid4()), str(uuid.uuid4())
    hers = await service.create_contact(_new(), user_id=alice)

    mine = await service.create_contact(_new(), user_id=bob)

    assert mine.id != hers.id
    assert mine.tenant_id == bob


async def test_a_duplicate_among_your_own_contacts_is_still_refused(session) -> None:
    service = ContactService(session)
    alice = str(uuid.uuid4())
    first = await service.create_contact(_new(), user_id=alice)

    with pytest.raises(HTTPException) as refused:
        await service.create_contact(_new(), user_id=alice)

    assert refused.value.status_code == 409
    assert str(first.id) in refused.value.detail, "the caller may open their own duplicate"


async def test_an_administrator_still_sees_every_duplicate(session) -> None:
    service = ContactService(session)
    await service.create_contact(_new(), user_id=str(uuid.uuid4()))

    with pytest.raises(HTTPException) as refused:
        await service.create_contact(_new(), user_id=str(uuid.uuid4()), sees_all=True)

    assert refused.value.status_code == 409


async def test_an_update_to_another_users_address_neither_blocks_nor_leaks(session) -> None:
    service = ContactService(session)
    alice, bob = str(uuid.uuid4()), str(uuid.uuid4())
    hers = await service.create_contact(_new(), user_id=alice)
    mine = await service.create_contact(_new("someone@synthetic-other.example"), user_id=bob)

    updated = await service.update_contact(mine.id, ContactUpdate(primary_email=EMAIL), user_id=bob)

    assert updated.primary_email == EMAIL
    assert str(hers.id) not in repr(updated.__dict__)
