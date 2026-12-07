"""The AGPL-3.0 source offer names this product's own repository (AUD-003).

``/api/source`` and the data-security page pointed users at the upstream
OpenConstructionERP repository, which does not hold this fork's modifications,
so the offer did not cover the version users actually run.
"""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.main import create_app

UPSTREAM = "https://github.com/datadrivenconstruction/OpenConstructionERP"


def _endpoint(app, path: str):  # type: ignore[no-untyped-def]
    return next(r.endpoint for r in app.routes if getattr(r, "path", "") == path)


@pytest.mark.asyncio
async def test_the_source_offer_names_this_forks_repository() -> None:
    offer = await _endpoint(create_app(), "/api/source")()
    url = get_settings().source_code_url
    assert offer["source_code"] == url
    assert url.startswith("https://") and url != UPSTREAM
    assert offer["license"] == "AGPL-3.0"
    assert url in offer["notice"]
    # The upstream project is credited, not offered as this version's source.
    assert offer["upstream"]["source_code"] == UPSTREAM


def test_the_source_url_can_be_set_per_deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings

    monkeypatch.setenv("SOURCE_CODE_URL", "https://git.example.bg/pm-erp")
    assert Settings().source_code_url == "https://git.example.bg/pm-erp"
