"""Speech to text (GH-51; D-009, D-019, D-020, PATTERN-011, PATTERN-012, PATTERN-019).

An interface, the OpenAI provider (`language="ro"`, model from `STT_MODEL`) and the
metered call: the global cap before, one `stt` usage_ledger row after (units = audio
seconds, rounded up). The audio is never stored or logged.
"""

import math
import os
import unicodedata
from collections.abc import Mapping
from decimal import Decimal
from typing import Protocol

import openai
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.metered import LimitReached
from app.agent.texts import LIMIT_REACHED
from app.usage.ledger import (
    COST_PLACES,
    ConfigError,
    daily_cap_eur,
    record,
    spent_today_eur,
    unit_price_eur,
)

OPENAI_TIMEOUT_SECONDS = 60
PRICE_VARIABLE = "PRICE_OPENAI_STT_EUR_PER_MINUTE"
_EXTENSIONS = {"audio/mp4": "mp4", "audio/webm": "webm"}


class SttError(Exception):
    """A failed transcription; the message never quotes the provider."""


class SttProvider(Protocol):
    provider: str  # the usage_ledger value
    model: str

    async def transcribe(self, audio: bytes, mime_type: str) -> str: ...


# Steers the model to Romanian and the store's words; it also lowers invented text
# from near-silence or echo (developer report, 2026-12-01).
STT_PROMPT = (
    "Conversație în limba română cu asistentul unui magazin online. Cuvinte "
    "frecvente: hanorac, tricou, adidași, geacă, mărimea S, M, L, XL, XXL, culoare, "
    "negru, coș, comandă, da, nu, Nike, Adidas, Under Armour, The North Face, Puma, "
    "fleece, CeraVe, Garnier, Philips, Samsung, Xiaomi, JBL, IKEA."
)


def looks_foreign(text: str) -> bool:
    """True when most letters are not Latin (a Romanian utterance never is)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    other = sum(1 for c in letters if "LATIN" not in unicodedata.name(c, ""))
    return other * 3 > len(letters)


class OpenAISttProvider:
    provider = "openai"

    def __init__(
        self, api_key: str, model: str, client: AsyncOpenAI | None = None
    ) -> None:
        self.model = model
        self._client = client or AsyncOpenAI(
            api_key=api_key, timeout=OPENAI_TIMEOUT_SECONDS
        )

    async def transcribe(self, audio: bytes, mime_type: str) -> str:
        name = f"utterance.{_EXTENSIONS.get(mime_type, 'bin')}"
        try:
            result = await self._client.audio.transcriptions.create(
                model=self.model,
                file=(name, audio, mime_type),
                language="ro",
                prompt=STT_PROMPT,
            )
        except openai.APIError as exc:
            status = getattr(exc, "status_code", None)
            suffix = f" ({status})" if status is not None else ""
            raise SttError(f"openai {type(exc).__name__}{suffix}") from None
        return "" if looks_foreign(result.text) else result.text


async def metered_transcribe(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    provider: SttProvider,
    user_id: int,
    audio: bytes,
    mime_type: str,
    duration_ms: int,
    env: Mapping[str, str] = os.environ,
) -> str | LimitReached:
    """The transcript, or `LimitReached` with no call; `ConfigError` when the model,
    the price or the cap is unset or invalid. The row is committed before return,
    also for an empty transcript."""
    if not env.get("STT_MODEL", "").strip():
        raise ConfigError("STT_MODEL is not set")
    price = unit_price_eur(env, PRICE_VARIABLE)
    cap = daily_cap_eur(env)
    async with sessionmaker() as session:
        if await spent_today_eur(session) >= cap:
            return LimitReached(text=LIMIT_REACHED)
    text = await provider.transcribe(audio, mime_type)
    seconds = math.ceil(duration_ms / 1000)
    cost = (Decimal(seconds) * price / 60).quantize(COST_PLACES)
    async with sessionmaker() as ledger, ledger.begin():
        await record(
            ledger,
            provider=provider.provider,
            operation="stt",
            units=seconds,
            estimated_cost_eur=cost,
            user_id=user_id,
        )
    return text
