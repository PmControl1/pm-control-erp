"""Mail goes out as this firm, and a logged reset link is whole (AUD-060, AUD-041).

- SMTP_FROM defaulted to upstream's info@datadrivenconstruction.io, and every
  mail opened with their logo fetched from openconstructionerp.com.
- The console transport logged the first 500 characters of HTML, which cut
  the reset link off before its token, so a log-only install could not
  reset a password.
"""

from __future__ import annotations

import logging

import pytest

from app.config import Settings
from app.core.email.base import EmailMessage
from app.core.email.console import ConsoleEmailBackend
from app.core.email.smtp import SmtpEmailBackend
from app.core.email.templates import brand_header, wrap

TOKEN = "q7Rk2sVxWm9pLc4nTb6yHf3dJg8aZe1u" * 2
RESET_URL = f"https://pm.example.invalid/reset-password?token={TOKEN}"


def _reset_mail() -> EmailMessage:
    padding = "<p>" + "Някой поиска нова парола за вашия акаунт. " * 20 + "</p>"
    return EmailMessage(
        to="ivan@example.invalid",
        subject="Нова парола",
        html_body=wrap("Нова парола", padding, action_url=RESET_URL, action_label="Смени паролата"),
    )


def test_no_upstream_sender_or_logo() -> None:
    assert Settings(_env_file=None).smtp_from == ""  # type: ignore[call-arg]
    header = brand_header()
    assert "openconstructionerp.com" not in header and "<img" not in header
    assert "openconstructionerp.com" not in wrap("t", "b")


@pytest.mark.asyncio
async def test_smtp_refuses_to_send_without_a_sender() -> None:
    settings = Settings(_env_file=None, email_backend="smtp", smtp_host="mail.example.invalid", smtp_from="")  # type: ignore[call-arg]
    result = await SmtpEmailBackend(settings).send(_reset_mail())
    assert not result.ok
    assert "SMTP_FROM" in (result.reason or "")


@pytest.mark.asyncio
async def test_a_log_only_install_logs_the_whole_reset_link(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.core.email.console")
    await ConsoleEmailBackend().send(_reset_mail())
    assert RESET_URL in caplog.text


@pytest.mark.asyncio
async def test_a_deployment_that_expected_delivery_keeps_tokens_out_of_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.core.email.console")
    result = await ConsoleEmailBackend(delivery_expected=True).send(_reset_mail())
    assert not result.ok
    assert TOKEN not in caplog.text
    assert "ivan@example.invalid" in caplog.text
