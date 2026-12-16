"""Outgoing email over SMTP (any provider: Resend, Brevo, Amazon SES, ...)."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings

log = logging.getLogger(__name__)


def _send_sync(message: EmailMessage) -> None:
    s = get_settings()
    context = ssl.create_default_context()
    if s.smtp_port == 465:
        server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=context, timeout=20)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
    with server:
        if s.smtp_port != 465:
            server.starttls(context=context)
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(message)


async def send(to: str, subject: str, text: str) -> None:
    s = get_settings()
    if not s.smtp_host:
        if s.environment != "production":
            # Development only: print the message so reset links can be used without a mail provider.
            log.warning("SMTP not configured. Email for %s:\n%s", to, text)
        else:
            log.error("SMTP not configured; an email was not sent")
        return
    message = EmailMessage()
    message["From"] = s.email_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    await asyncio.to_thread(_send_sync, message)
