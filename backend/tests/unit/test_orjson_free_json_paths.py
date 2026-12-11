"""The two places that used orjson keep their behaviour on the standard library.

orjson was dropped because every release carries unfixed memory-safety
advisories (PYSEC-2026-4403..4406). It had two jobs: telling a request body's
NaN/Infinity numbers from the same words inside strings, and writing the
signed body of a webhook. These tests pin both.
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.integrations.service import _sign_payload, encode_webhook_body

REFUSAL = "NaN and Infinity are not accepted in numeric fields"


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    # Not the context-manager form: no lifespan, the middleware is all we need.
    return TestClient(create_app(), raise_server_exceptions=False)


def _post(client, body: bytes):
    return client.post("/api/v1/projects/", content=body, headers={"Content-Type": "application/json"})


@pytest.mark.parametrize(
    "body",
    [
        b'{"name": "x", "budget": NaN}',
        b'{"name": "x", "budget": Infinity}',
        b'{"values": [1, -Infinity]}',
        # Unparseable and carrying the token: refused the same way as before.
        b'{"budget": NaN',
    ],
)
def test_non_finite_numbers_are_refused_before_the_app(client, body):
    response = _post(client, body)
    assert response.status_code == 422
    assert response.json() == {"detail": REFUSAL}


@pytest.mark.parametrize(
    "body",
    [
        b'{"name": "NaN Infinity", "note": "-Infinity is a word here"}',
        b'{"name": "\\u0418\\u043d\\u0444\\u0438\\u043d\\u0438\\u0442\\u0438 NaN"}',
    ],
)
def test_the_words_inside_strings_pass_through(client, body):
    response = _post(client, body)
    # The request reaches the app (which wants a login) instead of the refusal.
    assert response.json() != {"detail": REFUSAL}


class _Kind(enum.Enum):
    UPDATED = "updated"


def test_a_webhook_body_is_compact_utf8_json_in_orjson_shape():
    project = uuid.UUID("12345678-1234-5678-1234-567812345678")
    payload = {
        "event": "boq.position.updated",
        "timestamp": datetime(2026, 12, 11, 10, 30, tzinfo=UTC),
        "data": {
            "project_id": project,
            "description": "Ламиниран паркет — ап. 1 „цитат“",
            "quantity": 86.74,
            "count": 18,
            "measured": [1.5, float("nan"), float("inf")],
            "local": datetime(2026, 12, 11, 12, 30, 0, 250000, tzinfo=timezone(timedelta(hours=2))),
            "day": date(2026, 12, 11),
            "kind": _Kind.UPDATED,
            "pair": (1, "a"),
            "none": None,
        },
    }
    body = encode_webhook_body(payload)
    assert (
        body
        == (
            '{"event":"boq.position.updated","timestamp":"2026-12-11T10:30:00+00:00",'
            '"data":{"project_id":"12345678-1234-5678-1234-567812345678",'
            '"description":"Ламиниран паркет — ап. 1 „цитат“","quantity":86.74,"count":18,'
            '"measured":[1.5,null,null],"local":"2026-12-11T12:30:00.250000+02:00",'
            '"day":"2026-12-11","kind":"updated","pair":[1,"a"],"none":null}}'
        ).encode()
    )
    # The receiver checks the signature over exactly these bytes.
    assert _sign_payload(body, "secret") == hmac.new(b"secret", body, hashlib.sha256).hexdigest()


def test_an_unknown_type_still_fails_loudly():
    with pytest.raises(TypeError, match="Decimal"):
        encode_webhook_body({"amount": Decimal("1.10")})
