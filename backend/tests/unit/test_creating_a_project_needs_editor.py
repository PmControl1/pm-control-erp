"""Creating a project needs ``projects.create`` (editor and above).

``POST /projects/`` used to accept any signed-in user, so a viewer could
create projects, which also made them the owner of what they created.
Importing a bundle as a new project already asks for the same permission.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

from app.dependencies import RequirePermission
from app.modules.projects.permissions import register_project_permissions
from app.modules.projects.router import router


def _create_route() -> APIRoute:
    for route in router.routes:
        if isinstance(route, APIRoute) and route.path == "/" and "POST" in route.methods:
            return route
    raise AssertionError("POST /projects/ is not registered")


def test_the_create_route_requires_projects_create() -> None:
    gates = [d.dependency for d in _create_route().dependencies]
    assert any(isinstance(g, RequirePermission) and g.permission == "projects.create" for g in gates)


@pytest.mark.asyncio
async def test_a_viewer_may_not_create_but_an_editor_may() -> None:
    register_project_permissions()
    gate = RequirePermission("projects.create")
    with pytest.raises(HTTPException) as denied:
        await gate({"sub": "v", "role": "viewer", "permissions": []})
    assert denied.value.status_code == 403
    await gate({"sub": "e", "role": "editor", "permissions": []})
