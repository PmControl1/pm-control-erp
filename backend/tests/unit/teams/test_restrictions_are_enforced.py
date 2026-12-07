# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""A record restricted to a team is hidden from the rest of the project (AUD-039).

Projects could restrict a record to a team, the restriction was stored, and
no module read it: every kind in the catalogue was ``enforced = False``, so a
member outside the team still opened and listed the record (reproduced on a
BOQ). Five kinds are now enforced, each in the access gate that every read of
one record (and of its children) already passes, and in its list:

    BOQ, contract, invoice, BIM model, tender package.

For each, a member of the named team keeps the record, a member outside it
gets 404, and the project owner and system admins are never locked out.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from fastapi import HTTPException

from app.modules.teams.entity_types import enforced_entity_type_keys
from tests.unit.teams.conftest import make_membership, make_project, make_restriction, make_team, make_user

pytestmark = pytest.mark.asyncio

ENFORCED = ("boq", "contract", "invoice", "model", "tender_package")


async def _people(session):
    """An owner, an admin, a member of the restricted team and one outside it."""
    owner = await make_user(session)
    admin = await make_user(session, role="admin")
    insider = await make_user(session)
    outsider = await make_user(session)
    project = await make_project(session, owner.id)
    restricted_team = await make_team(session, project.id, name="Commercial", is_default=True)
    other_team = await make_team(session, project.id, name="Site", sort_order=1)
    await make_membership(session, restricted_team.id, insider.id)
    await make_membership(session, other_team.id, outsider.id)
    return project, restricted_team, {"owner": owner, "admin": admin, "insider": insider, "outsider": outsider}


async def _record(session, kind: str, project_id: uuid.UUID):
    if kind == "boq":
        from app.modules.boq.models import BOQ

        row = BOQ(project_id=project_id, name="Обект Лозенец - КСС")
    elif kind == "contract":
        from app.modules.contracts.models import Contract

        row = Contract(project_id=project_id, code=f"C-{uuid.uuid4().hex[:6]}")
    elif kind == "invoice":
        from app.modules.finance.models import Invoice

        row = Invoice(
            project_id=project_id,
            invoice_direction="payable",
            invoice_number=f"INV-{uuid.uuid4().hex[:6]}",
            invoice_date=date(2026, 12, 1).isoformat(),
        )
    elif kind == "model":
        from app.modules.bim_hub.models import BIMModel

        row = BIMModel(project_id=project_id, name="Конструкция")
    else:
        from app.modules.tendering.models import TenderPackage

        row = TenderPackage(project_id=project_id, name="Груб строеж")
    session.add(row)
    await session.flush()
    return row


async def _open(session, kind: str, record_id: uuid.UUID, user) -> None:
    """Open one record through its module's own access gate, as its routes do."""
    user_id = str(user.id)
    payload = {"sub": user_id, "role": user.role}
    if kind == "boq":
        from app.modules.boq.router import _verify_boq_owner

        await _verify_boq_owner(session, record_id, user_id, payload)
    elif kind == "contract":
        from app.modules.contracts.router import _verify_contract_access

        await _verify_contract_access(session, record_id, user_id)
    elif kind == "invoice":
        from app.modules.finance.router import _require_invoice_access

        await _require_invoice_access(session, record_id, user_id)
    elif kind == "model":
        from app.modules.bim_hub.router import _verify_model_access
        from app.modules.bim_hub.service import BIMHubService

        await _verify_model_access(BIMHubService(session), record_id, user_id)
    else:
        from app.modules.tendering.router import _verify_package_owner
        from app.modules.tendering.service import TenderingService

        await _verify_package_owner(TenderingService(session), session, record_id, user_id, payload)


def test_the_catalogue_names_these_kinds_as_enforced() -> None:
    assert set(ENFORCED) <= enforced_entity_type_keys()


@pytest.mark.parametrize("kind", ENFORCED)
async def test_a_member_outside_the_team_cannot_open_it(session, kind: str) -> None:
    project, team, people = await _people(session)
    record = await _record(session, kind, project.id)
    await make_restriction(session, team.id, entity_type=kind, entity_id=str(record.id))

    with pytest.raises(HTTPException) as refused:
        await _open(session, kind, record.id, people["outsider"])
    assert refused.value.status_code == 404


@pytest.mark.parametrize("kind", ENFORCED)
async def test_the_team_the_owner_and_an_admin_still_open_it(session, kind: str) -> None:
    project, team, people = await _people(session)
    record = await _record(session, kind, project.id)
    await make_restriction(session, team.id, entity_type=kind, entity_id=str(record.id))

    for who in ("insider", "owner", "admin"):
        await _open(session, kind, record.id, people[who])


@pytest.mark.parametrize("kind", ENFORCED)
async def test_an_unrestricted_record_stays_open_to_every_member(session, kind: str) -> None:
    project, _team, people = await _people(session)
    record = await _record(session, kind, project.id)

    await _open(session, kind, record.id, people["outsider"])


async def test_the_bill_register_leaves_out_a_restricted_bill(session) -> None:
    from app.modules.boq.router import list_boqs
    from app.modules.boq.service import BOQService

    project, team, people = await _people(session)
    hidden = await _record(session, "boq", project.id)
    shown = await _record(session, "boq", project.id)
    await make_restriction(session, team.id, entity_type="boq", entity_id=str(hidden.id))

    async def listed(user) -> set[uuid.UUID]:
        rows = await list_boqs(
            _user_id=str(user.id),
            payload={"sub": str(user.id), "role": user.role},
            session=session,
            project_id=project.id,
            offset=0,
            limit=50,
            service=BOQService(session),
        )
        return {row.id for row in rows}

    assert await listed(people["outsider"]) == {shown.id}
    assert await listed(people["insider"]) == {hidden.id, shown.id}
    assert await listed(people["owner"]) == {hidden.id, shown.id}


async def test_the_contract_register_leaves_out_a_restricted_contract_and_counts_right(session) -> None:
    from app.modules.contracts.router import list_contracts

    project, team, people = await _people(session)
    hidden = await _record(session, "contract", project.id)
    shown = await _record(session, "contract", project.id)
    await make_restriction(session, team.id, entity_type="contract", entity_id=str(hidden.id))

    page = await list_contracts(
        session=session,
        user_id=str(people["outsider"].id),
        project_id=project.id,
        status=None,
        counterparty_type=None,
        contract_type=None,
        offset=0,
        limit=50,
        _perm=None,
    )

    assert [item.id for item in page.items] == [shown.id]
    assert page.total == 1
