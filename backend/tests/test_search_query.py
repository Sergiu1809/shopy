"""The search input, query normalization and the embedding cache (GH-14 N4, B5, A11).

Pure: no database. `SearchQuery` is the service's only input (PATTERN-006); the
cache is the per-session LRU the caller passes in (D-018).
"""

from __future__ import annotations

import unicodedata
from typing import Any

import pytest
from pydantic import ValidationError

from app.search import SearchQuery
from app.search.embedding import CACHE_SIZE, QueryEmbeddingCache, normalize_query
from app.search.service import DEPTH, RRF_K, TS_CONFIG

INT4_MAX = 2_147_483_647
SLUGS = [
    "clothing",
    "laundry-and-cleaning",
    "cosmetics-and-personal-care",
    "small-electronics",
    "home",
]


def query(**fields: Any) -> SearchQuery:
    return SearchQuery(**{"query": "detergent", "store_id": 1, **fields})


# --- constants (N7: in code, no environment variable) -----------------------------


def test_constants() -> None:
    assert DEPTH == 100
    assert RRF_K == 60
    assert TS_CONFIG == "romanian_unaccent"
    assert CACHE_SIZE == 100


# --- SearchQuery: defaults and accepted values ------------------------------------


def test_defaults() -> None:
    q = SearchQuery(query="detergent", store_id=1)

    assert q.category is None
    assert q.brand is None
    assert q.attributes == {}
    assert q.max_price_minor is None
    assert q.in_stock_only is False
    assert q.limit == 10


def test_query_is_stripped() -> None:
    assert query(query="  detergent Ariel \n").query == "detergent Ariel"


@pytest.mark.parametrize("text", ["x", "a" * 500, "  " + "a" * 500 + "  "])
def test_query_length_accepted(text: str) -> None:
    assert len(query(query=text).query) <= 500


@pytest.mark.parametrize("slug", SLUGS)
def test_every_category_slug_is_accepted(slug: str) -> None:
    assert query(category=slug).category == slug


def test_full_query_is_accepted() -> None:
    q = query(
        category="clothing",
        brand="  Nike ",
        attributes={"size": "M", "spf": 30, "waterproof": True},
        max_price_minor=0,
        in_stock_only=True,
        limit=50,
    )

    assert q.brand == "Nike"
    assert q.max_price_minor == 0
    assert q.limit == 50
    # Types are kept: True is not 1, 30 is not "30" (JSON comparison, B2).
    assert q.attributes == {"size": "M", "spf": 30, "waterproof": True}
    assert type(q.attributes["spf"]) is int
    assert type(q.attributes["waterproof"]) is bool


@pytest.mark.parametrize("value", [0, 1, INT4_MAX])
def test_max_price_bounds_accepted(value: int) -> None:
    assert query(max_price_minor=value).max_price_minor == value


@pytest.mark.parametrize("limit", [1, 50])
def test_limit_bounds_accepted(limit: int) -> None:
    assert query(limit=limit).limit == limit


def test_ten_attributes_are_accepted() -> None:
    attributes = {f"k{i}": "v" for i in range(10)}

    assert query(attributes=attributes).attributes == attributes


# --- SearchQuery: rejected values -------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "a" * 501},
        {"query": 5},
        {"query": None},
        {"store_id": 0},
        {"store_id": -1},
        {"store_id": "1"},
        {"store_id": True},
        {"store_id": 2**63},
        {"category": "electronics"},
        {"category": "Clothing"},
        {"category": "clothing'; --"},
        {"category": ""},
        {"brand": ""},
        {"brand": "   "},
        {"brand": 5},
        {"attributes": {"Size": "M"}},
        {"attributes": {"size-x": "M"}},
        {"attributes": {"1size": "M"}},
        {"attributes": {"x'; DROP TABLE products; --": "M"}},
        {"attributes": {"size": ["M"]}},
        {"attributes": {"size": 1.5}},
        {"attributes": {"size": None}},
        {"attributes": {"size": ""}},
        {"attributes": {"size": "  "}},
        {"attributes": {"size": {"a": 1}}},
        {"attributes": {f"k{i}": "v" for i in range(11)}},
        {"max_price_minor": -1},
        {"max_price_minor": INT4_MAX + 1},
        {"max_price_minor": "100"},
        {"max_price_minor": 1.5},
        {"max_price_minor": True},
        {"in_stock_only": "true"},
        {"in_stock_only": 1},
        {"limit": 0},
        {"limit": 51},
        {"limit": "10"},
        {"limit": True},
        {"user_id": 1},
        {"sort": "price"},
    ],
    ids=lambda fields: repr(fields)[:60],
)
def test_invalid_input_is_rejected(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        query(**fields)


@pytest.mark.parametrize("missing", ["query", "store_id"])
def test_required_fields(missing: str) -> None:
    fields: dict[str, Any] = {"query": "detergent", "store_id": 1}
    del fields[missing]

    with pytest.raises(ValidationError):
        SearchQuery(**fields)


# --- normalize_query (B5: NFC, trimmed, whitespace collapsed, case kept) ----------


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("detergent Ariel", "detergent Ariel"),
        ("  detergent   Ariel  ", "detergent Ariel"),
        ("detergent\t\nAriel", "detergent Ariel"),
        ("Detergent ARIEL", "Detergent ARIEL"),
        (unicodedata.normalize("NFD", "detergenți mașină"), "detergenți mașină"),
    ],
    ids=["plain", "spaces", "tab-newline", "case-kept", "nfd"],
)
def test_normalize_query(raw: str, normalized: str) -> None:
    result = normalize_query(raw)

    assert result == normalized
    assert unicodedata.is_normalized("NFC", result)


# --- QueryEmbeddingCache (B5: LRU of 100, key (model, text)) ----------------------


def vec(i: int) -> list[float]:
    return [float(i)] * 3


def test_cache_miss_then_hit() -> None:
    cache = QueryEmbeddingCache()

    assert cache.get("m", "detergent") is None
    cache.put("m", "detergent", vec(1))

    assert cache.get("m", "detergent") == vec(1)


def test_cache_key_is_model_and_text() -> None:
    cache = QueryEmbeddingCache()
    cache.put("m", "detergent", vec(1))

    assert cache.get("other-model", "detergent") is None
    assert cache.get("m", "Detergent") is None


def test_cache_keeps_100_and_evicts_the_oldest() -> None:
    cache = QueryEmbeddingCache()
    for i in range(100):
        cache.put("m", f"q{i}", vec(i))

    assert all(cache.get("m", f"q{i}") == vec(i) for i in range(100))

    # q0 was read first above, so it is the least recently used.
    cache.put("m", "q100", vec(100))

    assert cache.get("m", "q0") is None
    assert cache.get("m", "q1") == vec(1)
    assert cache.get("m", "q100") == vec(100)


def test_a_hit_makes_an_entry_recent() -> None:
    cache = QueryEmbeddingCache()
    for i in range(100):
        cache.put("m", f"q{i}", vec(i))

    assert cache.get("m", "q0") == vec(0)
    cache.put("m", "q100", vec(100))

    assert cache.get("m", "q0") == vec(0)
    assert cache.get("m", "q1") is None


def test_caches_are_independent() -> None:
    first, second = QueryEmbeddingCache(), QueryEmbeddingCache()
    first.put("m", "detergent", vec(1))

    assert second.get("m", "detergent") is None
