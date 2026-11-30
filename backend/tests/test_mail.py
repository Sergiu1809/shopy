"""The mail provider (GH-37 A1, A5; PATTERN-012, PATTERN-019). No network: the SMTP
class is replaced by a recorder; the autouse guard fails a real connection."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any

import pytest

from app.mail import MailError, SmtpMailProvider, mail_from_env

SMTP_ENV = {
    "MAIL_PROVIDER": "smtp",
    "MAIL_FROM": "shop@example.test",
    "SMTP_HOST": "mailpit",
    "SMTP_PORT": "1025",
}


class FakeSmtp:
    sent: list[EmailMessage] = []
    opened: list[tuple[str, int]] = []
    fail = False

    def __init__(self, host: str, port: int, timeout: float) -> None:
        FakeSmtp.opened.append((host, port))

    def __enter__(self) -> FakeSmtp:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def send_message(self, message: EmailMessage) -> None:
        if FakeSmtp.fail:
            raise smtplib.SMTPServerDisconnected("secret server text")
        FakeSmtp.sent.append(message)


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSmtp]:
    FakeSmtp.sent, FakeSmtp.opened, FakeSmtp.fail = [], [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    return FakeSmtp


def test_no_provider_without_smtp() -> None:
    assert mail_from_env({}) is None
    assert mail_from_env({"MAIL_PROVIDER": ""}) is None


@pytest.mark.parametrize("missing", ["MAIL_FROM", "SMTP_HOST", "SMTP_PORT"])
def test_smtp_needs_its_settings(missing: str) -> None:
    env = {k: v for k, v in SMTP_ENV.items() if k != missing}
    with pytest.raises(RuntimeError):
        mail_from_env(env)


async def test_smtp_sends_plain_text(fake_smtp: type[FakeSmtp]) -> None:
    provider = mail_from_env(SMTP_ENV)
    assert isinstance(provider, SmtpMailProvider)

    await provider.send(to="ana@example.ro", subject="Comanda #1", text="Bună, Ana!")

    assert fake_smtp.opened == [("mailpit", 1025)]
    [message] = fake_smtp.sent
    assert message["From"] == "shop@example.test"
    assert message["To"] == "ana@example.ro"
    assert message["Subject"] == "Comanda #1"
    assert message.get_content().strip() == "Bună, Ana!"


async def test_smtp_errors_never_quote_the_server(fake_smtp: type[FakeSmtp]) -> None:
    fake_smtp.fail = True
    provider = mail_from_env(SMTP_ENV)
    assert provider is not None

    with pytest.raises(MailError) as caught:
        await provider.send(to="a@b.ro", subject="s", text="t")

    assert "secret" not in str(caught.value)


def test_real_smtp_is_guarded() -> None:
    with pytest.raises(pytest.fail.Exception):
        smtplib.SMTP("localhost", 1025)
