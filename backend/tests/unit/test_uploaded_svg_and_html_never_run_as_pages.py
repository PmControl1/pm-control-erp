"""An uploaded SVG or HTML file never runs as a page on the app's origin (AUD-025).

SVG and HTML uploads are accepted (drawings, exported reports), and the public
share-file and portal routes served every ``image/*`` inline. An SVG is an
image, so a shared ``<svg onload=...>`` opened straight in the browser ran
script with the viewer's session, under a CSP that allows ``'unsafe-inline'``.

Two layers now stop it: active files (SVG, HTML, XML) always download, and any
such response from the API is opened sandboxed with no script at all.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.core.content_disposition import attachment_disposition, is_active_content, may_serve_inline
from app.middleware.security_headers import SecurityHeadersMiddleware

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(document.cookie)"/>'


@pytest.mark.parametrize(
    ("media_type", "name"),
    [
        ("image/svg+xml", "plan.svg"),
        ("image/svg+xml; charset=utf-8", "plan"),
        ("image/png", "logo.SVG"),  # a stored mime type that lies about the bytes
        ("text/html", "report.html"),
        ("application/xhtml+xml", "page.xhtml"),
    ],
)
def test_script_capable_files_are_never_displayed(media_type: str, name: str) -> None:
    assert is_active_content(media_type, name)
    assert not may_serve_inline(media_type, name)
    if "." in name:  # the header helper sees only the name, so it judges by extension
        assert attachment_disposition(name, inline=True).startswith("attachment;")


@pytest.mark.parametrize(
    ("media_type", "name"),
    [("image/png", "site.png"), ("video/mp4", "walkthrough.mp4"), ("audio/mpeg", "note.mp3")],
)
def test_plain_media_still_plays_in_the_browser(media_type: str, name: str) -> None:
    assert may_serve_inline(media_type, name)
    assert attachment_disposition(name, inline=True).startswith("inline;")


def test_a_pdf_is_never_inline_by_this_rule() -> None:
    assert not may_serve_inline("application/pdf", "invoice.pdf")
    assert attachment_disposition("invoice.pdf", inline=True).startswith("inline;")


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, hsts=False)

    @app.get("/api/v1/files/svg")
    def _svg() -> Response:
        return Response(SVG, media_type="image/svg+xml")

    @app.get("/api/v1/files/html")
    def _html() -> Response:
        return Response(b"<script>alert(1)</script>", media_type="text/html")

    @app.get("/api/v1/data")
    def _json() -> dict[str, int]:
        return {"ok": 1}

    @app.get("/")
    def _spa() -> Response:
        return Response(b"<!doctype html><div id=root></div>", media_type="text/html")

    return TestClient(app)


@pytest.mark.parametrize("path", ["/api/v1/files/svg", "/api/v1/files/html"])
def test_an_api_page_or_svg_is_sandboxed_without_script(client: TestClient, path: str) -> None:
    csp = client.get(path).headers["content-security-policy"]
    assert csp.startswith("sandbox;")
    assert "default-src 'none'" in csp
    assert "script-src" not in csp
    assert "unsafe-inline" not in csp.replace("style-src 'unsafe-inline'", "")


def test_the_app_itself_keeps_its_own_policy(client: TestClient) -> None:
    for path in ("/", "/api/v1/data"):
        csp = client.get(path).headers["content-security-policy"]
        assert "sandbox" not in csp
        assert "script-src 'self'" in csp
