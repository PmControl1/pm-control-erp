# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Creating an RFQ answers with the RFQ it made (AUD-020).

``POST /rfq-bidding/`` failed every time with a 500. The new RFQ was flushed
and serialised as it stood: its ``bids`` had never been loaded, and reading
them (and the timestamps the database fills) is a lazy load, which an async
session refuses with ``MissingGreenlet``. The error rolled the creation back
too, so no RFQ could be made through the API at all.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.rfq_bidding.schemas import RFQCreate, RFQLineCreate, RFQResponse
from app.modules.rfq_bidding.service import RFQService
from tests._pg import transactional_session


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    async with transactional_session() as s:
        yield s


def _rfq(**extra) -> RFQCreate:
    return RFQCreate(
        project_id=uuid.uuid4(),
        title="Кофражни и бетонови работи",
        currency_code="EUR",
        status="draft",
        issued_to_contacts=[],
        metadata={},
        **extra,
    )


@pytest.mark.asyncio
async def test_a_new_rfq_serialises_as_the_api_answers_it(session: AsyncSession) -> None:
    rfq = await RFQService(session).create_rfq(_rfq(), user_id=str(uuid.uuid4()))

    answer = RFQResponse.model_validate(rfq)

    assert answer.title == "Кофражни и бетонови работи"
    assert answer.rfq_number.startswith("RFQ-")
    assert answer.bids == []
    assert answer.created_at is not None


@pytest.mark.asyncio
async def test_a_new_rfq_with_scope_lines_serialises_them(session: AsyncSession) -> None:
    lines = [
        RFQLineCreate(description="Кофраж на фундаменти", unit="m2", quantity="120"),
        RFQLineCreate(description="Бетон C25/30", unit="m3", quantity="48.5"),
    ]
    rfq = await RFQService(session).create_rfq(_rfq(lines=lines), user_id=str(uuid.uuid4()))

    answer = RFQResponse.model_validate(rfq)

    assert [line.description for line in answer.lines] == ["Кофраж на фундаменти", "Бетон C25/30"]


@pytest.mark.asyncio
async def test_a_new_bid_serialises_as_the_api_answers_it(session: AsyncSession) -> None:
    from app.modules.rfq_bidding.schemas import BidCreate, RFQBidResponse

    service = RFQService(session)
    actor = str(uuid.uuid4())
    rfq = await service.create_rfq(_rfq(), user_id=actor)
    await service.issue_rfq(rfq.id, actor_id=actor, reason="Ready")

    bid = await service.submit_bid(
        BidCreate(rfq_id=rfq.id, bidder_contact_id=str(uuid.uuid4()), bid_amount="125000.50", currency_code="EUR"),
        user_id=actor,
    )

    answer = RFQBidResponse.model_validate(bid)
    assert str(answer.bid_amount) == "125000.50"
