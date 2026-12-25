from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings

logger = logging.getLogger(__name__)


def _send_sync(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM_EMAIL or settings.SMTP_USER or "no-reply@localhost"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
        smtp.starttls()
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        smtp.send_message(msg)


async def send_email(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Never raises; returns whether it was sent.

    Without SMTP settings, development logs the message (so links can be
    copied from the console) and other environments only log a warning: reset
    and verification links are credentials and must not land in prod logs.
    """
    if not settings.SMTP_HOST:
        if settings.ENVIRONMENT == "development":
            logger.info("SMTP not configured; email to %s:\nSubject: %s\n%s", to, subject, body)
        else:
            logger.warning("SMTP not configured; could not send '%s' email", subject)
        return False
    try:
        await asyncio.to_thread(_send_sync, to, subject, body)
        return True
    except Exception:
        logger.exception("Failed to send '%s' email", subject)
        return False
