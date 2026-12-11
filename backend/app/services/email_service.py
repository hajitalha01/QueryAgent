"""
Email delivery for OTP codes.

Backends (EMAIL_BACKEND):
  smtp     real delivery through the configured SMTP server
  console  prints the email to the server console. DEVELOPMENT ONLY, refused in production
  auto     smtp when SMTP_HOST + SMTP_FROM_EMAIL are set, otherwise console (development only)

Nothing here ever logs the OTP unless the console backend is used explicitly in development.
"""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from app.core.config import settings

logger = logging.getLogger("queryagent.email")


class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered."""


def resolve_backend() -> str:
    choice = settings.EMAIL_BACKEND.strip().lower()

    if choice == "auto":
        return "smtp" if settings.smtp_configured else "console"

    return choice


def email_delivery_available() -> bool:
    """True when an OTP email can actually be delivered in this configuration."""
    backend = resolve_backend()

    if backend == "smtp":
        return settings.smtp_configured

    return backend == "console" and not settings.is_production


def _send_smtp(message: EmailMessage) -> None:
    if not settings.smtp_configured:
        raise EmailDeliveryError(
            "SMTP is not configured (set SMTP_HOST and SMTP_FROM_EMAIL)"
        )

    try:
        if settings.SMTP_USE_SSL:
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                settings.SMTP_HOST,
                settings.SMTP_PORT,
                timeout=settings.SMTP_TIMEOUT_SECONDS,
                context=ssl.create_default_context()
            )
        else:
            server = smtplib.SMTP(
                settings.SMTP_HOST,
                settings.SMTP_PORT,
                timeout=settings.SMTP_TIMEOUT_SECONDS
            )

        with server:
            server.ehlo()

            if settings.SMTP_USE_TLS and not settings.SMTP_USE_SSL:
                server.starttls(context=ssl.create_default_context())
                server.ehlo()

            if settings.SMTP_USERNAME:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")

            server.send_message(message)

    except (smtplib.SMTPException, OSError) as exc:
        raise EmailDeliveryError(
            f"SMTP delivery failed: {type(exc).__name__}"
        ) from exc


def send_email(
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None
) -> None:
    backend = resolve_backend()

    if backend == "console":
        if settings.is_production:
            raise EmailDeliveryError(
                "The console email backend is disabled in production. Configure SMTP."
            )

        logger.warning(
            "DEVELOPMENT EMAIL (console backend, nothing was sent)\n"
            "To: %s\nSubject: %s\n\n%s",
            to_email,
            subject,
            text_body
        )
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr(
        (settings.SMTP_FROM_NAME, settings.SMTP_FROM_EMAIL or "")
    )
    message["To"] = to_email
    message.set_content(text_body)

    if html_body:
        message.add_alternative(html_body, subtype="html")

    _send_smtp(message)


def send_otp_email(
    to_email: str,
    full_name: str,
    otp: str,
    expires_in_minutes: int
) -> None:
    app_name = settings.APP_NAME

    text_body = (
        f"Hello {full_name},\n\n"
        f"Your {app_name} verification code is: {otp}\n\n"
        f"It expires in {expires_in_minutes} minutes and can be used only once.\n"
        "If you did not request a password reset, you can ignore this email. "
        "Your password will not change.\n\n"
        f"- {app_name}\n"
    )

    html_body = (
        '<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;'
        'color:#111827">'
        f"<h2>{app_name} password reset</h2>"
        f"<p>Hello {_escape(full_name)},</p>"
        "<p>Use this verification code to reset your password:</p>"
        '<p style="font-size:32px;letter-spacing:8px;font-weight:700;'
        f'background:#F1F5F9;padding:16px;text-align:center;border-radius:8px">{otp}</p>'
        f"<p>It expires in {expires_in_minutes} minutes and can be used only once.</p>"
        '<p style="color:#6B7280;font-size:13px">If you did not request this, '
        "ignore this email. Your password will not change.</p></div>"
    )

    send_email(
        to_email,
        f"Your {app_name} verification code",
        text_body,
        html_body
    )


def _escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
