"""Swappable SMS and Email notification providers (Console for dev/CI, MSG91/SMTP for prod)."""

import logging
from threading import RLock
from typing import Protocol

import httpx

from productensure.core.config import Settings, get_settings
from productensure.models.enums import OtpPurpose

logger = logging.getLogger(__name__)


class SMSProvider(Protocol):
    """Protocol for sending OTP SMS messages."""

    def send_otp(self, *, phone: str, code: str, purpose: OtpPurpose) -> None:
        """Send 6-digit OTP to the verified E.164 phone number."""
        ...


class EmailProvider(Protocol):
    """Protocol for transactional B2B invite and password-reset emails."""

    def send_invite(self, *, email: str, invite_url: str) -> None:
        """Deliver team-invite activation URL."""
        ...

    def send_password_reset(self, *, email: str, reset_url: str) -> None:
        """Deliver password-reset URL."""
        ...


class ConsoleSMSProvider:
    """Dev/CI SMS adapter logging messages and holding recent OTPs for inspection."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._last_otps: dict[tuple[str, OtpPurpose], str] = {}

    def send_otp(self, *, phone: str, code: str, purpose: OtpPurpose) -> None:
        with self._lock:
            self._last_otps[(phone, purpose)] = code
        logger.info(
            "ConsoleSMSProvider OTP dispatched",
            extra={
                "extra_data": {
                    "purpose": purpose.value,
                    "phone_suffix": phone[-4:],
                    "dev_otp": code,
                }
            },
        )

    def get_last_otp(self, phone: str, purpose: OtpPurpose) -> str | None:
        """Return most recent OTP sent to a phone/purpose in dev/test runs."""
        with self._lock:
            return self._last_otps.get((phone, purpose))

    def clear(self) -> None:
        with self._lock:
            self._last_otps.clear()


class MSG91Provider:
    """Production India DLT SMS adapter using MSG91 Flow/OTP API."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send_otp(self, *, phone: str, code: str, purpose: OtpPurpose) -> None:
        template_map = {
            OtpPurpose.AUTH_LOGIN: self._settings.msg91_template_id_login,
            OtpPurpose.PARTNER_ONBOARDING: self._settings.msg91_template_id_onboarding,
            OtpPurpose.FRAUD_REPORT: self._settings.msg91_template_id_fraud_report,
        }
        template_id = template_map[purpose]
        if not self._settings.msg91_auth_key or not template_id:
            raise RuntimeError(f"MSG91 configuration incomplete for purpose {purpose.value}")
        resp = httpx.post(
            "https://control.msg91.com/api/v5/otp",
            headers={"authkey": self._settings.msg91_auth_key},
            json={
                "template_id": template_id,
                "mobile": phone.lstrip("+"),
                "otp": code,
                "sender": self._settings.msg91_sender_id,
            },
            timeout=10.0,
        )
        resp.raise_for_status()


class ConsoleEmailProvider:
    """Development/CI email provider logging invite and reset URLs cleanly."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._last_links: dict[str, str] = {}

    def send_invite(self, *, email: str, invite_url: str) -> None:
        with self._lock:
            self._last_links[email.strip().lower()] = invite_url
        logger.info(
            "ConsoleEmailProvider invite link generated",
            extra={"extra_data": {"email": email, "invite_url": invite_url}},
        )

    def send_password_reset(self, *, email: str, reset_url: str) -> None:
        with self._lock:
            self._last_links[email.strip().lower()] = reset_url
        logger.info(
            "ConsoleEmailProvider reset link generated",
            extra={"extra_data": {"email": email, "reset_url": reset_url}},
        )

    def get_last_link(self, email: str) -> str | None:
        with self._lock:
            return self._last_links.get(email.strip().lower())

    def clear(self) -> None:
        with self._lock:
            self._last_links.clear()


def expose_dev_url(
    settings: Settings, email_provider: EmailProvider, url: str | None
) -> str | None:
    """Return generated invite URL only in dev with ConsoleEmailProvider & DEV_EXPOSE_OTP=true."""
    if (
        url is not None
        and settings.should_expose_dev_invite_url
        and isinstance(email_provider, ConsoleEmailProvider)
    ):
        return url
    return None


_console_sms = ConsoleSMSProvider()
_console_email = ConsoleEmailProvider()


def get_sms_provider() -> SMSProvider:
    """Return configured SMSProvider."""
    settings = get_settings()
    if settings.sms_provider == "msg91":
        return MSG91Provider(settings)
    return _console_sms


def get_console_sms_provider() -> ConsoleSMSProvider:
    """Return shared ConsoleSMSProvider instance for test assertions."""
    return _console_sms


def get_email_provider() -> EmailProvider:
    """Return configured EmailProvider."""
    return _console_email
