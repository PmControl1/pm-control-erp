"""The complete Bulgarian walkthrough fills every module group it lists.

Each module group writes in its own savepoint and records itself as filled or
skipped, so the walkthrough still opens if one module's tables drift. These
tests hold the other side of that bargain: in the suite nothing may be
skipped, every group's rows are readable through the module's own API, nothing
is written to firm-wide registers, and two users can each open their own copy.
"""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.bulgarian_demo import install_bulgarian_demo
from app.core.bulgarian_demo_showcase import DEMO_PHOTOS, SHOWCASE
from app.modules.documents.models import ProjectPhoto
from app.modules.projects.models import Project

from .test_bulgarian_demo import _owner

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 12, 10)

#: Firm-wide registers the walkthrough must never write to: they are shared by
#: everyone in the firm, so a demo row there would show up in real work.
FIRM_WIDE = (
    ("app.modules.contacts.models", "Contact"),
    ("app.modules.equipment.models", "Equipment"),
    ("app.modules.subcontractors.models", "Subcontractor"),
    ("app.modules.supplier_catalogs.models", "Vendor"),
    ("app.modules.resources.models", "Resource"),
    ("app.modules.resources.models", "Skill"),
    ("app.modules.costs.models", "CostItem"),
    ("app.modules.catalog.models", "CatalogResource"),
    ("app.modules.crm.models", "Account"),
    ("app.modules.portal.models", "PortalUser"),
    ("app.modules.portfolio.models", "PortfolioNode"),
    ("app.modules.users.models", "User"),
)

#: One list read per screen the walkthrough fills, as the screen asks for it.
#: ``{pid}`` is the demo project, ``{dev}`` its sales development; a path
#: without ``{pid}`` gets ``?project_id=`` like the screens send it.
ENDPOINTS = (
    ("projects", "/api/v1/projects/{pid}/milestones/"),
    ("projects", "/api/v1/projects/{pid}/wbs/"),
    ("teams", "/api/v1/teams/project/{pid}/roster"),
    ("meetings", "/api/v1/meetings/"),
    ("meetings", "/api/v1/meetings/open-actions/"),
    ("rfi", "/api/v1/rfi/"),
    ("interface_management", "/api/v1/interface-management/projects/{pid}/interfaces"),
    ("correspondence", "/api/v1/correspondence/"),
    ("phonelog", "/api/v1/phonelog/"),
    ("cde", "/api/v1/cde/containers/"),
    ("submittals", "/api/v1/submittals/"),
    ("transmittals", "/api/v1/transmittals/"),
    ("source_data", "/api/v1/source-data/documents"),
    ("review_authority", "/api/v1/review-authority/cycles/"),
    ("inspections", "/api/v1/inspections/"),
    ("ncr", "/api/v1/ncr/"),
    ("construction_control", "/api/v1/construction-control/inspections"),
    ("construction_control", "/api/v1/construction-control/materials"),
    ("construction_control", "/api/v1/construction-control/gates"),
    ("punchlist", "/api/v1/punchlist/items/"),
    ("forms", "/api/v1/forms/submissions"),
    ("safety", "/api/v1/safety/incidents/"),
    ("safety", "/api/v1/safety/observations/"),
    ("hse_advanced", "/api/v1/hse-advanced/jsa/"),
    ("hse_advanced", "/api/v1/hse-advanced/permits/"),
    ("hse_advanced", "/api/v1/hse-advanced/audits/"),
    ("temporary_works", "/api/v1/temporary-works/projects/{pid}/items"),
    ("commissioning", "/api/v1/commissioning/systems/"),
    ("closeout", "/api/v1/closeout/projects/{pid}/package"),
    ("defects_liability", "/api/v1/defects-liability/projects/{pid}/warranties"),
    ("daily_diary", "/api/v1/daily-diary/diaries/"),
    ("fieldreports", "/api/v1/fieldreports/reports/"),
    ("field_time", "/api/v1/field-time/timesheets/"),
    ("contracts", "/api/v1/contracts/contracts/"),
    ("procurement", "/api/v1/procurement/"),
    ("procurement", "/api/v1/procurement/requisitions/"),
    ("rfq_bidding", "/api/v1/rfq-bidding/"),
    ("bid_management", "/api/v1/bid-management/bid-packages/"),
    ("variations", "/api/v1/variations/variation-requests/"),
    ("variations", "/api/v1/variations/variation-orders/"),
    ("variations", "/api/v1/variations/daywork-sheets/"),
    ("moc", "/api/v1/moc/"),
    ("changeorders", "/api/v1/changeorders/"),
    ("estimate_basis", "/api/v1/estimate-basis/projects/{pid}"),
    ("preliminaries", "/api/v1/preliminaries/items/"),
    ("allowances", "/api/v1/allowances/projects/{pid}"),
    ("design_options", "/api/v1/design-options/sets/"),
    ("rom_estimate", "/api/v1/rom-estimate/projects/{pid}/estimates/"),
    ("schedule_advanced", "/api/v1/schedule-advanced/master-schedules/"),
    ("schedule_advanced", "/api/v1/schedule-advanced/calendars/"),
    ("costmodel", "/api/v1/costmodel/projects/{pid}/5d/budget-lines/"),
    ("costmodel", "/api/v1/costmodel/projects/{pid}/5d/snapshots/"),
    ("progress", "/api/v1/progress/entries/"),
    ("full_evm", "/api/v1/full-evm/baselines/"),
    ("cvr", "/api/v1/cvr/reports/"),
    ("property_dev", "/api/v1/property-dev/developments/"),
    ("property_dev", "/api/v1/property-dev/plots/?development_id={dev}"),
    ("property_dev", "/api/v1/property-dev/buyers/?development_id={dev}"),
    ("site_prep", "/api/v1/site-prep/projects/{pid}/items"),
    ("site_logistics", "/api/v1/site-logistics/deliveries/"),
    ("site_inventory", "/api/v1/site-inventory/projects/{pid}/movements"),
    ("site_supervision", "/api/v1/site-supervision/visits/"),
    ("resources", "/api/v1/resources/requests/"),
    ("credentials", "/api/v1/credentials/"),
    ("payroll", "/api/v1/payroll/projects/{pid}/batches/"),
    ("prefab", "/api/v1/prefab/units/"),
    ("carbon", "/api/v1/carbon/inventories"),
    ("esg", "/api/v1/esg/entries/"),
    ("geo_hub", "/api/v1/geo-hub/anchors/"),
    ("requirements", "/api/v1/requirements/"),
    ("reporting", "/api/v1/reporting/reports/"),
    ("qms", "/api/v1/qms/itp-plans"),
    ("finance", "/api/v1/finance/evm/"),
    ("schedule", "/api/v1/schedule/baselines/"),
    ("risk", "/api/v1/risk/"),
    ("assemblies", "/api/v1/assemblies/"),
    ("bim_requirements", "/api/v1/bim-requirements/sets/"),
    ("bcf", "/api/v1/bcf/projects/{pid}/topics/"),
    ("validation", "/api/v1/validation/reports/"),
    ("documents", "/api/v1/documents/photos/"),
)


def _count(body: object) -> int:
    """Rows in a list response, whatever envelope the module uses."""
    if isinstance(body, list):
        return len(body)
    if isinstance(body, dict):
        for key in ("items", "data", "results", "rows", "entries"):
            if isinstance(body.get(key), list):
                return len(body[key])
        return 1 if body else 0
    return 0


async def _install(session, owner, tmp_path):
    result = await install_bulgarian_demo(session, owner.id, template_id="complete", today=TODAY, upload_base=tmp_path)
    return result, await session.get(Project, result.project_id)


async def test_every_module_group_is_filled_and_none_is_skipped(pg_session, tmp_path):
    owner = await _owner(pg_session, role="editor")
    result, project = await _install(pg_session, owner, tmp_path)
    assert result.template_id == "complete"
    report = project.metadata_["demo_showcase"]
    assert report["skipped"] == []
    assert report["filled"] == [key for key, _ in SHOWCASE]
    photos = (await pg_session.scalars(select(ProjectPhoto).where(ProjectPhoto.project_id == project.id))).all()
    assert len(photos) == len(DEMO_PHOTOS)
    for photo in photos:
        assert photo.caption.startswith("ДЕМО илюстрация")
        assert Path(photo.file_path).read_bytes()[:3] == b"\xff\xd8\xff"


async def test_the_other_examples_stay_as_they_were(pg_session, tmp_path):
    owner = await _owner(pg_session)
    result = await install_bulgarian_demo(pg_session, owner.id, today=TODAY, upload_base=tmp_path)
    project = await pg_session.get(Project, result.project_id)
    assert "demo_showcase" not in project.metadata_
    assert await pg_session.scalar(select(func.count()).select_from(ProjectPhoto)) == 0


async def test_nothing_is_written_to_firm_wide_registers(pg_session, tmp_path):
    import importlib

    models = [getattr(importlib.import_module(module), name) for module, name in FIRM_WIDE]
    owner = await _owner(pg_session)
    before = [await pg_session.scalar(select(func.count()).select_from(model)) for model in models]
    await _install(pg_session, owner, tmp_path)
    after = [await pg_session.scalar(select(func.count()).select_from(model)) for model in models]
    assert dict(zip([m.__name__ for m in models], after, strict=True)) == dict(
        zip([m.__name__ for m in models], before, strict=True)
    )


async def test_two_users_each_open_a_complete_copy(pg_session, tmp_path):
    """Codes some modules keep unique firm-wide must not collide between copies."""
    first, second = await _owner(pg_session, role="editor"), await _owner(pg_session, role="editor")
    _, one = await _install(pg_session, first, tmp_path)
    _, two = await _install(pg_session, second, tmp_path)
    assert one.id != two.id
    assert one.metadata_["demo_showcase"]["skipped"] == []
    assert two.metadata_["demo_showcase"]["skipped"] == []
    again, _ = await _install(pg_session, first, tmp_path)
    assert again.already_installed and again.project_id == one.id


async def test_photos_roll_back_together_with_rows(pg_session, tmp_path):
    owner = await _owner(pg_session)
    with pytest.raises(RuntimeError, match="after install"):  # noqa: PT012 - exercise a transaction rollback
        async with pg_session.begin_nested():
            await _install(pg_session, owner, tmp_path)
            assert list(tmp_path.rglob("*.jpg"))
            raise RuntimeError("after install")
    assert not list(tmp_path.rglob("*.jpg"))
    assert not list(tmp_path.rglob("photos"))
    assert await pg_session.scalar(select(func.count()).select_from(ProjectPhoto)) == 0


async def test_a_failing_group_is_skipped_without_losing_the_rest(pg_session, tmp_path, monkeypatch):
    import app.core.bulgarian_demo_showcase as showcase

    async def broken(ctx):
        from app.modules.ncr.models import NCR

        ctx.add(NCR, ncr_number="DEMO-BROKEN", title="half written")
        await ctx.session.flush()

    groups = tuple((key, broken if key == "ncr" else seeder) for key, seeder in showcase.SHOWCASE)
    monkeypatch.setattr(showcase, "SHOWCASE", groups)
    owner = await _owner(pg_session)
    _, project = await _install(pg_session, owner, tmp_path)
    report = project.metadata_["demo_showcase"]
    assert report["skipped"] == ["ncr"]
    assert len(report["filled"]) == len(groups) - 1
    from app.modules.ncr.models import NCR

    assert await pg_session.scalar(select(func.count()).select_from(NCR).where(NCR.project_id == project.id)) == 0


async def test_every_filled_screen_reads_its_records_through_the_module_api(pg_session, tmp_path):
    import importlib

    from app.dependencies import get_current_user_payload, get_session

    owner = await _owner(pg_session, role="admin")
    _, project = await _install(pg_session, owner, tmp_path)
    app = FastAPI()
    for module in sorted({module for module, _ in ENDPOINTS}):
        router = importlib.import_module(f"app.modules.{module}.router").router
        app.include_router(router, prefix=f"/api/v1/{module.replace('_', '-')}")

    async def session_override():
        yield pg_session

    async def payload_override():
        return {"sub": str(owner.id), "role": "admin"}

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_current_user_payload] = payload_override
    pid = str(project.id)
    empty: list[str] = []
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        developments = (await client.get(f"/api/v1/property-dev/developments/?project_id={pid}")).json()
        dev = str(
            (developments.get("items", developments) if isinstance(developments, dict) else developments)[0]["id"]
        )
        for module, path in ENDPOINTS:
            url = path.replace("{pid}", pid).replace("{dev}", dev)
            if "{pid}" not in path and "{dev}" not in path:
                url += f"{'&' if '?' in url else '?'}project_id={pid}"
            response = await client.get(url)
            assert response.status_code == 200, f"{module} {url}: {response.status_code} {response.text[:300]}"
            if not _count(response.json()):
                empty.append(f"{module} {path}")
    assert empty == []


async def test_codes_stay_unique_per_copy(pg_session, tmp_path):
    from app.modules.bid_management.models import BidPackage
    from app.modules.contracts.models import Contract

    owner = await _owner(pg_session)
    _, project = await _install(pg_session, owner, tmp_path)
    tag = project.id.hex[:6].upper()
    codes = (await pg_session.scalars(select(Contract.code).where(Contract.project_id == project.id))).all()
    assert codes and all(code.endswith(tag) for code in codes)
    package = await pg_session.scalar(select(BidPackage.code).where(BidPackage.project_id == project.id))
    assert package.endswith(tag)
    assert uuid.UUID(str(project.id))


async def test_remove_sample_data_leaves_nothing_behind(pg_session, tmp_path):
    """The admin purge must clear every row the walkthrough wrote, children included."""
    from sqlalchemy import text

    from app.database import Base
    from app.modules.projects.service import ProjectService

    tables = [table.name for table in Base.metadata.sorted_tables]

    async def counts() -> dict[str, int]:
        out = {}
        for name in tables:
            out[name] = await pg_session.scalar(text(f'SELECT count(*) FROM "{name}"'))  # noqa: S608 - mapped table names
        return out

    owner = await _owner(pg_session)
    before = await counts()
    await _install(pg_session, owner, tmp_path)
    from app.config import get_settings

    assert await ProjectService(pg_session, get_settings()).purge_demo_projects() == 1
    after = await counts()
    # The purge records what it removed: an audit entry and a tombstone that
    # keeps the boot from reinstalling the demo. Everything else is gone.
    bookkeeping = {"oe_projects_demo_tombstone"}
    left = {
        name: after[name] - before[name]
        for name in tables
        if after[name] != before[name] and name not in bookkeeping and "audit" not in name and "activity" not in name
    }
    assert left == {}
