"""AUD-077: ``POST /api/demo/install/{demo_id}`` asked only for a signed-in user.

Its siblings, uninstall and clear-all, require the admin role. Install with
``force=true`` deletes the demo and creates it again, which is an uninstall
by another name, so an editor could reset a demo the team was using.

A plain install stays open to the team: it only adds a demo, onboarding's
``/onboarding/provision`` already lets any user add one, and the country-pack
card offers it to editors.
"""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.dependencies import get_current_user_id, get_current_user_payload
from app.main import create_app


def _app_as(role: str):
    user_id = str(uuid.uuid4())
    app = create_app()
    app.dependency_overrides[get_current_user_id] = lambda: user_id
    app.dependency_overrides[get_current_user_payload] = lambda: {"sub": user_id, "role": role, "permissions": []}
    return app


async def _post(role: str, url: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=_app_as(role))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(url)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["viewer", "editor", "manager"])
async def test_a_non_admin_cannot_force_a_reinstall(role: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # Demos switched on, so the 403 is the role gate and not "demos are off".
    monkeypatch.setenv("SEED_DEMO", "true")
    response = await _post(role, "/api/demo/install/residential-sofia?force=true")
    assert response.status_code == 403, f"{role}: {response.status_code} {response.text}"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["editor", "admin"])
async def test_a_plain_install_passes_the_gate(role: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # Past the gate the handler runs: with demos off it answers its own 404.
    monkeypatch.setenv("SEED_DEMO", "false")
    response = await _post(role, "/api/demo/install/residential-sofia")
    assert response.status_code == 404
    assert "turned off" in response.json()["detail"]


@pytest.mark.asyncio
async def test_an_admin_passes_the_gate_with_force(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEED_DEMO", "false")
    response = await _post("admin", "/api/demo/install/residential-sofia?force=true")
    assert response.status_code == 404
