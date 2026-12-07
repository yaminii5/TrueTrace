"""Swappable SMS and Email notification providers (Console for dev/CI, MSG91/SMTP for prod)."""

import html
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import parseaddr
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


class SMTPEmailProvider:
    """Production SMTP email provider supporting STARTTLS (587) and SSL (465)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _validate_config(self) -> str:
        from_addr = (self._settings.smtp_from or self._settings.smtp_user).strip()
        if not self._settings.smtp_host.strip() or not from_addr:
            raise RuntimeError("SMTP configuration incomplete: SMTP_HOST and SMTP_FROM required")
        return from_addr

    def _send_message(
        self,
        *,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> None:
        from_addr = self._validate_config()
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to_email.strip()
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        host = self._settings.smtp_host.strip()
        port = self._settings.smtp_port
        tls_context = ssl.create_default_context()

        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15.0, context=tls_context) as client:
                if self._settings.smtp_user and self._settings.smtp_password:
                    client.login(self._settings.smtp_user, self._settings.smtp_password)
                client.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15.0) as client:
                client.ehlo()
                if self._settings.smtp_use_tls:
                    client.starttls(context=tls_context)
                    client.ehlo()
                if self._settings.smtp_user and self._settings.smtp_password:
                    client.login(self._settings.smtp_user, self._settings.smtp_password)
                client.send_message(msg)

    def _brand_label(self) -> str:
        display_name, _ = parseaddr(self._settings.smtp_from)
        return display_name.strip() or self._settings.app_name

    def _render_branded_html(
        self,
        *,
        preheader: str,
        badge: str,
        heading: str,
        intro: str,
        cta_label: str,
        action_url: str,
        note: str,
        footer_note: str,
    ) -> str:
        brand = html.escape(self._brand_label())
        safe_url = html.escape(action_url, quote=True)
        return (
            "<!DOCTYPE html>"
            '<html lang="en">'
            '<head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1.0">'
            f"<title>{html.escape(heading)}</title></head>"
            '<body style="margin:0;padding:0;background-color:#f6f8fb;'
            "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;"
            'color:#0a1628;">'
            '<div style="display:none;max-height:0;overflow:hidden;opacity:0;">'
            f"{html.escape(preheader)}</div>"
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="background-color:#f6f8fb;padding:32px 16px;">'
            '<tr><td align="center">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="max-width:560px;background-color:#ffffff;border:1px solid #dbe4ef;'
            'border-radius:12px;overflow:hidden;">'
            '<tr><td style="background:#0d4f44;'
            'background-image:linear-gradient(135deg,#0a1628,#0d4f44);padding:24px 32px;">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            '<td style="font-size:18px;font-weight:700;color:#ffffff;letter-spacing:-0.01em;">'
            f"{brand}</td>"
            '<td align="right">'
            '<span style="display:inline-block;padding:4px 10px;border-radius:999px;'
            "background-color:rgba(215,169,79,0.18);border:1px solid #d7a94f;"
            'color:#f6e2b3;font-size:11px;font-weight:600;letter-spacing:0.06em;">'
            f"{html.escape(badge)}</span></td>"
            "</tr></table></td></tr>"
            '<tr><td style="padding:32px 32px 24px 32px;">'
            '<h1 style="margin:0 0 12px 0;font-size:22px;line-height:1.3;font-weight:700;'
            f'color:#0a1628;">{html.escape(heading)}</h1>'
            '<p style="margin:0 0 24px 0;font-size:15px;line-height:1.6;color:#4b5768;">'
            f"{html.escape(intro)}</p>"
            '<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 24px 0;">'
            '<tr><td align="center" style="border-radius:8px;background-color:#0d4f44;">'
            f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer" '
            'style="display:inline-block;padding:13px 26px;font-size:15px;font-weight:600;'
            f'color:#ffffff;text-decoration:none;border-radius:8px;">{html.escape(cta_label)}</a>'
            "</td></tr></table>"
            '<div style="background-color:#f1f5fb;border-left:3px solid #17846f;'
            'padding:12px 16px;border-radius:6px;margin:0 0 22px 0;'
            f'font-size:13px;line-height:1.5;color:#334155;">{html.escape(note)}</div>'
            '<p style="margin:0 0 6px 0;font-size:12px;font-weight:600;color:#7b8798;'
            'text-transform:uppercase;letter-spacing:0.04em;">Direct Link</p>'
            '<p style="margin:0;padding:10px 12px;background-color:#f8fafc;'
            "border:1px solid #e2e8f0;border-radius:6px;font-family:'SFMono-Regular',Consolas,"
            'monospace;font-size:12px;line-height:1.5;color:#4b5768;word-break:break-all;">'
            f'<a href="{safe_url}" style="color:#0d4f44;text-decoration:none;">{safe_url}</a></p>'
            "</td></tr>"
            '<tr><td style="padding:18px 32px;background-color:#f8fafc;'
            'border-top:1px solid #e2e8f0;font-size:12px;line-height:1.5;color:#7b8798;">'
            f"{html.escape(footer_note)}</td></tr>"
            "</table></td></tr></table></body></html>"
        )

    def send_invite(self, *, email: str, invite_url: str) -> None:
        brand = self._brand_label()
        subject = f"You're invited to join {brand}"
        text_body = (
            f"You have been invited to join {brand}.\n\n"
            f"Activate your account and set your password using this link (valid for 7 days):\n"
            f"{invite_url}\n\n"
            "If you were not expecting this invitation, you can safely ignore this email.\n"
        )
        html_body = self._render_branded_html(
            preheader=f"Activate your {brand} account and set your password.",
            badge="INVITATION",
            heading=f"Welcome to {brand}",
            intro=(
                f"Your organization has invited you to join {brand}. "
                "Activate your account and set your password to get started."
            ),
            cta_label="Activate Account",
            action_url=invite_url,
            note="This single-use activation link expires in 7 days.",
            footer_note=(
                "If you were not expecting this invitation, you can safely ignore this email."
            ),
        )
        self._send_message(
            to_email=email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
        logger.info("SMTPEmailProvider invite email dispatched")

    def send_password_reset(self, *, email: str, reset_url: str) -> None:
        brand = self._brand_label()
        subject = f"{brand} — Reset your password"
        text_body = (
            f"A password reset was requested for your {brand} account.\n\n"
            f"Reset your password using this single-use link (valid for 1 hour):\n"
            f"{reset_url}\n\n"
            "If you did not request this reset, you can safely ignore this email.\n"
        )
        html_body = self._render_branded_html(
            preheader=f"Reset your {brand} password (single-use link valid for 1 hour).",
            badge="SECURITY",
            heading="Reset your password",
            intro=(
                f"We received a request to reset the password for your {brand} account. "
                "Click the button below to choose a new password."
            ),
            cta_label="Reset Password",
            action_url=reset_url,
            note="For your security, this single-use link expires in 1 hour.",
            footer_note=(
                "If you did not request a password reset, no action is needed and your "
                "password remains unchanged."
            ),
        )
        self._send_message(
            to_email=email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
        logger.info("SMTPEmailProvider password reset email dispatched")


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
    """Return configured EmailProvider (`console` or `smtp`)."""
    settings = get_settings()
    if settings.email_provider == "smtp":
        return SMTPEmailProvider(settings)
    return _console_email
