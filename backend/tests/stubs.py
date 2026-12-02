"""Test doubles for paid providers (PATTERN-012): tests inject them, no env picks."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.indexing.embeddings import EMBEDDING_DIM, EmbeddingResult

MODEL = "text-embedding-3-small"
LLM_MODEL = "claude-haiku-5-5"


def stub_vector(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """A deterministic vector from the text's SHA-256; different texts differ."""
    digest = hashlib.sha256(text.encode()).digest()
    return [((digest[i % len(digest)] + i) % 251) / 256 for i in range(dim)]


class StubEmbeddingProvider:
    """Records every call's texts; returns deterministic vectors, never calls out.

    `fail_with` is raised after the call is recorded (a provider error); `gate` holds
    the call open until it is set; `dim` other than 1536 returns wrong-size vectors.
    `aliases` maps a sent text to the text whose vector it gets (GH-14 N10), so a
    query can land on a chosen chunk; `calls` still records the text as sent.
    """

    provider: str = "openai"

    def __init__(
        self,
        *,
        model: str = MODEL,
        total_tokens: int = 100,
        dim: int = EMBEDDING_DIM,
        fail_with: BaseException | None = None,
        gate: asyncio.Event | None = None,
        aliases: Mapping[str, str] | None = None,
    ) -> None:
        self.model = model
        self.total_tokens = total_tokens
        self.dim = dim
        self.fail_with = fail_with
        self.gate = gate
        self.aliases = dict(aliases or {})
        self.calls: list[list[str]] = []

    @property
    def texts(self) -> list[str]:
        """Every text sent, over all calls."""
        return [text for call in self.calls for text in call]

    async def embed(self, texts: Sequence[str]) -> EmbeddingResult:
        self.calls.append(list(texts))
        if self.gate is not None:
            await self.gate.wait()
        if self.fail_with is not None:
            raise self.fail_with
        return EmbeddingResult(
            vectors=[
                stub_vector(self.aliases.get(text, text), self.dim) for text in texts
            ],
            total_tokens=self.total_tokens,
        )


# --- GH-20: the LLM (PATTERN-012) -----------------------------------------------------


@dataclass(frozen=True)
class LlmCall:
    """The arguments of one `stream(...)` call, as the stub received them."""

    system: str
    messages: list[Any]
    tools: list[Any]
    max_tokens: int
    output_format: Any = None  # GH-21 A3: None when the caller did not send one
    tool_choice: Any = None


class StubLlmProvider:
    """A scripted `LlmProvider`: never calls out, records every call.

    Each call plays the next turn of the script; calls past the end replay the last
    turn. A turn is a sequence of stream items (`TextDelta`, `UsageReport`,
    `LlmResult`, built by the test) in which an exception is raised where it stands,
    so a stream can fail before any item, after a usage report or partway through.
    `gate` holds every call open before its first item. The stub imports nothing from
    `app.agent`, so it loads before the agent package exists.
    """

    provider: str = "anthropic"

    def __init__(
        self,
        *turns: Sequence[Any],
        model: str = LLM_MODEL,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.model = model
        self.turns = [list(turn) for turn in turns] or [[]]
        self.gate = gate
        self.calls: list[LlmCall] = []
        self.unfinished = 0  # streams that raised or were closed before their end

    def stream(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        max_tokens: int,
        output_format: Mapping[str, Any] | None = None,
        tool_choice: Mapping[str, Any] | None = None,
    ) -> AsyncIterator[Any]:
        self.calls.append(
            LlmCall(
                system,
                list(messages),
                list(tools),
                max_tokens,
                output_format=output_format,
                tool_choice=tool_choice,
            )
        )
        turn = self.turns[min(len(self.calls), len(self.turns)) - 1]
        return self._play(turn)

    async def _play(self, turn: Sequence[Any]) -> AsyncIterator[Any]:
        finished = False
        try:
            if self.gate is not None:
                await self.gate.wait()
            for item in turn:
                if isinstance(item, BaseException):
                    raise item
                yield item
            finished = True
        finally:
            if not finished:
                self.unfinished += 1


# --- GH-33: payments ----------------------------------------------------------------


class StubPaymentsProvider:
    """A test-mode Stripe double (PATTERN-012): records calls, never calls out.

    `setup_intents` maps a SetupIntent id to what `retrieve_setup_intent_card`
    returns; `fail_with` is raised by every call after it is recorded.
    """

    def __init__(self, *, fail_with: BaseException | None = None) -> None:
        from app.payments import PaymentIntentInfo, SetupIntentCard

        self.fail_with = fail_with
        self.calls: list[tuple[str, Any]] = []
        self.setup_intents: dict[str, SetupIntentCard] = {}
        # GH-37: the status a new PaymentIntent gets; `decline` raises PaymentDeclined.
        self.intent_status = "succeeded"
        self.decline = False
        self.payment_intents: dict[str, PaymentIntentInfo] = {}  # by idempotency key
        # GH-38: refunds by idempotency key; `refund_error` is raised after recording.
        self.refunds: dict[str, Any] = {}
        self.refund_error: BaseException | None = None
        self._customers = 0
        self._intents = 0
        self._cards = 0

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def _record(self, name: str, arg: Any) -> None:
        self.calls.append((name, arg))
        if self.fail_with is not None:
            raise self.fail_with

    async def create_customer(self, *, user_id: int) -> str:
        self._record("create_customer", user_id)
        self._customers += 1
        return f"cus_test{self._customers}"

    async def create_setup_intent(self, customer_id: str) -> Any:
        from app.payments import SetupIntentInfo

        self._record("create_setup_intent", customer_id)
        self._intents += 1
        return SetupIntentInfo(
            id=f"seti_test{self._intents}",
            client_secret=f"seti_test{self._intents}_secret_stub",
        )

    async def retrieve_setup_intent_card(self, setup_intent_id: str) -> Any:
        self._record("retrieve_setup_intent_card", setup_intent_id)
        if setup_intent_id not in self.setup_intents:
            from app.payments import PaymentsError

            raise PaymentsError("No such SetupIntent.")
        return self.setup_intents[setup_intent_id]

    async def detach(self, payment_method_id: str) -> None:
        self._record("detach", payment_method_id)

    async def attach_test_card(self, customer_id: str) -> Any:
        from app.payments import CardInfo

        self._record("attach_test_card", customer_id)
        self._cards += 1
        return CardInfo(
            payment_method_id=f"pm_test_seed{self._cards}",
            brand="visa",
            last4="4242",
            exp_month=12,
            exp_year=2034,
        )

    async def create_payment_intent(
        self,
        *,
        amount_minor: int,
        customer_id: str | None,
        payment_method_id: str,
        idempotency_key: str,
        order_id: int,
        proposal_id: int,
    ) -> Any:
        """GH-37: the same key returns the same PaymentIntent, as Stripe does."""
        from app.payments import PaymentDeclined, PaymentIntentInfo

        self._record(
            "create_payment_intent",
            {
                "amount_minor": amount_minor,
                "currency": "ron",
                "customer_id": customer_id,
                "payment_method_id": payment_method_id,
                "idempotency_key": idempotency_key,
                "order_id": order_id,
                "proposal_id": proposal_id,
            },
        )
        if self.decline:
            raise PaymentDeclined("Stripe declined the card (CardError).")
        if idempotency_key not in self.payment_intents:
            n = len(self.payment_intents) + 1
            secret = (
                f"pi_test{n}_secret_stub"
                if self.intent_status == "requires_action"
                else None
            )
            self.payment_intents[idempotency_key] = PaymentIntentInfo(
                id=f"pi_test{n}", status=self.intent_status, client_secret=secret
            )
        return self.payment_intents[idempotency_key]

    async def create_refund(
        self, *, payment_intent_id: str, idempotency_key: str, order_id: int
    ) -> Any:
        """GH-38: the same key returns the same refund, as Stripe does."""
        from app.payments import RefundInfo

        self._record(
            "create_refund",
            {
                "payment_intent_id": payment_intent_id,
                "idempotency_key": idempotency_key,
                "order_id": order_id,
            },
        )
        if self.refund_error is not None:
            raise self.refund_error
        if idempotency_key not in self.refunds:
            n = len(self.refunds) + 1
            self.refunds[idempotency_key] = RefundInfo(
                id=f"re_test{n}", status="succeeded"
            )
        return self.refunds[idempotency_key]


# --- GH-37: mail (PATTERN-012) --------------------------------------------------------


@dataclass(frozen=True)
class SentMail:
    to: str
    subject: str
    text: str


class StubMailProvider:
    """Records every message; `fail_with` is raised instead of sending."""

    def __init__(self, *, fail_with: BaseException | None = None) -> None:
        self.fail_with = fail_with
        self.sent: list[SentMail] = []

    async def send(self, *, to: str, subject: str, text: str) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(SentMail(to, subject, text))


# --- GH-51: speech to text (PATTERN-012) ----------------------------------------------


class StubSttProvider:
    """Records (audio, mime_type) per call; returns `text`; `fail_with` is raised."""

    provider: str = "openai"

    def __init__(
        self,
        text: str = "Vreau un hanorac negru.",
        *,
        model: str = "stt-test-model",
        fail_with: BaseException | None = None,
    ) -> None:
        self.text = text
        self.model = model
        self.fail_with = fail_with
        self.calls: list[tuple[bytes, str]] = []

    async def transcribe(self, audio: bytes, mime_type: str) -> str:
        self.calls.append((audio, mime_type))
        if self.fail_with is not None:
            raise self.fail_with
        return self.text


class StubTtsProvider:
    """GH-52: records each text; returns b"mp3:" + text; `hang` blocks forever after
    `hang_after` calls (set `started` first)."""

    provider: str = "azure"
    mime_type: str = "audio/mpeg"

    def __init__(self, *, hang_after: int | None = None) -> None:
        import asyncio

        self.calls: list[str] = []
        self.hang_after = hang_after
        self.hanging = asyncio.Event()

    async def synthesize(self, text: str) -> bytes:
        import asyncio

        if self.hang_after is not None and len(self.calls) >= self.hang_after:
            self.hanging.set()
            await asyncio.Event().wait()
        self.calls.append(text)
        return b"mp3:" + text.encode()
