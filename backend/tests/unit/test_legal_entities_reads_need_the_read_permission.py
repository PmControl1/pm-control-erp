"""Legal entity reads need ``legal_entities.read``, not just a session (AUD-022).

The list, default and detail routes answered any signed-in caller. Viewer and
up still read them (the finance ageing, payee and payment-run filters list the
entities), but a role the operator has not granted the permission is refused.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.dependencies import get_current_user_payload
from app.modules.legal_entities.permissions import register_legal_entities_permissions
from app.modules.legal_entities.router import router


def _client(role: str) -> TestClient:
    register_legal_entities_permissions()
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/legal-entities")
    app.dependency_overrides[get_current_user_payload] = lambda: {
        "sub": str(uuid.uuid4()),
        "role": role,
        "permissions": [],
    }
    return TestClient(app)


@pytest.mark.parametrize("path", ["/entities/", "/entities/default", "/entities/3f2b6c1e-8d4a-4f7b-9c2e-5a1d0e9b7c64"])
def test_a_role_without_the_read_permission_is_refused(path: str) -> None:
    response = _client("no-such-role").get(f"/api/v1/legal-entities{path}")
    assert response.status_code == 403
    assert "legal_entities.read" in response.json()["detail"]


def test_a_viewer_still_lists_the_entities(monkeypatch: pytest.MonkeyPatch) -> None:
    # The permission is what is under test, not the table: with the service
    # stubbed the test no longer depends on another test having created the
    # schema in the shared database first (it failed in a CI shard that ran it
    # before any had).
    from app.modules.legal_entities import router as router_module

    async def no_entities(self, *, include_inactive: bool = False) -> list:  # noqa: ARG001
        return []

    monkeypatch.setattr(router_module.LegalEntityService, "list_entities", no_entities)
    response = _client("viewer").get("/api/v1/legal-entities/entities/")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}
