"""Text to speech (GH-52; D-009, D-010, D-020, PATTERN-012).

Sentences, a normalizer to speakable Romanian, the Azure REST provider and the
metered call: the global cap before, one `tts` usage_ledger row after (units =
characters). Only guarded reply text reaches here; audio is never stored or logged.
"""

import os
import re
from collections.abc import Mapping
from typing import Protocol
from xml.sax.saxutils import escape

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.usage.ledger import (
    daily_cap_eur,
    estimate_cost_eur,
    record,
    spent_today_eur,
    unit_price_eur,
)

PRICE_VARIABLE = "PRICE_AZURE_TTS_EUR_PER_1M_CHARS"
DEFAULT_VOICE = "ro-RO-AlinaNeural"
AZURE_TIMEOUT_SECONDS = 15
OUTPUT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"


class TtsProvider(Protocol):
    provider: str
    mime_type: str

    async def synthesize(self, text: str) -> bytes: ...


class AzureTtsProvider:
    provider = "azure"
    mime_type = "audio/mpeg"

    def __init__(self, key: str, region: str, voice: str) -> None:
        self._key = key
        self._url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        self._voice = voice

    async def synthesize(self, text: str) -> bytes:
        ssml = (
            "<speak version='1.0' xml:lang='ro-RO'>"
            f"<voice name='{escape(self._voice)}'>{escape(text)}</voice></speak>"
        )
        async with httpx.AsyncClient(timeout=AZURE_TIMEOUT_SECONDS) as client:
            response = await client.post(
                self._url,
                content=ssml.encode(),
                headers={
                    "Ocp-Apim-Subscription-Key": self._key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": OUTPUT_FORMAT,
                    "User-Agent": "shopy",
                },
            )
        if response.status_code != 200:
            raise RuntimeError(f"azure tts ({response.status_code})")
        return response.content


async def metered_synthesize(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    provider: TtsProvider,
    user_id: int,
    text: str,
    env: Mapping[str, str] = os.environ,
) -> bytes | None:
    """The audio, or None at the global cap (no call). `ConfigError` on a bad price."""
    price = unit_price_eur(env, PRICE_VARIABLE)
    cap = daily_cap_eur(env)
    async with sessionmaker() as session:
        if await spent_today_eur(session) >= cap:
            return None
    audio = await provider.synthesize(text)
    async with sessionmaker() as ledger, ledger.begin():
        await record(
            ledger,
            provider=provider.provider,
            operation="tts",
            units=len(text),
            estimated_cost_eur=estimate_cost_eur(len(text), price),
            user_id=user_id,
        )
    return audio


# --- sentences and the normalizer -----------------------------------------------------


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?…])\s+", text.strip()) if s]


_UNITS = [
    "zero", "unu", "doi", "trei", "patru", "cinci", "șase", "șapte", "opt", "nouă",
    "zece", "unsprezece", "doisprezece", "treisprezece", "paisprezece",
    "cincisprezece", "șaisprezece", "șaptesprezece", "optsprezece", "nouăsprezece",
]  # fmt: skip
_TENS = [
    "", "", "douăzeci", "treizeci", "patruzeci", "cincizeci", "șaizeci",
    "șaptezeci", "optzeci", "nouăzeci",
]  # fmt: skip


def _below_100(n: int) -> str:
    if n < 20:
        return _UNITS[n]
    tens, unit = divmod(n, 10)
    return _TENS[tens] + (f" și {_UNITS[unit]}" if unit else "")


def _below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds == 1:
        parts.append("o sută")
    elif hundreds == 2:
        parts.append("două sute")
    elif hundreds:
        parts.append(f"{_below_100(hundreds)} sute")
    if rest or not hundreds:
        parts.append(_below_100(rest))
    return " ".join(parts)


def _feminine(words: str) -> str:
    return re.sub(r"\bdoi$", "două", re.sub(r"\bunu$", "una", words))


def _needs_de(n: int) -> bool:
    return n >= 20 and (n % 100 == 0 or n % 100 >= 20)


def number(n: int) -> str:
    """Romanian words for 0 ≤ n < 1 000 000 000 (masculine)."""
    if n >= 1_000_000:
        return str(n)
    thousands, rest = divmod(n, 1000)
    parts = []
    if thousands == 1:
        parts.append("o mie")
    elif thousands:
        de = " de" if _needs_de(thousands) else ""
        parts.append(f"{_feminine(_below_1000(thousands))}{de} mii")
    if rest or not thousands:
        parts.append(_below_1000(rest))
    return " ".join(parts)


def _count(n: int, one: str, many: str) -> str:
    if n == 1:
        return f"un {one}"
    return f"{number(n)}{' de' if _needs_de(n) else ''} {many}"


_UNIT_WORDS = {
    "cm": "centimetri",
    "mm": "milimetri",
    "kg": "kilograme",
    "g": "grame",
    "ml": "mililitri",
    "l": "litri",
}


def _price(match: re.Match[str]) -> str:
    lei = int(match[1])
    bani = int((match[2] or "0").ljust(2, "0"))
    spoken = _count(lei, "leu", "lei")
    if bani:
        spoken += f" și {_count(bani, 'ban', 'bani')}"
    return spoken


def normalize(text: str) -> str:
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text)  # 1.299 → 1299
    text = re.sub(r"\b(\d+)(?:,(\d{1,2}))?\s*(?:lei|RON)\b", _price, text)
    text = re.sub(
        r"\b(\d+)\s*(cm|mm|kg|g|ml|l)\b",
        lambda m: _count(int(m[1]), _UNIT_WORDS[m[2]], _UNIT_WORDS[m[2]]),
        text,
    )
    text = re.sub(r"\b(\d+)\s*%", lambda m: f"{number(int(m[1]))} la sută", text)
    text = re.sub(
        r"\b(\d+),(\d+)\b",
        lambda m: f"{number(int(m[1]))} virgulă {number(int(m[2]))}",
        text,
    )
    return re.sub(r"\b\d+\b", lambda m: number(int(m[0])), text)


def provider_from_env(env: Mapping[str, str]) -> TtsProvider | None:
    key = env.get("AZURE_SPEECH_KEY", "").strip()
    region = env.get("AZURE_SPEECH_REGION", "").strip()
    if not key or not region or key == "change-me":
        return None
    voice = env.get("TTS_VOICE", "").strip() or DEFAULT_VOICE
    return AzureTtsProvider(key, region, voice)
