"""AUD-122: an unhandled exception lost its correlation ID.

The 500 handler runs outside every middleware the app adds, after
RequestIDMiddleware has reset its contextvar, so the response had no
``X-Request-ID``, the body no ``request_id`` and the log line said
``request_id=-``. Seen on the RFQ create 500 (AUD-020).
"""

from __future__ import annotations

import logging

from fastapi.testclient import TestClient


def _client() -> TestClient:
    from app.main import create_app

    app = create_app()

    async def boom() -> None:
        raise RuntimeError("synthetic failure")

    app.add_api_route("/api/v1/synthetic-boom/", boom, methods=["GET"])
    return TestClient(app, raise_server_exceptions=False)


def test_the_500_names_its_request_id_in_header_body_and_log(caplog) -> None:
    client = _client()
    with caplog.at_level(logging.ERROR, logger="app.main"):
        response = client.get("/api/v1/synthetic-boom/")

    assert response.status_code == 500
    request_id = response.headers.get("x-request-id")
    assert request_id, "the 500 carried no X-Request-ID"
    assert response.json()["request_id"] == request_id
    lines = [r for r in caplog.records if "Unhandled exception" in r.getMessage()]
    assert lines and f"request_id={request_id}" in lines[0].getMessage()
    assert "synthetic failure" not in response.text


def test_a_client_supplied_id_comes_back_on_the_500() -> None:
    response = _client().get("/api/v1/synthetic-boom/", headers={"X-Request-ID": "support-ticket-42"})

    assert response.headers.get("x-request-id") == "support-ticket-42"
    assert response.json()["request_id"] == "support-ticket-42"
