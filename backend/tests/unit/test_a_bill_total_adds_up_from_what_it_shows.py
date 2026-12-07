"""A bill's total is the sum of the figures shown beside it (AUD-051).

The structured view, the list, the cost breakdown and the statistics each
showed the direct cost and every markup rounded to cents, then rounded the
UNROUNDED sum for the total. A 12.345 net line with 20% ДДС therefore read
12.35 + 2.47 over a total of 14.81.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.boq.models import BOQ, BOQMarkup, Position
from app.modules.boq.service import BOQService
from app.modules.projects.models import Project
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with transactional_session() as s:
        yield s


@pytest_asyncio.fixture
async def bill(session: AsyncSession) -> BOQ:
    owner = User(email=f"b-{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", full_name="B")
    session.add(owner)
    await session.flush()
    project = Project(name="ДДС", owner_id=owner.id, currency="EUR", country_code="BG")
    session.add(project)
    await session.flush()
    boq = BOQ(project_id=project.id, name="КСС")
    session.add(boq)
    await session.flush()
    session.add(
        Position(
            boq_id=boq.id,
            ordinal="01",
            description="Мазилка",
            unit="m2",
            quantity="1",
            unit_rate="12.345",
            total="12.345",
            sort_order=1,
        )
    )
    session.add(BOQMarkup(boq_id=boq.id, name="ДДС", category="tax", percentage="20", sort_order=1))
    await session.flush()
    return boq


@pytest.mark.asyncio
async def test_every_read_of_the_bill_adds_up(session: AsyncSession, bill: BOQ) -> None:
    service = BOQService(session)

    structured = await service.get_boq_structured(bill.id)
    shown = Decimal(str(structured.direct_cost)) + sum(Decimal(str(m.amount)) for m in structured.markups)
    assert Decimal(str(structured.direct_cost)) == Decimal("12.35")
    assert Decimal(str(structured.net_total)) == shown == Decimal("14.82")
    assert Decimal(str(structured.grand_total)) == shown

    breakdown = await service.get_cost_breakdown(bill.id)
    assert Decimal(str(breakdown.grand_total)) == Decimal(str(breakdown.direct_cost)) + sum(
        Decimal(str(m.amount)) for m in breakdown.markups
    )

    statistics = await service.get_statistics(bill.id)
    assert Decimal(str(statistics.grand_total)) == Decimal("14.82")

    totals = (await service.compute_boq_totals([bill.id]))[bill.id]
    assert Decimal(str(totals["grand_total"])) == Decimal(str(totals["direct_cost"])) + Decimal(
        str(totals["markups_total"])
    )
