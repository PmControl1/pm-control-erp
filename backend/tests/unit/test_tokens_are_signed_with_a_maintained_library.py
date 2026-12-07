"""Tokens are signed and checked with a maintained JWT library (AUD-057).

python-jose is unmaintained and carries an advisory with no fixed release, so
the key ring moved to PyJWT. The move must not log anyone out: a token that
python-jose minted before the upgrade, with or without a ``kid``, still
verifies. The ring holds shared secrets, so only HMAC algorithms are accepted,
and a header naming another one is refused.

The dependency floors are the first releases past the advisories this fork
had not yet picked up; an upgrade in place must not keep an affected release.
"""

from __future__ import annotations

import base64
import json
import re
import tomllib
from pathlib import Path

import pytest
from jwt import PyJWTError

from app.config import Settings
from app.core.jwt_keys import decode_jwt, encode_jwt

BACKEND = Path(__file__).resolve().parents[2]

# Synthetic secret, used only by this test.
SECRET = "synthetic-test-secret-for-aud-057-only-0123456789"
SUBJECT = "00000000-0000-4000-8000-000000000057"

# Minted with python-jose 3.5.0 (HS256, exp in 2100) before the switch.
JOSE_TOKEN_WITH_KID = (
    "eyJhbGciOiJIUzI1NiIsImtpZCI6IjAxOTgxYmI1N2QyMjVhNDEiLCJ0eXAiOiJKV1QifQ."
    "eyJzdWIiOiIwMDAwMDAwMC0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwNTciLCJ0eXBlIjoiYWNjZXNzIiwicm9sZSI6ImVk"
    "aXRvciIsImV4cCI6NDEwMjQ0NDgwMCwiaWF0IjoxNzY0MDAwMDAwfQ."
    "FKWO8uEuJ5bCtSmti2FyBI6jFkAJQMfArwRyCV8oUp4"
)
JOSE_TOKEN_WITHOUT_KID = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJzdWIiOiIwMDAwMDAwMC0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwNTciLCJ0eXBlIjoiYWNjZXNzIiwicm9sZSI6ImVk"
    "aXRvciIsImV4cCI6NDEwMjQ0NDgwMCwiaWF0IjoxNzY0MDAwMDAwfQ."
    "QDQzdimzDcq1FUC5q_m7yYSiManXbdQcYEQ_4sP5vFE"
)


def _settings(**overrides: object) -> Settings:
    return Settings(jwt_secret=SECRET, jwt_previous_secrets="", **overrides)


def _b64(part: dict[str, object]) -> str:
    raw = json.dumps(part, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _floor(requirement: str) -> tuple[int, ...]:
    match = re.search(r">=\s*([0-9][0-9.]*)", requirement)
    assert match, requirement
    return tuple(int(piece) for piece in match.group(1).split("."))


def _requirement(name: str, requirements: list[str]) -> str:
    wanted = name.lower()
    for requirement in requirements:
        if re.split(r"[\[<>=!~; ]", requirement, maxsplit=1)[0].strip().lower() == wanted:
            return requirement
    raise AssertionError(f"{name} is not declared")


def _project() -> dict:
    return tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))


def test_python_jose_is_gone() -> None:
    project = _project()
    declared = [*project["project"]["dependencies"]]
    for extra in project["project"]["optional-dependencies"].values():
        declared.extend(extra)
    assert not [r for r in declared if r.lower().startswith("python-jose")]
    assert not [
        path
        for path in (BACKEND / "app").rglob("*.py")
        if re.search(r"^\s*(from|import) jose\b", path.read_text(encoding="utf-8"), re.M)
    ]
    lock = (BACKEND / "requirements-desktop.lock").read_text(encoding="utf-8")
    assert "python-jose" not in lock
    assert re.search(r"^pyjwt==", lock, re.M)


@pytest.mark.parametrize("token", [JOSE_TOKEN_WITH_KID, JOSE_TOKEN_WITHOUT_KID], ids=["with-kid", "legacy"])
def test_a_token_python_jose_minted_still_verifies(token: str) -> None:
    claims = decode_jwt(token, _settings())
    assert claims["sub"] == SUBJECT
    assert claims["type"] == "access"


def test_a_token_minted_now_verifies() -> None:
    token = encode_jwt({"sub": SUBJECT, "type": "access", "exp": 4102444800}, _settings())
    assert decode_jwt(token, _settings())["sub"] == SUBJECT


def test_an_unsigned_token_is_refused() -> None:
    header, payload, _signature = JOSE_TOKEN_WITHOUT_KID.split(".")
    unsigned = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{payload}."
    with pytest.raises(PyJWTError):
        decode_jwt(unsigned, _settings())


def test_a_header_naming_another_algorithm_is_refused() -> None:
    _header, payload, signature = JOSE_TOKEN_WITHOUT_KID.split(".")
    swapped = f"{_b64({'alg': 'HS512', 'typ': 'JWT'})}.{payload}.{signature}"
    with pytest.raises(PyJWTError):
        decode_jwt(swapped, _settings())


def test_a_configured_non_hmac_algorithm_is_refused() -> None:
    with pytest.raises(PyJWTError):
        decode_jwt(JOSE_TOKEN_WITHOUT_KID, _settings(jwt_algorithm="RS256"))
    with pytest.raises(PyJWTError):
        encode_jwt({"sub": SUBJECT}, _settings(jwt_algorithm="none"))


@pytest.mark.parametrize(
    ("name", "first_fixed"),
    [
        ("PyJWT", (2, 15, 0)),
        ("cryptography", (50, 0, 0)),
        ("starlette", (1, 3, 1)),
        ("python-multipart", (0, 0, 31)),
        ("pydantic-settings", (2, 14, 2)),
        ("urllib3", (2, 8, 0)),
        ("pypdf", (6, 21, 4)),
        ("Pillow", (13, 0, 0)),
    ],
)
def test_dependency_floors_clear_the_known_advisories(name: str, first_fixed: tuple[int, ...]) -> None:
    requirement = _requirement(name, _project()["project"]["dependencies"])
    assert _floor(requirement) >= first_fixed, requirement


def test_every_extra_accepts_the_pillow_floor() -> None:
    """fastembed caps Pillow below 13, so it would make [vector] and [all]
    uninstallable next to the base floor; nothing imports it."""
    extras = _project()["project"]["optional-dependencies"]
    for extra, requirements in extras.items():
        assert not [r for r in requirements if r.lower().startswith("fastembed")], extra
        for requirement in requirements:
            if requirement.lower().startswith("pillow"):
                assert _floor(requirement) >= (13, 0, 0), (extra, requirement)
