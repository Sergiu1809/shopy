"""The query embedding of a search: per-session cache, cost gate, ledger row
(GH-14 B4, B5; PATTERN-011, PATTERN-012, PATTERN-018; D-018, D-019).

A cache hit is served first and costs nothing. A miss checks the configuration and
the daily cap, makes one paid call, and commits its ledger row in a session of its
own at once. When no paid call is allowed, a typed error says why and nothing is
called. Messages name a variable, never its value.
"""

import re
import unicodedata
from collections import OrderedDict
from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.indexing.embeddings import EmbeddingProvider, check_vectors
from app.usage.ledger import (
    ConfigError,
    CostCapReached,
    daily_cap_eur,
    estimate_cost_eur,
    record,
    spent_today_eur,
    unit_price_eur,
)

CACHE_SIZE = 100
# The same variable the reindex worker reads (worker/process.py).
PRICE_VARIABLE = "PRICE_OPENAI_EMBEDDING_EUR_PER_1M_TOKENS"

_WHITESPACE = re.compile(r"\s+")


class SearchConfigError(ConfigError):
    """No paid call: the model, the key, the price or the cap is unset or invalid."""


def normalize_query(text: str) -> str:
    """NFC, trimmed, whitespace collapsed; case kept (B5)."""
    return _WHITESPACE.sub(" ", unicodedata.normalize("NFC", text)).strip()


class QueryEmbeddingCache:
    """An LRU of query vectors for one assistant session; the caller owns it (D-018).

    Keys are `(model, text)`; the caller passes the normalized text. No locks: one
    session's turns run one after another.
    """

    def __init__(self, max_entries: int = CACHE_SIZE) -> None:
        self._max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str], list[float]] = OrderedDict()

    def get(self, model: str, text: str) -> list[float] | None:
        vector = self._entries.get((model, text))
        if vector is not None:
            self._entries.move_to_end((model, text))
        return vector

    def put(self, model: str, text: str, vector: list[float]) -> None:
        self._entries[(model, text)] = vector
        self._entries.move_to_end((model, text))
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)


async def embed_query(
    sessionmaker: async_sessionmaker[AsyncSession],
    text: str,
    *,
    provider: EmbeddingProvider,
    env: Mapping[str, str],
    cache: QueryEmbeddingCache | None = None,
    user_id: int | None = None,
) -> list[float]:
    """The vector of a normalized query: from the cache, or one paid call."""
    if cache is not None and (hit := cache.get(provider.model, text)) is not None:
        return hit

    # The first problem wins: model, key, price, cap (A6).
    if not env.get("EMBEDDING_MODEL", "").strip():
        raise SearchConfigError("EMBEDDING_MODEL is not set")
    if not env.get("OPENAI_API_KEY", "").strip():
        raise SearchConfigError("OPENAI_API_KEY is not set")
    try:
        price_per_1m = unit_price_eur(env, PRICE_VARIABLE)
        cap = daily_cap_eur(env)
    except ConfigError as exc:
        raise SearchConfigError(str(exc)) from None

    async with sessionmaker() as session:
        spent = await spent_today_eur(session)
    if spent >= cap:
        raise CostCapReached("daily cost cap reached")

    # A provider error propagates: the call did not complete, so no row (A13).
    result = await provider.embed([text])
    async with sessionmaker() as ledger, ledger.begin():
        await record(
            ledger,
            provider=provider.provider,
            operation="embedding",
            units=result.total_tokens,
            estimated_cost_eur=estimate_cost_eur(result.total_tokens, price_per_1m),
            user_id=user_id,
        )
    check_vectors(result, 1)  # a wrong size fails after its row is written
    vector = result.vectors[0]
    if cache is not None:
        cache.put(provider.model, text, vector)
    return vector
