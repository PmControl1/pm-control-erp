"""Acceptance tests for T03a: deployment workspace, outer API gate, and financials permission.

Covers every acceptance check in ``docs/pm-control/tasks/T03a-workspace-and-permissions.md``:
1. Under ``pm_supervision``, non-admin staff calling hidden duplicate modules
   (CDE, OCE contracts, field diary, payroll, finance) or excluded core screens
   (``/costs``, ``/catalog``, ``/assemblies``, ``/dashboards``) receive HTTP 403,
   while an administrator gets normal responses.
2. An administrator switching a hidden screen on stops the 403 for staff
   without deleting or altering anything; switching it off restores 403.
3. A user's own onboarding profile choice does not change what the gate allows
   while the deployment is on ``pm_supervision``.
4. With no deployment setting stored (both initially and after clearing it),
   existing endpoints and profiles behave identically to before.
5. Under ``pm_supervision``, without financials permission, EVERY КСС/BOQ
   endpoint returns HTTP 403 — including CSV, Excel, PDF, GAEB and BC3 exports.
6. ``can_see_financials(user, project)`` is False for a member without the
   grant and True with it (and False on other projects, or after revoke /
   membership removal); a test-only endpoint guarded by it returns 403 and 200
   respectively.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest_asyncio
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update

from app.core import deployment_workspace
from app.core.deployment_workspace import PM_SUPERVISION_PROFILE
from app.dependencies import CurrentUserPayload, SessionDep
from app.modules.boq.financials_gate import require_boq_financials
from app.modules.boq.router import router as boq_router
from app.modules.pm_cost.service import can_see_financials, require_financials


def _make_test_financials_router() -> APIRouter:
    """Test-only router guarded by ``require_financials`` (acceptance check 6)."""
    test_router = APIRouter()

    @test_router.get("/api/v1/pm-cost/_test/financials-guarded/{project_id}")
    async def _guarded_financials_probe(
        project_id: uuid.UUID,
        payload: CurrentUserPayload,
        session: SessionDep,
    ) -> dict[str, Any]:
        await require_financials(payload, project_id, session=session)
        return {"ok": True, "project_id": str(project_id)}

    return test_router


@pytest_asyncio.fixture(scope="module")
async def app_instance():
    """Boot the full FastAPI app once per module against embedded PostgreSQL."""
    from app.config import get_settings

    get_settings.cache_clear()

    from app.main import create_app

    fastapi_app = create_app()
    fastapi_app.include_router(_make_test_financials_router())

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
    """Register, activate, set role explicitly, and log in."""
    from app.database import async_session_factory
    from app.modules.users.models import User

    email = f"t03a-{tag}-{uuid.uuid4().hex[:8]}@t03a-workspace.io"
    password = f"T03aPass{uuid.uuid4().hex[:6]}9!"
    reg = await client.post(
        "/api/v1/users/auth/register",
        json={"email": email, "password": password, "full_name": f"T03a {tag}"},
    )
    assert reg.status_code in (200, 201), f"register failed for {tag}: {reg.text}"
    async with async_session_factory() as s:
        await s.execute(update(User).where(User.email == email.lower()).values(is_active=True, role=role))
        await s.commit()
    login = await client.post("/api/v1/users/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, f"login failed for {tag}: {login.text}"
    return reg.json()["id"], {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _create_project(client: AsyncClient, headers: dict[str, str], name: str) -> str:
    resp = await client.post(
        "/api/v1/projects/",
        json={"name": f"{name} {uuid.uuid4().hex[:6]}", "currency": "EUR", "region": "BG"},
        headers=headers,
    )
    assert resp.status_code == 201, f"create project failed: {resp.text}"
    return resp.json()["id"]


async def _add_member(client: AsyncClient, admin_headers: dict[str, str], project_id: str, user_id: str) -> None:
    resp = await client.post(
        f"/api/v1/projects/{project_id}/members/",
        json={"user_id": user_id, "role": "member"},
        headers=admin_headers,
    )
    assert resp.status_code in (200, 201), f"add member failed: {resp.text}"


async def _create_boq_with_line(client: AsyncClient, headers: dict[str, str], project_id: str, name: str) -> str:
    resp = await client.post(
        "/api/v1/boq/boqs/",
        json={"project_id": project_id, "name": name, "description": "Synthetic T03a test BOQ"},
        headers=headers,
    )
    assert resp.status_code == 201, f"create BOQ failed: {resp.text}"
    boq_id = resp.json()["id"]
    pos = await client.post(
        f"/api/v1/boq/boqs/{boq_id}/positions/",
        json={
            "boq_id": boq_id,
            "ordinal": "0010",
            "description": "Concrete foundation synthetic item",
            "unit": "m3",
            "quantity": 12.5,
            "unit_rate": 140.0,
        },
        headers=headers,
    )
    assert pos.status_code == 201, f"create position failed: {pos.text}"
    return boq_id


@pytest_asyncio.fixture(scope="module")
async def world(client: AsyncClient) -> dict[str, Any]:
    """Synthetic users, two live projects, and one BOQ per project."""
    admin_id, admin = await _register_login(client, "admin", role="admin")
    staff_id, staff = await _register_login(client, "staff", role="editor")
    manager_id, manager = await _register_login(client, "manager", role="manager")
    outsider_id, outsider = await _register_login(client, "outsider", role="editor")

    project_a = await _create_project(client, admin, "Supervision Alpha")
    project_b = await _create_project(client, admin, "Supervision Beta")

    await _add_member(client, admin, project_a, staff_id)
    await _add_member(client, admin, project_b, staff_id)
    await _add_member(client, admin, project_a, manager_id)

    boq_a = await _create_boq_with_line(client, admin, project_a, "BOQ Alpha")
    boq_b = await _create_boq_with_line(client, admin, project_b, "BOQ Beta")

    return {
        "admin_id": admin_id,
        "admin": admin,
        "staff_id": staff_id,
        "staff": staff,
        "manager_id": manager_id,
        "manager": manager,
        "outsider_id": outsider_id,
        "outsider": outsider,
        "project_a": project_a,
        "project_b": project_b,
        "boq_a": boq_a,
        "boq_b": boq_b,
    }


@pytest_asyncio.fixture(autouse=True)
async def reset_workspace_and_grants():
    """Ensure every test starts and ends with no deployment workspace row and no grants."""
    from app.core.deployment_workspace import DeploymentWorkspaceConfig
    from app.database import async_session_factory
    from app.modules.pm_cost.models import PMMemberFinancials

    async def _clean() -> None:
        async with async_session_factory() as s:
            await s.execute(delete(DeploymentWorkspaceConfig))
            await s.execute(delete(PMMemberFinancials))
            await s.commit()
        deployment_workspace.set_current(None)

    await _clean()
    yield
    await _clean()


async def _enable_pm_supervision(
    client: AsyncClient,
    admin_headers: dict[str, str],
    *,
    extra_screens: list[str] | None = None,
) -> None:
    payload: dict[str, Any] = {"active_profile": PM_SUPERVISION_PROFILE}
    if extra_screens is not None:
        payload["enabled_extra_screens"] = extra_screens
    resp = await client.put("/api/v1/deployment-workspace/", json=payload, headers=admin_headers)
    assert resp.status_code == 200, f"failed to set pm_supervision: {resp.text}"
    body = resp.json()
    assert body["configured"] is True
    assert body["active_profile"] == PM_SUPERVISION_PROFILE
    assert body["overrides_user_profile"] is True


# ── Acceptance Check 4: Unset deployment workspace preserves existing behaviour ──


async def test_unset_deployment_workspace_preserves_existing_behaviour(client: AsyncClient, world: dict[str, Any]):
    """With no deployment setting stored, existing endpoints and BOQ work as before."""
    ws = await client.get("/api/v1/deployment-workspace/", headers=world["staff"])
    assert ws.status_code == 200
    assert ws.json() == {
        "configured": False,
        "active_profile": None,
        "enabled_extra_screens": [],
        "overrides_user_profile": False,
        "updated_at": None,
    }

    # Staff can reach core screens, contracts, payroll (for manager), and BOQ without any grant.
    assert (await client.get("/api/v1/costs/", headers=world["staff"])).status_code == 200
    assert (
        await client.get(f"/api/v1/contracts/contracts/?project_id={world['project_a']}", headers=world["staff"])
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/payroll/projects/{world['project_a']}/batches/", headers=world["manager"])
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/boq/boqs/?project_id={world['project_a']}", headers=world["staff"])
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/boq/boqs/{world['boq_a']}/export/excel", headers=world["staff"])
    ).status_code == 200


# ── Acceptance Check 1: Outer API gate blocks hidden duplicates & core screens ──


async def test_pm_supervision_gate_blocks_hidden_duplicates_and_core_screens_for_staff_only(
    client: AsyncClient,
    world: dict[str, Any],
):
    """Staff gets 403 on hidden duplicates & excluded core screens; admin gets normal responses."""
    await _enable_pm_supervision(client, world["admin"])

    hidden_200_for_admin = [
        # Hidden duplicate modules explicitly named in T03a acceptance criteria
        ("/api/v1/cde/suitability-codes/", world["staff"]),
        (f"/api/v1/contracts/contracts/?project_id={world['project_a']}", world["staff"]),
        (f"/api/v1/payroll/projects/{world['project_a']}/batches/", world["manager"]),
        # Excluded core screens & finance
        ("/api/v1/costs/", world["staff"]),
        ("/api/v1/catalog/regions/", world["staff"]),
        ("/api/v1/assemblies/", world["staff"]),
        ("/api/v1/dashboards/presets", world["staff"]),
        ("/api/v1/finance/", world["staff"]),
    ]

    for url, staff_headers in hidden_200_for_admin:
        staff_resp = await client.get(url, headers=staff_headers)
        assert staff_resp.status_code == 403, f"expected 403 for staff on {url}, got {staff_resp.status_code}"

        admin_resp = await client.get(url, headers=world["admin"])
        assert admin_resp.status_code == 200, (
            f"expected 200 for admin on {url}, got {admin_resp.status_code}: {admin_resp.text}"
        )

    # Field diary uses its own PIN+magic-link session auth on /entries/; verify
    # staff is blocked at the outer gate (403) while admin passes the gate (!= 403).
    for fd_url in (
        f"/api/v1/field-diary/entries/?project_id={world['project_a']}",
        f"/api/v1/field_diary/entries/?project_id={world['project_a']}",
    ):
        fd_staff = await client.get(fd_url, headers=world["staff"])
        assert fd_staff.status_code == 403
        assert "not enabled" in fd_staff.json()["detail"].lower()
        fd_admin = await client.get(fd_url, headers=world["admin"])
        assert fd_admin.status_code != 403

    # Path traversal cannot bypass the outer gate
    traversal = await client.get("/api/v1/projects/../costs/", headers=world["staff"])
    assert traversal.status_code == 403

    # Allowlisted pm_supervision & shell core endpoints remain accessible to staff
    for allowed_url in (
        "/api/health",
        "/api/v1/users/me/",
        "/api/v1/deployment-workspace/",
        "/api/v1/projects/",
        "/api/v1/contacts/",
        "/api/v1/tasks/",
    ):
        resp = await client.get(allowed_url, headers=world["staff"])
        assert resp.status_code != 403, f"expected allowlisted {allowed_url} not to be 403, got {resp.status_code}"

    # Non-admin cannot change deployment workspace settings
    assert (
        await client.put(
            "/api/v1/deployment-workspace/",
            json={"active_profile": None},
            headers=world["staff"],
        )
    ).status_code == 403
    assert (
        await client.put(
            "/api/v1/deployment-workspace/screens/costs",
            json={"enabled": True},
            headers=world["staff"],
        )
    ).status_code == 403
    assert (await client.delete("/api/v1/deployment-workspace/", headers=world["staff"])).status_code == 403


# ── Acceptance Check 2: Admin switches a hidden screen on/off ──────────────────


async def test_admin_toggling_hidden_screen_on_and_off(client: AsyncClient, world: dict[str, Any]):
    """Admin switching a hidden screen on stops 403 for staff; switching it off restores 403."""
    await _enable_pm_supervision(client, world["admin"])

    assert (await client.get("/api/v1/costs/", headers=world["staff"])).status_code == 403
    assert (await client.get("/api/v1/contracts/contracts/", headers=world["staff"])).status_code == 403

    # Admin switches `costs` on
    on_resp = await client.put(
        "/api/v1/deployment-workspace/screens/costs",
        json={"enabled": True},
        headers=world["admin"],
    )
    assert on_resp.status_code == 200
    assert "costs" in on_resp.json()["enabled_extra_screens"]

    # Staff can now reach `/costs` while other hidden screens remain 403
    assert (await client.get("/api/v1/costs/", headers=world["staff"])).status_code == 200
    assert (await client.get("/api/v1/contracts/contracts/", headers=world["staff"])).status_code == 403

    # Admin switches `costs` off again — nothing deleted, admin still gets 200, staff gets 403
    off_resp = await client.put(
        "/api/v1/deployment-workspace/screens/costs",
        json={"enabled": False},
        headers=world["admin"],
    )
    assert off_resp.status_code == 200
    assert "costs" not in off_resp.json()["enabled_extra_screens"]
    assert (await client.get("/api/v1/costs/", headers=world["staff"])).status_code == 403
    assert (await client.get("/api/v1/costs/", headers=world["admin"])).status_code == 200

    # Admin clears the deployment setting -> reverts to default behaviour
    del_resp = await client.delete("/api/v1/deployment-workspace/", headers=world["admin"])
    assert del_resp.status_code == 200
    assert del_resp.json()["configured"] is False
    assert (await client.get("/api/v1/costs/", headers=world["staff"])).status_code == 200


# ── Acceptance Check 3: User's own profile does not override pm_supervision ────


async def test_user_own_profile_choice_does_not_bypass_pm_supervision_gate(
    client: AsyncClient,
    world: dict[str, Any],
):
    """Saving full_enterprise or general_contractor on a user does not open gated APIs."""
    await _enable_pm_supervision(client, world["admin"])

    for profile in ("full_enterprise", "general_contractor"):
        save = await client.post(
            "/api/v1/users/me/onboarding/",
            json={"company_type": profile, "enabled_modules": ["costs", "contracts", "cde", "payroll", "boq"]},
            headers=world["staff"],
        )
        assert save.status_code == 200, f"saving user profile {profile} failed: {save.text}"

        me = await client.get("/api/v1/users/me/onboarding/", headers=world["staff"])
        assert me.status_code == 200
        assert me.json()["company_type"] == profile

        # Gate still enforces pm_supervision regardless of the user's personal profile choice
        assert (await client.get("/api/v1/costs/", headers=world["staff"])).status_code == 403
        assert (await client.get("/api/v1/contracts/contracts/", headers=world["staff"])).status_code == 403
        assert (await client.get("/api/v1/cde/suitability-codes/", headers=world["staff"])).status_code == 403


# ── Acceptance Check 6: can_see_financials & test-only guarded endpoint ────────


async def test_can_see_financials_and_guarded_endpoint(client: AsyncClient, world: dict[str, Any]):
    """can_see_financials and a guarded endpoint return False/403 without grant and True/200 with it."""
    from app.database import async_session_factory
    from app.modules.projects.models import Project
    from app.modules.users.models import User

    p_a = uuid.UUID(world["project_a"])
    p_b = uuid.UUID(world["project_b"])
    staff_uid = uuid.UUID(world["staff_id"])
    admin_uid = uuid.UUID(world["admin_id"])
    outsider_uid = uuid.UUID(world["outsider_id"])

    probe_a = f"/api/v1/pm-cost/_test/financials-guarded/{p_a}"
    probe_b = f"/api/v1/pm-cost/_test/financials-guarded/{p_b}"

    # 1. Before grant: staff (project member) has False / 403; admin has True / 200
    assert await can_see_financials(staff_uid, p_a) is False
    assert await can_see_financials(admin_uid, p_a) is True
    assert (await client.get(probe_a, headers=world["staff"])).status_code == 403
    assert (await client.get(probe_a, headers=world["admin"])).status_code == 200

    me_before = await client.get(f"/api/v1/pm-cost/projects/{p_a}/financials/me", headers=world["staff"])
    assert me_before.status_code == 200
    assert me_before.json()["can_see_financials"] is False

    # Non-admin cannot list, grant, or revoke financials
    assert (await client.get(f"/api/v1/pm-cost/projects/{p_a}/financials/", headers=world["staff"])).status_code == 403
    assert (
        await client.put(f"/api/v1/pm-cost/projects/{p_a}/financials/{staff_uid}", headers=world["staff"])
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/pm-cost/projects/{p_a}/financials/{staff_uid}", headers=world["staff"])
    ).status_code == 403

    # Cannot grant financials to someone who is not a member of the project
    non_member_grant = await client.put(
        f"/api/v1/pm-cost/projects/{p_a}/financials/{outsider_uid}",
        headers=world["admin"],
    )
    assert non_member_grant.status_code == 400

    # 2. Admin grants financials on Project A (only)
    grant_resp = await client.put(
        f"/api/v1/pm-cost/projects/{p_a}/financials/{staff_uid}",
        headers=world["admin"],
    )
    assert grant_resp.status_code == 200, grant_resp.text
    grant_data = grant_resp.json()
    assert grant_data["project_id"] == str(p_a)
    assert grant_data["user_id"] == str(staff_uid)
    assert grant_data["granted_by"] == str(admin_uid)

    # Check both ORM objects and UUIDs, with and without an explicit session
    async with async_session_factory() as s:
        staff_obj = await s.get(User, staff_uid)
        project_a_obj = await s.get(Project, p_a)
        project_b_obj = await s.get(Project, p_b)
        assert staff_obj is not None and project_a_obj is not None and project_b_obj is not None
        assert await can_see_financials(staff_obj, project_a_obj, session=s) is True
        assert await can_see_financials(staff_obj, project_b_obj, session=s) is False

    assert await can_see_financials(staff_uid, p_a) is True
    assert await can_see_financials(staff_uid, p_b) is False

    # Guarded endpoint returns 200 on Project A, still 403 on Project B (cross-project isolation)
    assert (await client.get(probe_a, headers=world["staff"])).status_code == 200
    assert (await client.get(probe_b, headers=world["staff"])).status_code == 403

    me_after = await client.get(f"/api/v1/pm-cost/projects/{p_a}/financials/me", headers=world["staff"])
    assert me_after.status_code == 200
    assert me_after.json()["can_see_financials"] is True

    listing = await client.get(f"/api/v1/pm-cost/projects/{p_a}/financials/", headers=world["admin"])
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["user_id"] == str(staff_uid)

    # 3. Admin revokes financials -> back to False / 403
    revoke_resp = await client.delete(
        f"/api/v1/pm-cost/projects/{p_a}/financials/{staff_uid}",
        headers=world["admin"],
    )
    assert revoke_resp.status_code == 204
    assert await can_see_financials(staff_uid, p_a) is False
    assert (await client.get(probe_a, headers=world["staff"])).status_code == 403

    # 4. Removing a granted member from the project revokes financials even if grant row remains
    temp_pid = await _create_project(client, world["admin"], "Supervision Gamma")
    await _add_member(client, world["admin"], temp_pid, world["staff_id"])
    assert (
        await client.put(f"/api/v1/pm-cost/projects/{temp_pid}/financials/{staff_uid}", headers=world["admin"])
    ).status_code == 200
    assert await can_see_financials(staff_uid, uuid.UUID(temp_pid)) is True
    assert (
        await client.get(f"/api/v1/pm-cost/_test/financials-guarded/{temp_pid}", headers=world["staff"])
    ).status_code == 200

    remove_resp = await client.delete(
        f"/api/v1/projects/{temp_pid}/members/{staff_uid}",
        headers=world["admin"],
    )
    assert remove_resp.status_code in (200, 204)
    assert await can_see_financials(staff_uid, uuid.UUID(temp_pid)) is False
    assert (
        await client.get(f"/api/v1/pm-cost/_test/financials-guarded/{temp_pid}", headers=world["staff"])
    ).status_code == 403


# ── Acceptance Check 5: Every КСС/BOQ endpoint returns 403 without financials ──


def test_every_boq_route_inherits_require_boq_financials_dependency():
    """Structural guarantee: all mounted BOQ routes (including sub-routers) carry the financials gate."""
    checked = 0
    missing: list[str] = []
    for route in boq_router.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        checked += 1
        calls = [d.call for d in dependant.dependencies]
        if require_boq_financials not in calls:
            missing.append(getattr(route, "path", repr(route)))
    assert checked >= 100, f"expected >= 100 BOQ routes, found {checked}"
    assert missing == [], f"BOQ routes missing require_boq_financials: {missing}"


async def test_pm_supervision_blocks_every_boq_endpoint_and_export_without_financials(
    client: AsyncClient,
    world: dict[str, Any],
):
    """Under pm_supervision, without financials permission every BOQ endpoint & export returns 403."""
    await _enable_pm_supervision(client, world["admin"])

    p_a = world["project_a"]
    p_b = world["project_b"]
    boq_a = world["boq_a"]
    boq_b = world["boq_b"]
    staff = world["staff"]
    admin = world["admin"]

    # 1. Without financials grant, EVERY BOQ endpoint and export returns 403 for staff
    get_endpoints = [
        f"/api/v1/boq/boqs/?project_id={p_a}",
        f"/api/v1/boq/boqs/{boq_a}",
        f"/api/v1/boq/boqs/{boq_a}/structured/",
        f"/api/v1/boq/boqs/{boq_a}/export/excel",
        f"/api/v1/boq/boqs/{boq_a}/export/pdf",
        f"/api/v1/boq/boqs/{boq_a}/export/csv",
        f"/api/v1/boq/boqs/{boq_a}/export/gaeb",
        f"/api/v1/boq/boqs/{boq_a}/export/bc3",
        "/api/v1/boq/boqs/templates/",
        "/api/v1/boq/boqs/exchange-formats/",
        "/api/v1/boq/limits/",
        f"/api/v1/boq/line-items/?project_id={p_a}",
        f"/api/v1/boq/cost-rollup/?project_id={p_a}",
        f"/api/v1/boq/anomalies/?project_id={p_a}",
    ]
    for url in get_endpoints:
        resp = await client.get(url, headers=staff)
        assert resp.status_code == 403, f"expected 403 without financials on GET {url}, got {resp.status_code}"

    # Write / batch BOQ endpoints are also 403 without financials
    create_resp = await client.post(
        "/api/v1/boq/boqs/",
        json={"project_id": p_a, "name": "Should Be Blocked", "description": ""},
        headers=staff,
    )
    assert create_resp.status_code == 403

    by_projects_resp = await client.post(
        "/api/v1/boq/boqs/by-projects/",
        json={"project_ids": [p_a]},
        headers=staff,
    )
    assert by_projects_resp.status_code == 403

    # Admin still accesses BOQ & exports without needing a per-member grant row
    assert (await client.get(f"/api/v1/boq/boqs/{boq_a}", headers=admin)).status_code == 200
    assert (await client.get(f"/api/v1/boq/boqs/{boq_a}/export/excel", headers=admin)).status_code == 200
    assert (await client.get(f"/api/v1/boq/boqs/{boq_a}/export/pdf", headers=admin)).status_code == 200

    # 2. Admin grants financials to staff on Project A only
    grant = await client.put(
        f"/api/v1/pm-cost/projects/{p_a}/financials/{world['staff_id']}",
        headers=admin,
    )
    assert grant.status_code == 200

    # Staff can now read & export Project A's BOQ (including Excel, PDF, CSV, GAEB)
    assert (await client.get(f"/api/v1/boq/boqs/?project_id={p_a}", headers=staff)).status_code == 200
    assert (await client.get(f"/api/v1/boq/boqs/{boq_a}", headers=staff)).status_code == 200

    excel_ok = await client.get(f"/api/v1/boq/boqs/{boq_a}/export/excel", headers=staff)
    assert excel_ok.status_code == 200
    assert len(excel_ok.content) > 0

    pdf_ok = await client.get(f"/api/v1/boq/boqs/{boq_a}/export/pdf", headers=staff)
    assert pdf_ok.status_code == 200
    assert pdf_ok.content.startswith(b"%PDF")

    csv_ok = await client.get(f"/api/v1/boq/boqs/{boq_a}/export/csv", headers=staff)
    assert csv_ok.status_code == 200

    gaeb_ok = await client.get(f"/api/v1/boq/boqs/{boq_a}/export/gaeb", headers=staff)
    assert gaeb_ok.status_code == 200

    # Cross-project negative control: Project B (no grant) is STILL 403 for staff
    for url in (
        f"/api/v1/boq/boqs/?project_id={p_b}",
        f"/api/v1/boq/boqs/{boq_b}",
        f"/api/v1/boq/boqs/{boq_b}/export/excel",
        f"/api/v1/boq/boqs/{boq_b}/export/pdf",
    ):
        resp = await client.get(url, headers=staff)
        assert resp.status_code == 403, f"expected 403 on ungranted Project B ({url}), got {resp.status_code}"

    # Multi-project batch request mixing granted Project A and ungranted Project B is denied
    mixed_batch = await client.post(
        "/api/v1/boq/boqs/by-projects/",
        json={"project_ids": [p_a, p_b]},
        headers=staff,
    )
    assert mixed_batch.status_code == 403
