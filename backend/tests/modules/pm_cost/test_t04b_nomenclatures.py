"""Acceptance tests for T04b: Nomenclatures (activity catalogue and area kinds).

Covers every requirement in ``docs/pm-control/tasks/T04b-nomenclatures-screen.md``:
1. Fresh deployment shows the 8 default area kinds idempotently (seeded at
   startup and lazily on first read when the table is empty, without
   resurrecting admin-deactivated rows).
2. Pasting 50 synthetic codes across 3 levels (including out-of-order children)
   builds the exact 3-level tree; duplicate codes, clashes with active codes,
   unknown parents, cycles, and malformed columns are held for correction and
   never silently dropped.
3. Renaming an activity preserves its permanent ID and existing
   ``pm_budget_line`` rows display the updated code and name.
4. Moving an activity under another parent and reordering siblings persist;
   moving under a descendant is rejected.
5. Splitting an activity deactivates it, records ``replaced_by``, and leaves
   existing ``pm_budget_line`` / ``pm_estimate`` records untouched; hard-deleting
   referenced catalogue entries is refused.
6. Non-admin users may read both catalogues (200) and receive 403 on every
   write endpoint; unauthenticated callers receive 401.
7. Zero ``finance`` rows or journal entries are created (hard rule R2).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update

from app.modules.finance.invoice_capture_models import CapturedInvoice
from app.modules.finance.models import (
    EVMSnapshot,
    LedgerEntry,
)
from app.modules.finance.models import (
    Invoice as FinanceInvoice,
)
from app.modules.finance.models import (
    InvoiceLineItem as FinanceInvoiceLineItem,
)
from app.modules.finance.models import (
    Payment as FinancePayment,
)
from app.modules.finance.models import (
    ProjectBudget as FinanceProjectBudget,
)
from app.modules.pm_cost import on_startup as pm_cost_on_startup
from app.modules.pm_cost.models import (
    DEFAULT_AREA_KINDS,
    PMAreaKind,
    PMBudgetLine,
    PMEstimate,
    PMProjectArea,
)
from app.modules.pm_cost.repository import ActivityRepository, AreaKindRepository
from app.modules.projects.models import Project
from app.modules.users.models import User


@pytest_asyncio.fixture(scope="module")
async def app_instance():
    """Boot the FastAPI app once per module against PostgreSQL."""
    from app.config import get_settings

    get_settings.cache_clear()

    from app.main import create_app

    fastapi_app = create_app()
    async with fastapi_app.router.lifespan_context(fastapi_app):
        from app.database import Base, engine

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        yield fastapi_app


@pytest_asyncio.fixture(scope="module")
async def client(app_instance):
    transport = ASGITransport(app=app_instance)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def _register_login(client: AsyncClient, tag: str, *, role: str) -> tuple[str, dict[str, str]]:
    from app.database import async_session_factory

    email = f"t04b-{tag}-{uuid.uuid4().hex[:8]}@t04b-nomenclatures.io"
    password = f"T04bPass{uuid.uuid4().hex[:6]}9!"
    reg = await client.post(
        "/api/v1/users/auth/register",
        json={"email": email, "password": password, "full_name": f"T04b {tag}"},
    )
    assert reg.status_code in (200, 201), reg.text
    async with async_session_factory() as s:
        await s.execute(update(User).where(User.email == email.lower()).values(is_active=True, role=role))
        await s.commit()
    login = await client.post("/api/v1/users/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return reg.json()["id"], {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _finance_table_counts() -> dict[str, int]:
    from app.database import async_session_factory

    tables = {
        "ledger_entries": LedgerEntry,
        "finance_invoices": FinanceInvoice,
        "finance_invoice_lines": FinanceInvoiceLineItem,
        "finance_payments": FinancePayment,
        "finance_budgets": FinanceProjectBudget,
        "evm_snapshots": EVMSnapshot,
        "captured_invoices": CapturedInvoice,
    }
    counts: dict[str, int] = {}
    async with async_session_factory() as session:
        for name, model in tables.items():
            counts[name] = int((await session.execute(select(func.count()).select_from(model))).scalar_one())
    return counts


# ── 1. Default area kinds seeding ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_default_area_kinds_seeded_on_startup_and_lazy_read_idempotently(client: AsyncClient):
    """A fresh deployment shows the 8 default area kinds idempotently."""
    from app.database import async_session_factory

    _, reader_headers = await _register_login(client, "ak-reader", role="viewer")
    expected_codes = [str(spec["code"]) for spec in DEFAULT_AREA_KINDS]

    # Immediately after boot, the 8 defaults are present.
    res = await client.get("/api/v1/pm-cost/area-kinds/", headers=reader_headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] >= len(DEFAULT_AREA_KINDS)
    returned_codes = {item["code"] for item in body["items"]}
    assert set(expected_codes).issubset(returned_codes)

    # Simulate a completely empty pm_area_kind table (fresh DB before first boot).
    async with async_session_factory() as session:
        await session.execute(delete(PMProjectArea))
        await session.execute(delete(PMAreaKind))
        await session.commit()

    # Path 1: on_startup seeds the 8 defaults and stays idempotent on repeat calls.
    await pm_cost_on_startup()
    await pm_cost_on_startup()
    async with async_session_factory() as session:
        rows = (await session.execute(select(PMAreaKind).order_by(PMAreaKind.sort_order))).scalars().all()
        assert len(rows) == 8
        assert [r.code for r in rows] == expected_codes

    # Path 2: empty table + lazy GET seeds the 8 defaults idempotently.
    async with async_session_factory() as session:
        await session.execute(delete(PMAreaKind))
        await session.commit()

    lazy_1 = await client.get("/api/v1/pm-cost/area-kinds/", headers=reader_headers)
    assert lazy_1.status_code == 200, lazy_1.text
    assert lazy_1.json()["total"] == 8
    assert [item["code"] for item in lazy_1.json()["items"]] == expected_codes

    lazy_2 = await client.get("/api/v1/pm-cost/area-kinds/", headers=reader_headers)
    assert lazy_2.status_code == 200
    assert lazy_2.json()["total"] == 8

    # Negative control: if an admin deactivates all rows, reads do NOT resurrect them.
    async with async_session_factory() as session:
        await session.execute(update(PMAreaKind).values(is_active=False))
        await session.commit()

    active_res = await client.get("/api/v1/pm-cost/area-kinds/?active_only=true", headers=reader_headers)
    assert active_res.status_code == 200
    assert active_res.json()["total"] == 0
    all_res = await client.get("/api/v1/pm-cost/area-kinds/?active_only=false", headers=reader_headers)
    assert all_res.status_code == 200
    assert all_res.json()["total"] == 8

    # Restore defaults active for downstream tests.
    async with async_session_factory() as session:
        await session.execute(update(PMAreaKind).values(is_active=True))
        await session.commit()


# ── 2. 50-code 3-level synthetic paste & error holding ───────────────────────


@pytest.mark.asyncio
async def test_paste_50_synthetic_codes_three_levels_creates_tree(client: AsyncClient):
    """Pasting 50 synthetic codes across 3 levels creates the exact 3-level tree."""
    _, admin_headers = await _register_login(client, "paste-50-admin", role="admin")
    prefix = f"SYN{uuid.uuid4().hex[:4].upper()}"

    # Generate 50 synthetic codes across 3 levels:
    # 5 roots + (5 * 3 = 15) level-2 + (15 * 2 = 30) level-3 = 50 total.
    expected_parent: dict[str, str | None] = {}
    lines: list[str] = ["Code\tName\tParent"]  # Header row to also exercise has_header=True
    level1_rows: list[str] = []
    level2_rows: list[str] = []
    level3_rows: list[str] = []

    for r in range(1, 6):
        c1 = f"{prefix}-{r:02d}"
        expected_parent[c1] = None
        level1_rows.append(f"{c1}\tSynthetic Group {r}")
        for m in range(1, 4):
            c2 = f"{c1}.{m:02d}"
            expected_parent[c2] = c1
            level2_rows.append(f"{c2}\tSynthetic Subgroup {r}.{m}\t{c1}")
            for leaf in range(1, 3):
                c3 = f"{c2}.{leaf:02d}"
                expected_parent[c3] = c2
                level3_rows.append(f"{c3}\tSynthetic Item {r}.{m}.{leaf}\t{c2}")

    assert len(expected_parent) == 50

    # Deliberately place level-3 rows BEFORE level-2 and level-1 to verify
    # topological creation regardless of paste order.
    lines.extend(level3_rows[:10])
    lines.extend(level1_rows)
    lines.extend(level2_rows)
    lines.extend(level3_rows[10:])
    tsv = "\n".join(lines)

    preview_res = await client.post(
        "/api/v1/pm-cost/activities/paste/preview",
        json={"text": tsv, "has_header": True},
        headers=admin_headers,
    )
    assert preview_res.status_code == 200, preview_res.text
    preview = preview_res.json()
    assert preview["total_rows"] == 50
    assert preview["valid_count"] == 50
    assert preview["error_count"] == 0
    assert preview["can_commit"] is True

    depth_counts = {0: 0, 1: 0, 2: 0}
    for row in preview["rows"]:
        assert row["valid"] is True
        depth_counts[row["depth"]] = depth_counts.get(row["depth"], 0) + 1
    assert depth_counts == {0: 5, 1: 15, 2: 30}

    commit_res = await client.post(
        "/api/v1/pm-cost/activities/paste/commit",
        json={"text": tsv, "has_header": True},
        headers=admin_headers,
    )
    assert commit_res.status_code == 201, commit_res.text
    committed = commit_res.json()
    assert committed["total"] == 50

    # Verify the persisted tree matches all 50 parent links.
    list_res = await client.get("/api/v1/pm-cost/activities/", headers=admin_headers)
    assert list_res.status_code == 200
    by_code = {a["code"]: a for a in list_res.json()["items"] if a["code"].startswith(prefix)}
    by_id = {a["id"]: a for a in by_code.values()}
    assert len(by_code) == 50

    for code, exp_parent_code in expected_parent.items():
        node = by_code[code]
        if exp_parent_code is None:
            assert node["parent_id"] is None
        else:
            assert node["parent_id"] is not None
            assert by_id[node["parent_id"]]["code"] == exp_parent_code


@pytest.mark.asyncio
async def test_paste_holds_duplicates_clashes_unknown_parents_and_cycles_without_dropping(
    client: AsyncClient,
):
    """Invalid, duplicate, clashing, unknown-parent and cyclic rows are held, never dropped."""
    _, admin_headers = await _register_login(client, "paste-err-admin", role="admin")
    prefix = f"ERR{uuid.uuid4().hex[:4].upper()}"

    # Seed one active code (must clash) and one inactive code (must be allowed).
    active_saved = f"{prefix}-ACTIVE"
    inactive_saved = f"{prefix}-OLD"
    r1 = await client.post(
        "/api/v1/pm-cost/activities/",
        json={"code": active_saved, "name": "Existing Active"},
        headers=admin_headers,
    )
    assert r1.status_code == 201
    r2 = await client.post(
        "/api/v1/pm-cost/activities/",
        json={"code": inactive_saved, "name": "Existing Inactive", "is_active": False},
        headers=admin_headers,
    )
    assert r2.status_code == 201

    tsv = "\n".join(
        [
            f"{prefix}-ROOT\tValid Root",
            f"{prefix}-DUP\tFirst Duplicate\t{prefix}-ROOT",
            f"{prefix}-DUP\tSecond Duplicate\t{prefix}-ROOT",
            f"{active_saved}\tClashes With Active",
            f"{inactive_saved}\tReuses Inactive Code",
            f"{prefix}-ORPHAN\tMissing Parent\t{prefix}-NO-SUCH-PARENT",
            f"{prefix}-CYC-A\tCycle A\t{prefix}-CYC-B",
            f"{prefix}-CYC-B\tCycle B\t{prefix}-CYC-A",
            f"{prefix}-BADCOLS",
        ]
    )

    preview_res = await client.post(
        "/api/v1/pm-cost/activities/paste/preview",
        json={"text": tsv},
        headers=admin_headers,
    )
    assert preview_res.status_code == 200, preview_res.text
    preview = preview_res.json()

    # All 9 rows are returned; none are dropped.
    assert preview["total_rows"] == 9
    assert len(preview["rows"]) == 9
    assert preview["can_commit"] is False
    assert preview["valid_count"] == 2  # ROOT and Reuses Inactive Code
    assert preview["error_count"] == 7

    by_row = {row["row_index"]: row for row in preview["rows"]}
    assert by_row[1]["valid"] is True
    assert "duplicate_in_paste" in {i["kind"] for i in by_row[2]["issues"]}
    assert "duplicate_in_paste" in {i["kind"] for i in by_row[3]["issues"]}
    assert "exists_active" in {i["kind"] for i in by_row[4]["issues"]}
    assert by_row[5]["valid"] is True  # Inactive saved code does NOT block a new active code
    assert "unknown_parent" in {i["kind"] for i in by_row[6]["issues"]}
    assert "parent_cycle" in {i["kind"] for i in by_row[7]["issues"]}
    assert "parent_cycle" in {i["kind"] for i in by_row[8]["issues"]}
    assert "invalid_columns" in {i["kind"] for i in by_row[9]["issues"]}

    # Attempting to commit the invalid batch fails with 422 and writes zero rows.
    bad_commit = await client.post(
        "/api/v1/pm-cost/activities/paste/commit",
        json={"text": tsv},
        headers=admin_headers,
    )
    assert bad_commit.status_code == 422

    after_fail = await client.get("/api/v1/pm-cost/activities/", headers=admin_headers)
    saved_codes = {a["code"] for a in after_fail.json()["items"]}
    assert f"{prefix}-ROOT" not in saved_codes

    # Correct the held rows inline and re-submit structured rows for preview & commit.
    fixed_rows = [
        {"row_index": 1, "code": f"{prefix}-ROOT", "name": "Valid Root", "parent_code": None},
        {"row_index": 2, "code": f"{prefix}-DUP1", "name": "First Fixed", "parent_code": f"{prefix}-ROOT"},
        {"row_index": 3, "code": f"{prefix}-DUP2", "name": "Second Fixed", "parent_code": f"{prefix}-ROOT"},
        {"row_index": 4, "code": f"{prefix}-NEW", "name": "Renamed From Clash", "parent_code": None},
        {"row_index": 5, "code": inactive_saved, "name": "Reuses Inactive Code", "parent_code": None},
        {"row_index": 6, "code": f"{prefix}-ORPHAN", "name": "Fixed Parent", "parent_code": f"{prefix}-ROOT"},
        {"row_index": 7, "code": f"{prefix}-CYC-A", "name": "Cycle A Fixed", "parent_code": f"{prefix}-ROOT"},
        {"row_index": 8, "code": f"{prefix}-CYC-B", "name": "Cycle B Fixed", "parent_code": f"{prefix}-CYC-A"},
        {"row_index": 9, "code": f"{prefix}-BADCOLS", "name": "Fixed Missing Name", "parent_code": None},
    ]

    recheck = await client.post(
        "/api/v1/pm-cost/activities/paste/preview",
        json={"rows": fixed_rows},
        headers=admin_headers,
    )
    assert recheck.status_code == 200, recheck.text
    assert recheck.json()["can_commit"] is True
    assert recheck.json()["valid_count"] == 9

    good_commit = await client.post(
        "/api/v1/pm-cost/activities/paste/commit",
        json={"rows": fixed_rows},
        headers=admin_headers,
    )
    assert good_commit.status_code == 201, good_commit.text
    assert good_commit.json()["total"] == 9


# ── 3. Rename preserves ID and budget line shows new name ────────────────────


@pytest.mark.asyncio
async def test_rename_keeps_id_and_budget_line_shows_new_name(client: AsyncClient):
    """Renaming an activity keeps its ID and existing budget lines show the new name."""
    from app.database import async_session_factory

    admin_id, admin_headers = await _register_login(client, "rename-admin", role="admin")
    prefix = f"REN{uuid.uuid4().hex[:4].upper()}"

    # Create activity.
    act_res = await client.post(
        "/api/v1/pm-cost/activities/",
        json={"code": f"{prefix}-01", "name": "Original Masonry Name"},
        headers=admin_headers,
    )
    assert act_res.status_code == 201, act_res.text
    act = act_res.json()
    original_id = act["id"]

    # Create a project + draft budget version + pm_budget_line pointing at original_id.
    async with async_session_factory() as session:
        project = Project(
            name=f"T04b Rename Project {prefix}",
            owner_id=uuid.UUID(admin_id),
            currency="EUR",
            region="BG",
        )
        session.add(project)
        await session.commit()
        project_id = str(project.id)

    bv_res = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/",
        json={"kind": "preliminary", "name": "V1"},
        headers=admin_headers,
    )
    assert bv_res.status_code == 201, bv_res.text
    version_id = bv_res.json()["id"]

    line_res = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{version_id}/lines/",
        json={
            "activity_id": original_id,
            "basis_type": "quantity",
            "basis_quantity": "120.00",
            "basis_unit": "m2",
            "rate": "45.00",
            "rate_source_type": "manual",
        },
        headers=admin_headers,
    )
    assert line_res.status_code == 201, line_res.text
    line_id = line_res.json()["id"]

    # Control before rename: budget line shows original code and name.
    before_lines = await client.get(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{version_id}/lines/",
        headers=admin_headers,
    )
    assert before_lines.status_code == 200
    before_item = next(item for item in before_lines.json()["items"] if item["id"] == line_id)
    assert before_item["activity_id"] == original_id
    assert before_item["activity_code"] == f"{prefix}-01"
    assert before_item["activity_name"] == "Original Masonry Name"

    # Rename and re-code in place.
    rename_res = await client.patch(
        f"/api/v1/pm-cost/activities/{original_id}",
        json={"code": f"{prefix}-01R", "name": "Updated Masonry & Partitions"},
        headers=admin_headers,
    )
    assert rename_res.status_code == 200, rename_res.text
    renamed = rename_res.json()
    assert renamed["id"] == original_id
    assert renamed["code"] == f"{prefix}-01R"
    assert renamed["name"] == "Updated Masonry & Partitions"

    # After rename: the SAME budget line points at the SAME activity_id and displays the NEW name!
    after_lines = await client.get(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{version_id}/lines/",
        headers=admin_headers,
    )
    assert after_lines.status_code == 200
    after_item = next(item for item in after_lines.json()["items"] if item["id"] == line_id)
    assert after_item["activity_id"] == original_id
    assert after_item["activity_code"] == f"{prefix}-01R"
    assert after_item["activity_name"] == "Updated Masonry & Partitions"


# ── 4. Reorder and move under another parent ─────────────────────────────────


@pytest.mark.asyncio
async def test_reorder_and_move_activity_under_another_parent(client: AsyncClient):
    """Activities can be reordered among siblings and moved under another parent; cycles refused."""
    _, admin_headers = await _register_login(client, "move-admin", role="admin")
    prefix = f"MOV{uuid.uuid4().hex[:4].upper()}"

    a1 = (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-A", "name": "Root A", "sort_order": 0},
            headers=admin_headers,
        )
    ).json()
    a2 = (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-B", "name": "Root B", "sort_order": 1},
            headers=admin_headers,
        )
    ).json()
    child = (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-A1", "name": "Child of A", "parent_id": a1["id"]},
            headers=admin_headers,
        )
    ).json()
    grandchild = (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-A1a", "name": "Grandchild", "parent_id": child["id"]},
            headers=admin_headers,
        )
    ).json()

    # Reorder roots: B before A.
    reord = await client.post(
        "/api/v1/pm-cost/activities/reorder",
        json={"ordered_ids": [a2["id"], a1["id"]]},
        headers=admin_headers,
    )
    assert reord.status_code == 200, reord.text
    order_map = {item["id"]: item["sort_order"] for item in reord.json()["items"]}
    assert order_map[a2["id"]] < order_map[a1["id"]]

    # Move child under Root B.
    moved = await client.patch(
        f"/api/v1/pm-cost/activities/{child['id']}",
        json={"parent_id": a2["id"], "update_parent": True},
        headers=admin_headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["parent_id"] == a2["id"]

    # Negative control: moving child under its own grandchild must fail with 422.
    cyc = await client.patch(
        f"/api/v1/pm-cost/activities/{child['id']}",
        json={"parent_id": grandchild["id"], "update_parent": True},
        headers=admin_headers,
    )
    assert cyc.status_code == 422

    # Move child back to top level (parent_id=None).
    to_root = await client.patch(
        f"/api/v1/pm-cost/activities/{child['id']}",
        json={"parent_id": None, "update_parent": True},
        headers=admin_headers,
    )
    assert to_root.status_code == 200
    assert to_root.json()["parent_id"] is None


# ── 5. Split records replaced_by and leaves existing records untouched ───────


@pytest.mark.asyncio
async def test_split_records_replaced_by_and_leaves_existing_records_untouched(client: AsyncClient):
    """Splitting records replaced_by, deactivates source, and leaves existing records intact."""
    from app.database import async_session_factory

    admin_id, admin_headers = await _register_login(client, "split-admin", role="admin")
    prefix = f"SPL{uuid.uuid4().hex[:4].upper()}"

    source = (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-MEP", "name": "Combined MEP"},
            headers=admin_headers,
        )
    ).json()

    async with async_session_factory() as session:
        project = Project(
            name=f"T04b Split Project {prefix}",
            owner_id=uuid.UUID(admin_id),
            currency="EUR",
            region="BG",
        )
        session.add(project)
        await session.flush()

        estimate = PMEstimate(
            project_id=project.id,
            activity_id=uuid.UUID(source["id"]),
            amount=Decimal("25000.00"),
            note="Pre-split estimate",
        )
        session.add(estimate)
        await session.commit()
        project_id = str(project.id)
        estimate_id = estimate.id

    bv = (
        await client.post(
            f"/api/v1/pm-cost/projects/{project_id}/budget-versions/",
            json={"kind": "original", "name": "Original"},
            headers=admin_headers,
        )
    ).json()
    line = (
        await client.post(
            f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{bv['id']}/lines/",
            json={
                "activity_id": source["id"],
                "basis_type": "quantity",
                "basis_quantity": "10.00",
                "basis_unit": "lot",
                "rate": "1000.00",
                "rate_source_type": "manual",
            },
            headers=admin_headers,
        )
    ).json()

    # Hard-delete guard: cannot hard-delete an activity referenced by records.
    async with async_session_factory() as session:
        repo = ActivityRepository(session)
        with pytest.raises(ValueError, match="Cannot hard-delete"):
            await repo.delete(uuid.UUID(source["id"]))

    # Split into 2 replacements.
    split_res = await client.post(
        f"/api/v1/pm-cost/activities/{source['id']}/split",
        json={
            "targets": [
                {"code": f"{prefix}-EL", "name": "Electrical"},
                {"code": f"{prefix}-PL", "name": "Plumbing"},
            ]
        },
        headers=admin_headers,
    )
    assert split_res.status_code == 200, split_res.text
    split_body = split_res.json()
    replaced = split_body["replaced"]
    created = split_body["created"]
    assert replaced["id"] == source["id"]
    assert replaced["is_active"] is False
    assert len(created) == 2
    assert replaced["replaced_by"] == [created[0]["id"], created[1]["id"]]
    assert all(item["is_active"] is True for item in created)

    # Existing pm_budget_line and pm_estimate still point untouched at the original ID.
    async with async_session_factory() as session:
        db_line = await session.get(PMBudgetLine, uuid.UUID(line["id"]))
        db_est = await session.get(PMEstimate, estimate_id)
        assert db_line is not None and str(db_line.activity_id) == source["id"]
        assert db_est is not None and str(db_est.activity_id) == source["id"]

    # Negative control: splitting the already-inactive source fails with 422.
    resplit = await client.post(
        f"/api/v1/pm-cost/activities/{source['id']}/split",
        json={
            "targets": [
                {"code": f"{prefix}-X1", "name": "X1"},
                {"code": f"{prefix}-X2", "name": "X2"},
            ]
        },
        headers=admin_headers,
    )
    assert resplit.status_code == 422


# ── 6. Area kinds CRUD, reorder, deactivate, hard-delete guard ───────────────


@pytest.mark.asyncio
async def test_area_kinds_crud_reorder_deactivate_and_delete_guard(client: AsyncClient):
    """Admin can create, rename, reorder, and deactivate area kinds; referenced kinds cannot hard-delete."""
    from app.database import async_session_factory

    admin_id, admin_headers = await _register_login(client, "ak-crud-admin", role="admin")
    prefix = f"ak_{uuid.uuid4().hex[:5]}"

    k1 = await client.post(
        "/api/v1/pm-cost/area-kinds/",
        json={"code": f"{prefix}_1", "name": "Синтетична площ 1", "name_en": "Synthetic Area 1"},
        headers=admin_headers,
    )
    assert k1.status_code == 201, k1.text
    k2 = await client.post(
        "/api/v1/pm-cost/area-kinds/",
        json={"code": f"{prefix}_2", "name": "Синтетична площ 2", "name_en": "Synthetic Area 2"},
        headers=admin_headers,
    )
    assert k2.status_code == 201, k2.text
    id1, id2 = k1.json()["id"], k2.json()["id"]

    # Duplicate code rejected with 409.
    dup = await client.post(
        "/api/v1/pm-cost/area-kinds/",
        json={"code": f"{prefix}_1", "name": "Duplicate"},
        headers=admin_headers,
    )
    assert dup.status_code == 409

    # Rename k1.
    upd = await client.patch(
        f"/api/v1/pm-cost/area-kinds/{id1}",
        json={"name": "Обновена площ 1", "is_default_rzp": True},
        headers=admin_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Обновена площ 1"
    assert upd.json()["is_default_rzp"] is True

    # Reorder: k2 before k1.
    reord = await client.post(
        "/api/v1/pm-cost/area-kinds/reorder",
        json={"ordered_ids": [id2, id1]},
        headers=admin_headers,
    )
    assert reord.status_code == 200
    orders = {item["id"]: item["sort_order"] for item in reord.json()["items"]}
    assert orders[id2] < orders[id1]

    # Attach k1 to a project area -> hard-delete must be refused.
    async with async_session_factory() as session:
        proj = Project(
            name=f"Area Guard {prefix}",
            owner_id=uuid.UUID(admin_id),
            currency="EUR",
            region="BG",
        )
        session.add(proj)
        await session.flush()
        session.add(
            PMProjectArea(
                project_id=proj.id,
                area_kind_id=uuid.UUID(id1),
                label="Main",
                area_m2=Decimal("500.00"),
            )
        )
        await session.commit()

    async with async_session_factory() as session:
        repo = AreaKindRepository(session)
        with pytest.raises(ValueError, match="Cannot hard-delete"):
            await repo.delete(uuid.UUID(id1))

    # Deactivate k1 -> hidden from active_only=true, present in active_only=false.
    deact = await client.patch(
        f"/api/v1/pm-cost/area-kinds/{id1}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    active_ids = {
        i["id"]
        for i in (await client.get("/api/v1/pm-cost/area-kinds/?active_only=true", headers=admin_headers)).json()[
            "items"
        ]
    }
    all_ids = {
        i["id"]
        for i in (await client.get("/api/v1/pm-cost/area-kinds/?active_only=false", headers=admin_headers)).json()[
            "items"
        ]
    }
    assert id1 not in active_ids
    assert id1 in all_ids


# ── 7. Permissions: non-admin reads allowed, 403 on every write ──────────────


@pytest.mark.asyncio
async def test_permissions_non_admin_read_allowed_and_403_on_every_write(client: AsyncClient):
    """Every signed-in user can read; non-admins receive 403 on every catalogue write."""
    _, admin_headers = await _register_login(client, "perm-admin", role="admin")
    _, editor_headers = await _register_login(client, "perm-editor", role="editor")
    _, viewer_headers = await _register_login(client, "perm-viewer", role="viewer")

    prefix = f"PRM{uuid.uuid4().hex[:4].upper()}"
    act = (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-1", "name": "Perm Activity"},
            headers=admin_headers,
        )
    ).json()
    ak = (
        await client.post(
            "/api/v1/pm-cost/area-kinds/",
            json={"code": f"prm_{prefix.lower()}", "name": "Perm Area Kind"},
            headers=admin_headers,
        )
    ).json()

    # Unauthenticated callers get 401 on reads and writes.
    assert (await client.get("/api/v1/pm-cost/activities/")).status_code == 401
    assert (await client.get("/api/v1/pm-cost/area-kinds/")).status_code == 401
    assert (
        await client.post(
            "/api/v1/pm-cost/activities/",
            json={"code": f"{prefix}-NOAUTH", "name": "No Auth"},
        )
    ).status_code == 401

    # Positive control: both editor and viewer can read both catalogues.
    for hdrs in (editor_headers, viewer_headers):
        assert (await client.get("/api/v1/pm-cost/activities/", headers=hdrs)).status_code == 200
        assert (await client.get("/api/v1/pm-cost/area-kinds/", headers=hdrs)).status_code == 200

    # Negative control: non-admin receives 403 on EVERY catalogue write endpoint.
    write_calls = [
        ("POST", "/api/v1/pm-cost/activities/", {"code": f"{prefix}-E1", "name": "Blocked"}),
        ("PATCH", f"/api/v1/pm-cost/activities/{act['id']}", {"name": "Blocked Rename"}),
        (
            "POST",
            f"/api/v1/pm-cost/activities/{act['id']}/split",
            {"targets": [{"code": f"{prefix}-S1", "name": "S1"}, {"code": f"{prefix}-S2", "name": "S2"}]},
        ),
        ("POST", "/api/v1/pm-cost/activities/reorder", {"ordered_ids": [act["id"]]}),
        ("POST", "/api/v1/pm-cost/activities/paste/preview", {"text": f"{prefix}-P1\tPasted"}),
        ("POST", "/api/v1/pm-cost/activities/paste/commit", {"text": f"{prefix}-P1\tPasted"}),
        ("POST", "/api/v1/pm-cost/area-kinds/", {"code": f"blk_{prefix.lower()}", "name": "Blocked"}),
        ("PATCH", f"/api/v1/pm-cost/area-kinds/{ak['id']}", {"name": "Blocked Area Rename"}),
        ("POST", "/api/v1/pm-cost/area-kinds/reorder", {"ordered_ids": [ak["id"]]}),
    ]

    for hdrs in (editor_headers, viewer_headers):
        for method, path, payload in write_calls:
            resp = await client.request(method, path, json=payload, headers=hdrs)
            assert resp.status_code == 403, f"Expected 403 for {method} {path}, got {resp.status_code}: {resp.text}"


# ── 8. R2: Zero finance side effects ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_nomenclatures_writes_create_zero_finance_rows(client: AsyncClient):
    """Catalogue paste, create, rename, reorder, split and area kind writes never touch finance (R2)."""
    _, admin_headers = await _register_login(client, "r2-admin", role="admin")
    prefix = f"FIN{uuid.uuid4().hex[:4].upper()}"
    before = await _finance_table_counts()

    # Paste + commit
    res = await client.post(
        "/api/v1/pm-cost/activities/paste/commit",
        json={"text": f"{prefix}-1\tRoot\n{prefix}-1.1\tChild\t{prefix}-1"},
        headers=admin_headers,
    )
    assert res.status_code == 201
    items = res.json()["items"]
    root_id = next(i["id"] for i in items if i["code"] == f"{prefix}-1")
    child_id = next(i["id"] for i in items if i["code"] == f"{prefix}-1.1")

    # Rename, reorder, split
    assert (
        await client.patch(
            f"/api/v1/pm-cost/activities/{root_id}",
            json={"name": "Root Renamed"},
            headers=admin_headers,
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/pm-cost/activities/reorder",
            json={"ordered_ids": [root_id]},
            headers=admin_headers,
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/pm-cost/activities/{child_id}/split",
            json={
                "targets": [
                    {"code": f"{prefix}-1.1a", "name": "Part A"},
                    {"code": f"{prefix}-1.1b", "name": "Part B"},
                ]
            },
            headers=admin_headers,
        )
    ).status_code == 200

    # Area kind write
    ak = await client.post(
        "/api/v1/pm-cost/area-kinds/",
        json={"code": f"fin_{prefix.lower()}", "name": "Тестова площ"},
        headers=admin_headers,
    )
    assert ak.status_code == 201

    after = await _finance_table_counts()
    assert after == before
