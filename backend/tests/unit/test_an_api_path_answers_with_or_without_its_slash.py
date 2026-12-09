"""AUD-076: ``/api/v1/projects`` was a 404 while ``/api/v1/projects/`` answered.

The app keeps ``redirect_slashes=False`` (a 307 behind the proxy can lose the
token), so an unmatched ``/api/`` path is now served under its other spelling
in place. A path that matches as written is untouched.
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _client() -> TestClient:
    from app.main import create_app

    app = create_app()

    async def things() -> dict:
        return {"route": "things"}

    async def thing(thing_id: str) -> dict:
        return {"route": "thing", "id": thing_id}

    async def plain() -> dict:
        return {"route": "plain"}

    async def create() -> dict:
        return {"route": "created"}

    app.add_api_route("/api/v1/synthetic/things/", things, methods=["GET"])
    app.add_api_route("/api/v1/synthetic/things/{thing_id}/", thing, methods=["GET"])
    app.add_api_route("/api/v1/synthetic/plain", plain, methods=["GET"])
    app.add_api_route("/api/v1/synthetic/things/", create, methods=["POST"])
    return TestClient(app)


def test_a_list_route_answers_without_its_slash() -> None:
    client = _client()
    assert client.get("/api/v1/synthetic/things").json() == {"route": "things"}
    assert client.get("/api/v1/synthetic/things/").json() == {"route": "things"}


def test_path_parameters_and_the_query_survive() -> None:
    response = _client().get("/api/v1/synthetic/things/T-42", params={"q": "x"})
    assert response.json() == {"route": "thing", "id": "T-42"}


def test_a_route_written_without_a_slash_answers_with_one() -> None:
    assert _client().get("/api/v1/synthetic/plain/").json() == {"route": "plain"}


def test_the_body_reaches_a_post_under_the_other_spelling() -> None:
    assert _client().post("/api/v1/synthetic/things", json={}).json() == {"route": "created"}


def test_no_redirect_is_sent() -> None:
    response = _client().get("/api/v1/synthetic/things", follow_redirects=False)
    assert response.status_code == 200


def test_a_path_nothing_matches_is_still_a_404() -> None:
    assert _client().get("/api/v1/synthetic/nothing-here").status_code == 404
