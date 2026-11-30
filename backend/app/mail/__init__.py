"""Mail providers (GH-37 A1, A5; PATTERN-012): an interface and SMTP.

Locally SMTP goes to Mailpit; the production provider is P7. `mail_from_env` builds
the SMTP provider only for `MAIL_PROVIDER=smtp` (then `MAIL_FROM`, `SMTP_HOST` and
`SMTP_PORT` are required) and returns None otherwise: no mail is sent, the caller
logs it. The standard library's `smtplib` is synchronous, so a send runs in a
worker thread. Tests inject a stub (`tests/stubs.py`); a real SMTP connection
fails a test (PATTERN-019).
"""

from __future__ import annotations

import asyncio
import smtplib
from collections.abc import Mapping
from email.message import EmailMessage
from typing import Protocol

SMTP_TIMEOUT_S = 10


class MailError(Exception):
    """A failed send; the message never quotes the server."""


class MailProvider(Protocol):
    async def send(self, *, to: str, subject: str, text: str) -> None: ...


class SmtpMailProvider:
    def __init__(self, *, host: str, port: int, sender: str) -> None:
        self.host = host
        self.port = port
        self.sender = sender

    def _send(self, message: EmailMessage) -> None:
        with smtplib.SMTP(self.host, self.port, timeout=SMTP_TIMEOUT_S) as smtp:
            smtp.send_message(message)

    async def send(self, *, to: str, subject: str, text: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(text)
        try:
            await asyncio.to_thread(self._send, message)
        except (OSError, smtplib.SMTPException) as exc:
            raise MailError(f"SMTP send failed ({type(exc).__name__}).") from None


def mail_from_env(env: Mapping[str, str]) -> MailProvider | None:
    """SMTP for `MAIL_PROVIDER=smtp`; None otherwise. A missing setting fails."""
    if env.get("MAIL_PROVIDER", "").strip().lower() != "smtp":
        return None
    sender = env.get("MAIL_FROM", "").strip()
    host = env.get("SMTP_HOST", "").strip()
    port = env.get("SMTP_PORT", "").strip()
    if not sender or not host or not port.isdigit():
        raise RuntimeError(
            "MAIL_PROVIDER=smtp needs MAIL_FROM, SMTP_HOST and a numeric SMTP_PORT"
        )
    return SmtpMailProvider(host=host, port=int(port), sender=sender)


__all__ = ["MailError", "MailProvider", "SmtpMailProvider", "mail_from_env"]
