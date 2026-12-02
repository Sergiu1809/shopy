"""Speech to text (GH-51; D-009, D-019, D-020, PATTERN-011, PATTERN-012).

The OpenAI provider's request shape and error masking with a fake client; the metered
call (one `stt` ledger row: units = ceil seconds, cost = seconds × price / 60); the
widened ledger CHECK at head.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx2
import openai
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.metered import LimitReached
from app.usage.ledger import ConfigError
from app.voice.stt import (
    PRICE_VARIABLE,
    OpenAISttProvider,
    SttError,
    metered_transcribe,
)
from tests.conftest import fetch
from tests.indexing_data import ENV, add_ledger, ledger_rows
from tests.llm_data import make_user
from tests.stubs import StubSttProvider

Sessionmaker = async_sessionmaker[AsyncSession]
STT_ENV = {**ENV, "STT_MODEL": "stt-test-model", PRICE_VARIABLE: "0.006"}


class FakeTranscriptions:
    def __init__(self, fail_with: BaseException | None = None) -> None:
        self.kwargs: list[dict[str, Any]] = []
        self.fail_with = fail_with

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs.append(kwargs)
        if self.fail_with is not None:
            raise self.fail_with

        class Result:
            text = "  Vreau un hanorac.  "

        return Result()


class FakeClient:
    def __init__(self, transcriptions: FakeTranscriptions) -> None:
        class Audio:
            pass

        self.audio = Audio()
        self.audio.transcriptions = transcriptions  # type: ignore[attr-defined]


async def test_request_shape() -> None:
    fake = FakeTranscriptions()
    provider = OpenAISttProvider(
        api_key="k",
        model="stt-test-model",
        client=FakeClient(fake),  # type: ignore[arg-type]
    )

    text = await provider.transcribe(b"\x00\x01audio", "audio/webm")

    assert text == "  Vreau un hanorac.  "
    [kwargs] = fake.kwargs
    assert kwargs["model"] == "stt-test-model"
    assert kwargs["language"] == "ro"
    name, data, mime = kwargs["file"]
    assert data == b"\x00\x01audio"
    assert mime == "audio/webm"
    assert name.endswith(".webm")


async def test_error_is_masked() -> None:
    request = httpx2.Request("POST", "https://api.openai.com/v1/audio/transcriptions")
    response = httpx2.Response(401, request=request)
    error = openai.AuthenticationError(
        "Incorrect API key provided: sk-secret", response=response, body=None
    )
    provider = OpenAISttProvider(
        api_key="k",
        model="m",
        client=FakeClient(FakeTranscriptions(error)),  # type: ignore[arg-type]
    )

    with pytest.raises(SttError) as caught:
        await provider.transcribe(b"a", "audio/mp4")

    assert "sk-secret" not in str(caught.value)
    assert "401" in str(caught.value)


async def test_metered_row(indexing_sessionmaker: Sessionmaker) -> None:
    sm = indexing_sessionmaker
    user_id = await make_user(sm)
    stt = StubSttProvider("Salut")

    text = await metered_transcribe(
        sm,
        provider=stt,
        user_id=user_id,
        audio=b"abc",
        mime_type="audio/mp4",
        duration_ms=2500,
        env=STT_ENV,
    )

    assert text == "Salut"
    assert stt.calls == [(b"abc", "audio/mp4")]
    [row] = await ledger_rows(sm)
    assert (row.user_id, row.provider, row.operation, row.units) == (
        user_id,
        "openai",
        "stt",
        3,
    )
    assert row.estimated_cost_eur == Decimal("0.00030000")  # 3 s × 0.006 / 60


async def test_row_kept_for_empty_transcript(
    indexing_sessionmaker: Sessionmaker,
) -> None:
    sm = indexing_sessionmaker
    user_id = await make_user(sm)

    text = await metered_transcribe(
        sm,
        provider=StubSttProvider("   "),
        user_id=user_id,
        audio=b"abc",
        mime_type="audio/mp4",
        duration_ms=1000,
        env=STT_ENV,
    )

    assert isinstance(text, str)
    assert text.strip() == ""
    assert [r.operation for r in await ledger_rows(sm)] == ["stt"]


async def test_missing_price_no_call(indexing_sessionmaker: Sessionmaker) -> None:
    sm = indexing_sessionmaker
    user_id = await make_user(sm)
    stt = StubSttProvider()
    env = {k: v for k, v in STT_ENV.items() if k != PRICE_VARIABLE}

    with pytest.raises(ConfigError):
        await metered_transcribe(
            sm,
            provider=stt,
            user_id=user_id,
            audio=b"a",
            mime_type="audio/mp4",
            duration_ms=1000,
            env=env,
        )

    assert stt.calls == []


async def test_global_cap_no_call(indexing_sessionmaker: Sessionmaker) -> None:
    sm = indexing_sessionmaker
    user_id = await make_user(sm)
    await add_ledger(sm, "1.00")
    stt = StubSttProvider()

    result = await metered_transcribe(
        sm,
        provider=stt,
        user_id=user_id,
        audio=b"a",
        mime_type="audio/mp4",
        duration_ms=1000,
        env=STT_ENV,
    )

    assert isinstance(result, LimitReached)
    assert stt.calls == []


def test_head_operation_check(migrated_url: str) -> None:
    [row] = fetch(
        migrated_url,
        "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint"
        " WHERE conname = 'ck_usage_ledger_operation'",
    )
    assert row.definition == (
        "CHECK ((operation = ANY (ARRAY['embedding'::text, 'llm_input'::text,"
        " 'llm_output'::text, 'stt'::text, 'tts'::text])))"
    )


def test_non_latin_transcript_counts_as_empty() -> None:
    from app.voice.stt import looks_foreign

    assert looks_foreign("Продолжение следует")
    assert looks_foreign("ご視聴ありがとうございました")
    assert not looks_foreign("Vreau un hanorac negru, mărimea L.")
    assert not looks_foreign("  ")
