"""Unit tests for SMTPEmailProvider and EMAIL_PROVIDER configuration."""

from __future__ import annotations

from email.message import EmailMessage
from unittest.mock import MagicMock

import pytest

from productensure.core.config import Settings, get_settings
from productensure.services import notifications
from productensure.services.notifications import (
    ConsoleEmailProvider,
    SMTPEmailProvider,
    expose_dev_url,
    get_email_provider,
)


def test_get_email_provider_switches_between_console_and_smtp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify EMAIL_PROVIDER switches cleanly between console and smtp."""
    get_settings.cache_clear()
    assert isinstance(get_email_provider(), ConsoleEmailProvider)

    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    get_settings.cache_clear()
    provider = get_email_provider()
    assert isinstance(provider, SMTPEmailProvider)
    assert expose_dev_url(get_settings(), provider, "https://app.example/reset") is None


def test_smtp_email_provider_starttls_and_ssl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify STARTTLS (587) and SSL (465) send invite & reset emails without leaking URLs."""
    sent_messages: list[EmailMessage] = []
    smtp_mock = MagicMock()
    smtp_ctx = MagicMock()
    smtp_ctx.__enter__.return_value = smtp_mock
    smtp_mock.send_message.side_effect = lambda msg: sent_messages.append(msg)

    smtp_cls = MagicMock(return_value=smtp_ctx)
    monkeypatch.setattr(notifications.smtplib, "SMTP", smtp_cls)

    base = get_settings()
    settings_587 = Settings.model_validate(
        {
            **base.model_dump(),
            "email_provider": "smtp",
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "smtp_user": "sender@example.com",
            "smtp_password": "app-password",
            "smtp_from": "BrandRelay <sender@example.com>",
            "smtp_use_tls": True,
        }
    )
    provider_587 = SMTPEmailProvider(settings_587)
    provider_587.send_invite(
        email="user@company.com",
        invite_url="https://app.example.com/reset-password?token=abc&x=1",
    )

    smtp_cls.assert_called_once_with("smtp.gmail.com", 587, timeout=15.0)
    assert smtp_mock.ehlo.call_count == 2
    smtp_mock.starttls.assert_called_once()
    smtp_mock.login.assert_called_once_with("sender@example.com", "app-password")
    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert msg["To"] == "user@company.com"
    assert msg["From"] == "BrandRelay <sender@example.com>"
    assert "invited" in msg["Subject"].lower()
    html_part = msg.get_body(preferencelist=("html",))
    assert html_part is not None
    html_content = html_part.get_content()
    assert "token=abc&amp;x=1" in html_content
    assert "BrandRelay" in html_content
    assert "Activate Account" in html_content
    assert "#0d4f44" in html_content

    # Verify port 465 uses SMTP_SSL
    ssl_mock = MagicMock()
    ssl_ctx = MagicMock()
    ssl_ctx.__enter__.return_value = ssl_mock
    ssl_mock.send_message.side_effect = lambda m: sent_messages.append(m)
    ssl_cls = MagicMock(return_value=ssl_ctx)
    monkeypatch.setattr(notifications.smtplib, "SMTP_SSL", ssl_cls)

    settings_465 = Settings.model_validate({**settings_587.model_dump(), "smtp_port": 465})
    SMTPEmailProvider(settings_465).send_password_reset(
        email="reset@company.com",
        reset_url="https://app.example.com/reset-password?token=xyz",
    )
    ssl_cls.assert_called_once()
    ssl_mock.login.assert_called_once_with("sender@example.com", "app-password")
    assert len(sent_messages) == 2


def test_smtp_email_provider_requires_host_and_from() -> None:
    """Verify missing SMTP_HOST raises a clear RuntimeError."""
    base = get_settings()
    bad_settings = Settings.model_validate(
        {
            **base.model_dump(),
            "email_provider": "smtp",
            "smtp_host": "",
            "smtp_from": "",
            "smtp_user": "",
        }
    )
    with pytest.raises(RuntimeError, match="SMTP configuration incomplete"):
        SMTPEmailProvider(bad_settings).send_invite(
            email="u@example.com", invite_url="https://app.example.com/reset"
        )
