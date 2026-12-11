"""The complete Bulgarian walkthrough fills every module group it lists.

Each module group writes in its own savepoint and records itself as filled or
skipped, so the walkthrough still opens if one module's tables drift. These
tests hold the other side of that bargain: in the suite nothing may be
skipped, every group's rows are readable through the module's own API, nothing
is written to firm-wide registers, and two users can each open their own copy.
"""

from __future__ import annotations

import json
import struct
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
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
    ("takeoff", "/api/v1/takeoff/documents/"),
    ("takeoff", "/api/v1/takeoff/measurements/"),
    ("dwg_takeoff", "/api/v1/dwg-takeoff/drawings/"),
    ("bim_hub", "/api/v1/bim-hub/"),
    ("bim_hub", "/api/v1/bim-hub/quantity-maps/"),
    ("documents", "/api/v1/documents/"),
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


@pytest.fixture(autouse=True)
def _isolated_data_dir(monkeypatch, tmp_path):
    """Takeoff PDFs, DXF files and BIM blobs land in the test's tmp dir too."""
    from app.core.storage import reset_storage_backend_cache

    monkeypatch.setenv("OE_DATA_DIR", str(tmp_path / "data"))
    reset_storage_backend_cache()
    yield
    reset_storage_backend_cache()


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


async def test_photos_and_drawings_roll_back_together_with_rows(pg_session, tmp_path):
    from app.modules.bim_hub.models import BIMModel
    from app.modules.dwg_takeoff.models import DwgDrawing
    from app.modules.takeoff.models import TakeoffDocument

    owner = await _owner(pg_session)
    with pytest.raises(RuntimeError, match="after install"):  # noqa: PT012 - exercise a transaction rollback
        async with pg_session.begin_nested():
            await _install(pg_session, owner, tmp_path)
            assert list(tmp_path.rglob("*.jpg"))
            for pattern in (
                "*.pdf",
                "*.dxf",
                "*.ifc",
                "geometry.dae",
                "geometry.glb",
                "entities.json",
                "thumbnail.svg",
            ):
                assert list(tmp_path.rglob(pattern)), pattern
            raise RuntimeError("after install")
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]
    assert not list(tmp_path.rglob("photos"))
    for model in (ProjectPhoto, TakeoffDocument, DwgDrawing, BIMModel):
        assert await pg_session.scalar(select(func.count()).select_from(model)) == 0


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


# ══ Drawings, BIM model and quantity survey ═══════════════════════════════


async def _survey(session, project):
    """The quantity survey's lines, by section ordinal."""
    from app.modules.boq.models import BOQ, Position

    survey = await session.scalar(
        select(BOQ).where(BOQ.project_id == project.id, BOQ.name.like("%Количествена сметка%"))
    )
    rows = (await session.scalars(select(Position).where(Position.boq_id == survey.id))).all()
    lines = sorted((row for row in rows if row.unit), key=lambda row: row.sort_order)
    return survey, {
        section: [row for row in lines if row.ordinal.startswith(section + ".")] for section in ("01", "02", "03")
    }


async def test_the_priced_bill_stays_the_newest_one(pg_session, tmp_path):
    """Screens that open "the latest bill" must keep opening the priced КСС."""
    from app.modules.boq.models import BOQ
    from app.modules.boq.repository import _BILL_REGISTER_ORDER

    owner = await _owner(pg_session)
    _, project = await _install(pg_session, owner, tmp_path)
    bills = (
        await pg_session.scalars(select(BOQ).where(BOQ.project_id == project.id).order_by(*_BILL_REGISTER_ORDER))
    ).all()
    assert [bill.name for bill in bills] == [
        "ДЕМО — КСС за строителството",
        "ДЕМО — Количествена сметка от чертежи и BIM модел, блок А",
    ]
    survey = bills[1]
    from app.modules.boq.models import Position

    totals = (await pg_session.scalars(select(Position.total).where(Position.boq_id == survey.id))).all()
    assert {str(total) for total in totals} <= {"0", "0.00"}


async def test_the_three_files_are_one_plan(pg_session, tmp_path):
    """The PDF, the DXF and the IFC carry the same floor: counts and areas agree."""
    from app.core import bulgarian_demo_drawings as drawings
    from app.modules.bim_hub.models import BIMElement, BIMModel
    from app.modules.documents.models import Document
    from app.modules.dwg_takeoff.dxf_processor import parse_dxf
    from app.modules.dwg_takeoff.models import DwgDrawing
    from app.modules.takeoff.models import TakeoffDocument

    owner = await _owner(pg_session)
    _, project = await _install(pg_session, owner, tmp_path)

    takeoff = await pg_session.scalar(select(TakeoffDocument).where(TakeoffDocument.project_id == project.id))
    assert Path(takeoff.file_path).read_bytes()[:5] == b"%PDF-"
    assert "Блок А" in (takeoff.extracted_text or "")

    drawing = await pg_session.scalar(select(DwgDrawing).where(DwgDrawing.project_id == project.id))
    parsed = parse_dxf(drawing.file_path)
    assert parsed["units"] == "mm"
    inserts = [e for e in parsed["entities"] if e["entity_type"] == "INSERT" and "block" not in e]
    windows = [e for e in inserts if e["layer"] == "А-ПРОЗОРЦИ"]
    doors = [e for e in inserts if e["layer"] == "А-ВРАТИ"]

    model = await pg_session.scalar(select(BIMModel).where(BIMModel.project_id == project.id))
    elements = (await pg_session.scalars(select(BIMElement).where(BIMElement.model_id == model.id))).all()
    per_floor = [e for e in elements if e.storey == "Етаж 3"]
    assert model.element_count == len(elements) and model.storey_count == 7
    assert len(windows) == sum(e.element_type == "IfcWindow" for e in per_floor) == 18
    assert len(doors) == sum(e.element_type == "IfcDoor" for e in per_floor) == 12

    from app.core.storage import get_storage_backend
    from app.modules.bim_hub import file_storage

    backend = get_storage_backend()
    found = await file_storage.find_geometry_key(project.id, model.id)
    assert found == (model.canonical_file_path, ".glb")
    glb = await backend.get(found[0])
    assert glb[:4] == b"glTF"
    (length,) = struct.unpack("<I", glb[12:16])
    gltf = json.loads(glb[20 : 20 + length])
    assert sorted(node["name"] for node in gltf["nodes"]) == sorted(e.mesh_ref for e in elements)
    dae = (await backend.get(file_storage.geometry_key(project.id, model.id, ".dae"))).decode("utf-8")
    assert all(f'name="{e.mesh_ref}"' in dae for e in elements)
    ifc = (await backend.get(file_storage.original_cad_key(project.id, model.id, ".ifc"))).decode("utf-8")
    assert ifc.startswith("ISO-10303-21;") and "FILE_SCHEMA(('IFC2X3'));" in ifc
    assert ifc.count("IFCWINDOW(") == 108 and ifc.count("IFCRELVOIDSELEMENT(") == 180

    documents = (
        await pg_session.scalars(
            select(Document).where(Document.project_id == project.id, Document.category == "drawing")
        )
    ).all()
    assert sorted(d.name for d in documents) == sorted((drawings.PDF_NAME, drawings.DXF_NAME, drawings.IFC_NAME))
    for document in documents:
        assert Path(document.file_path).stat().st_size == document.file_size


async def test_every_survey_line_leads_back_to_its_source(pg_session, tmp_path):
    from app.modules.bim_hub.models import BIMElement, BIMQuantityMap, BOQElementLink
    from app.modules.bim_hub.service import BIMHubService
    from app.modules.dwg_takeoff.models import DwgAnnotation
    from app.modules.takeoff.models import TakeoffMeasurement

    owner = await _owner(pg_session)
    _, project = await _install(pg_session, owner, tmp_path)
    survey, sections = await _survey(pg_session, project)
    assert [len(sections[s]) for s in ("01", "02", "03")] == [8, 5, 9]

    # PDF takeoff: one measurement per line, linked both ways.
    for line in sections["01"]:
        assert line.source == "takeoff"
        measurement = await pg_session.get(TakeoffMeasurement, uuid.UUID(line.metadata_["pdf_measurement_id"]))
        assert measurement.linked_boq_position_id == str(line.id)
        assert measurement.metadata_["linked_boq_id"] == str(survey.id)
        value = measurement.volume if measurement.volume is not None else measurement.measurement_value
        assert Decimal(line.quantity) == Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)
    by_text = {line.description: Decimal(line.quantity) for line in sections["01"]}
    # The sheet labels each room with its area; the measured line agrees with it.
    from app.modules.takeoff.models import TakeoffDocument

    sheet = await pg_session.scalar(
        select(TakeoffDocument.extracted_text).where(TakeoffDocument.project_id == project.id)
    )
    for line in sections["01"][:5]:
        assert f"{Decimal(line.quantity):.2f}".replace(".", ",") + " м²" in sheet, line.description
    assert by_text["Ламиниран паркет — ап. 1 (типов етаж)"] == Decimal("86.74")
    assert by_text["Ламиниран паркет — ап. 4 (типов етаж)"] == Decimal("98.35")
    assert by_text["Фасадна топлоизолация EPS 10 cm — брутна площ на етажа"] == Decimal("257.40")
    assert by_text["PVC прозорци с троен стъклопакет — доставка и монтаж"] == 18

    # DWG takeoff: the line names its annotation; counts link every marker.
    for line in sections["02"]:
        annotation = await pg_session.get(DwgAnnotation, uuid.UUID(line.metadata_["dwg_annotation_id"]))
        assert annotation.linked_boq_position_id == str(line.id)
        markers = (
            await pg_session.scalars(select(DwgAnnotation).where(DwgAnnotation.linked_boq_position_id == str(line.id)))
        ).all()
        if annotation.annotation_type == "count":
            assert len(markers) == Decimal(line.quantity)
        else:
            factor = Decimal("0.000001") if annotation.annotation_type == "area" else Decimal("0.001")
            assert Decimal(line.quantity) == (annotation.measurement_value * factor).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            )
    dwg = {line.description: Decimal(line.quantity) for line in sections["02"]}
    assert dwg["Хидроизолация на плосък покрив — площ по външния контур"] == Decimal("434.60")
    assert dwg["Стоманобетонен пояс по външните стени — дължина по оста, типов етаж"] == Decimal("84.60")
    assert dwg["Алуминиеви подпрозоречни поли — по брой прозорци"] == 18
    assert dwg["Интериорни врати 80/205 — доставка и монтаж"] == 7

    # BIM: element links, the rule that selects them, and the quantity the
    # hub's own sync computes from the links for the line's (Cyrillic) unit.
    service = BIMHubService(pg_session)
    for line in sections["03"]:
        links = (
            await pg_session.scalars(select(BOQElementLink).where(BOQElementLink.boq_position_id == line.id))
        ).all()
        assert sorted(str(link.bim_element_id) for link in links) == sorted(line.cad_element_ids)
        assert line.cad_model_id is not None
        rule = await pg_session.get(BIMQuantityMap, uuid.UUID(line.metadata_["quantity_map_rule_id"]))
        assert rule.boq_target == {"position_id": str(line.id)}
        for link in links:
            element = await pg_session.get(BIMElement, link.bim_element_id)
            assert BIMHubService._rule_matches_element(rule, element), (rule.name, element.name)
        expected = Decimal(line.quantity)
        line.quantity = "0"
        await service._sync_boq_quantity_from_links(line.id)
        assert Decimal(line.quantity) == expected, line.description
    bim = {line.description: Decimal(line.quantity) for line in sections["03"]}
    assert (
        bim["PVC прозорци с троен стъклопакет — всички етажи"]
        == 108
        == 6 * dwg["Алуминиеви подпрозоречни поли — по брой прозорци"]
    )
    assert bim["Бетон C25/30 за плочи — 6 етажни плочи и покривна плоча"] == Decimal("630.17")
    assert bim["Стоманобетонни стени на ядрото C25/30, 25 cm"] == Decimal("59.22")
