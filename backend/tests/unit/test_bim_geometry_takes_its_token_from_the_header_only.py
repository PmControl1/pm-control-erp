"""AUD-086: the staff geometry endpoint accepted the access token in ``?token=``.

A JWT in a URL is kept by whatever keeps URLs - a reverse proxy's access log,
an error report, a support screenshot - and this one lived an hour with the
caller's full rights. The viewer now sends the header (frontend
geometryAuth.ts) and the endpoint reads only the header.

The token's own checks are stubbed: what is under test is where the endpoint
looks for it, so both requests carry the same token and only its place moves.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

MODEL = uuid.UUID("33333333-3333-4333-8333-333333333333")
TOKEN = "synthetic.access.token"


@pytest.fixture
def client(monkeypatch) -> TestClient:
    import app.dependencies as deps
    from app.modules.bim_hub import router as bim_router

    monkeypatch.setattr(deps, "decode_access_token", lambda token, settings: {"sub": str(uuid.uuid4())})

    async def _active(*_args, **_kwargs):
        return SimpleNamespace(role="admin")

    monkeypatch.setattr(deps, "verify_user_exists_and_active", _active)

    class _Service:
        session = None

        async def get_model(self, model_id):
            return None  # past authentication, the lookup answers 404

    app = FastAPI()
    app.include_router(bim_router.router, prefix="/bim")
    app.dependency_overrides[bim_router._get_service] = lambda: _Service()
    return TestClient(app)


def test_a_token_in_the_query_string_is_not_a_credential(client) -> None:
    response = client.get(f"/bim/models/{MODEL}/geometry/", params={"token": TOKEN})

    assert response.status_code == 401
    assert response.json()["detail"]["error"] == "auth_missing"


def test_the_same_token_in_the_header_is(client) -> None:
    response = client.get(f"/bim/models/{MODEL}/geometry/", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 404
    assert response.json()["detail"]["error"] == "model_not_found"
