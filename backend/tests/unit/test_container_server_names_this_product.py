"""Inside the server image, advice and headers name this product, not upstream.

A pip command in a repair hint names upstream's package, and running it inside
the container would install upstream over this distribution. There the hint
says to rebuild the image, naming the extra. Responses carry this product's
``X-Powered-By`` and none of upstream's ``X-DDC-*`` headers.
"""

from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from app.core import self_upgrade
from app.middleware.fingerprint import DDCFingerprintMiddleware

BRAND = "PM Project Management"


@pytest.fixture
def in_container(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(self_upgrade.CONTAINER_IMAGE_ENV, "1")
    monkeypatch.setattr(self_upgrade, "is_frozen_build", lambda: False)


def test_a_hint_names_the_extra_and_this_product(in_container: None) -> None:
    hint = self_upgrade.repair_hint("Install the [vector] extra: pip install openconstructionerp[vector].")
    assert "[vector]" in hint and BRAND in hint and "OE_EXTRAS" in hint
    assert "openconstructionerp" not in hint and "pip install" not in hint


def test_a_command_slot_stays_empty(in_container: None) -> None:
    assert self_upgrade.repair_hint("pip install --upgrade openconstructionerp[semantic]", "") == ""


def test_outside_the_image_the_pip_advice_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(self_upgrade.CONTAINER_IMAGE_ENV, raising=False)
    monkeypatch.setattr(self_upgrade, "is_frozen_build", lambda: False)
    advice = "Install the [vector] extra: pip install openconstructionerp[vector]."
    assert self_upgrade.repair_hint(advice) == advice


def test_responses_name_this_product_only() -> None:
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(DDCFingerprintMiddleware)
    response = TestClient(app).get("/")
    assert response.headers["x-powered-by"] == BRAND
    assert not [name for name in response.headers if name.lower().startswith("x-ddc-")]
