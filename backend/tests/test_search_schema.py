"""Migration 0003 details (GH-14 B3, N3, N6): the text search configuration, the
generated `tsv` and the HNSW index.

The drift test cannot see a wrong generation expression or a wrong operator class
(Alembic only warns, or does not compare), so they are checked here exactly. Most
tests run in the rolled-back `session`; the migration paths use `fresh_db_url`.
"""

from __future__ import annotations

from typing import Any

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import alembic_config, fetch

CONFIG = "romanian_unaccent"
UNACCENTED_TOKENS = {"word", "hword", "hword_part"}
GENERATION = "to_tsvector('romanian_unaccent'::regconfig, text)"
HNSW_DEF = (
    "CREATE INDEX ix_kb_chunks_embedding ON public.kb_chunks"
    " USING hnsw (embedding vector_cosine_ops)"
)
VECTOR = "[" + ",".join(["0.5"] * 1536) + "]"


async def scalar(session: AsyncSession, sql: str, **params: Any) -> Any:
    return (await session.execute(text(sql), params)).scalar_one()


async def mapping(session: AsyncSession, config: str) -> dict[str, list[str]]:
    """Token type alias → its dictionaries in order, for one configuration."""
    result = await session.execute(
        text(
            "SELECT t.alias, array_agg(d.dictname::text ORDER BY m.mapseqno) AS dicts"
            " FROM pg_ts_config c"
            " JOIN pg_ts_config_map m ON m.mapcfg = c.oid"
            " JOIN pg_ts_dict d ON d.oid = m.mapdict"
            " JOIN LATERAL ts_token_type(c.cfgparser) t ON t.tokid = m.maptokentype"
            " WHERE c.cfgname = :config GROUP BY t.alias"
        ),
        {"config": config},
    )
    return {row.alias: list(row.dicts) for row in result}


async def make_store(session: AsyncSession) -> int:
    return int(
        await scalar(session, "INSERT INTO stores (name) VALUES ('S') RETURNING id")
    )


async def insert_chunk(session: AsyncSession, store_id: int, body: str) -> int:
    return int(
        await scalar(
            session,
            "INSERT INTO kb_chunks (store_id, source_type, source_id, chunk_index,"
            " text, embedding, content_hash) VALUES (:store_id, 'product', 1, 0,"
            " :body, CAST(:embedding AS vector), 'hash') RETURNING id",
            store_id=store_id,
            body=body,
            embedding=VECTOR,
        )
    )


# --- the configuration (B3) ----------------------------------------------------------


async def test_config_copies_romanian_and_unaccents_words(
    session: AsyncSession,
) -> None:
    romanian = await mapping(session, "romanian")
    unaccented = await mapping(session, CONFIG)

    assert UNACCENTED_TOKENS <= set(romanian)
    expected = {
        alias: (["unaccent", "romanian_stem"] if alias in UNACCENTED_TOKENS else dicts)
        for alias, dicts in romanian.items()
    }
    assert unaccented == expected
    # ASCII words carry no diacritics: they keep the copied stemmer.
    assert unaccented["asciiword"] == ["romanian_stem"]


async def test_config_uses_the_default_parser(session: AsyncSession) -> None:
    parsers = await session.execute(
        text(
            "SELECT p.prsname FROM pg_ts_config c"
            " JOIN pg_ts_parser p ON p.oid = c.cfgparser WHERE c.cfgname = :config"
        ),
        {"config": CONFIG},
    )

    assert [row.prsname for row in parsers] == ["default"]


@pytest.mark.parametrize(
    "word", ["detergent", "detergenți", "detergenti", "DETERGENȚI", "Detergentul"]
)
async def test_detergent_forms_share_one_lexeme(
    session: AsyncSession, word: str
) -> None:
    vector = await scalar(
        session,
        f"SELECT CAST(to_tsvector('{CONFIG}', CAST(:word AS text)) AS text)",
        word=word,
    )

    assert vector == "'detergent':1"


async def test_diacritics_are_optional(session: AsyncSession) -> None:
    with_marks = await scalar(
        session, f"SELECT CAST(to_tsvector('{CONFIG}', 'mașină') AS text)"
    )
    without = await scalar(
        session, f"SELECT CAST(to_tsvector('{CONFIG}', 'masina') AS text)"
    )

    assert with_marks == without == "'masin':1"


@pytest.mark.parametrize(
    ("document", "query"),
    [
        ("detergenți", "detergent"),
        ("detergent", "detergenți"),
        ("Detergenți", "detergenti"),
    ],
)
async def test_detergent_matches_detergenti(
    session: AsyncSession, document: str, query: str
) -> None:
    assert (
        await scalar(
            session,
            f"SELECT to_tsvector('{CONFIG}', CAST(:document AS text))"
            f" @@ plainto_tsquery('{CONFIG}', CAST(:query AS text))",
            document=document,
            query=query,
        )
        is True
    )


# --- the generated tsv (B3) ----------------------------------------------------------


async def test_tsv_is_generated_stored_not_null(session: AsyncSession) -> None:
    column = (
        await session.execute(
            text(
                "SELECT c.is_generated, c.generation_expression, c.is_nullable,"
                " c.data_type, CAST(a.attgenerated AS text) AS attgenerated"
                " FROM information_schema.columns c"
                " JOIN pg_attribute a"
                " ON a.attrelid = CAST('public.kb_chunks' AS regclass)"
                " AND a.attname = c.column_name"
                " WHERE c.table_schema = 'public' AND c.table_name = 'kb_chunks'"
                " AND c.column_name = 'tsv'"
            )
        )
    ).one()

    assert column.is_generated == "ALWAYS"
    assert column.generation_expression == GENERATION
    assert column.is_nullable == "NO"
    assert column.data_type == "tsvector"
    assert column.attgenerated == "s"  # STORED


async def test_tsv_follows_the_text(session: AsyncSession) -> None:
    chunk = await insert_chunk(session, await make_store(session), "Detergenți Ariel")

    assert (
        await scalar(
            session, "SELECT CAST(tsv AS text) FROM kb_chunks WHERE id = :id", id=chunk
        )
        == "'ariel':2 'detergent':1"
    )

    await session.execute(
        text("UPDATE kb_chunks SET text = 'Mașină de spălat' WHERE id = :id"),
        {"id": chunk},
    )

    assert await scalar(
        session,
        "SELECT tsv = to_tsvector('romanian_unaccent', 'Mașină de spălat')"
        " FROM kb_chunks WHERE id = :id",
        id=chunk,
    )


async def test_tsv_cannot_be_inserted(session: AsyncSession) -> None:
    store_id = await make_store(session)

    with pytest.raises(DBAPIError, match="tsv"):
        await session.execute(
            text(
                "INSERT INTO kb_chunks (store_id, source_type, source_id,"
                " chunk_index, text, embedding, content_hash, tsv) VALUES"
                " (:store_id, 'product', 1, 0, 'x', CAST(:embedding AS vector),"
                " 'hash', to_tsvector('simple', 'y'))"
            ),
            {"store_id": store_id, "embedding": VECTOR},
        )


async def test_tsv_cannot_be_updated(session: AsyncSession) -> None:
    chunk = await insert_chunk(session, await make_store(session), "Detergent")

    with pytest.raises(DBAPIError, match="tsv"):
        await session.execute(
            text(
                "UPDATE kb_chunks SET tsv = to_tsvector('simple', 'y') WHERE id = :id"
            ),
            {"id": chunk},
        )


# --- the HNSW index (N6) -------------------------------------------------------------


async def test_hnsw_cosine_index_with_default_parameters(
    session: AsyncSession,
) -> None:
    definitions = await session.execute(
        text(
            "SELECT pg_get_indexdef(i.indexrelid) AS definition FROM pg_index i"
            " JOIN pg_class ix ON ix.oid = i.indexrelid"
            " WHERE i.indrelid = CAST('public.kb_chunks' AS regclass)"
            " AND ix.relname = 'ix_kb_chunks_embedding'"
        )
    )

    # Exact: no `WITH (m = …, ef_construction = …)`, so pgvector's 16 and 64 apply.
    assert [row.definition for row in definitions] == [HNSW_DEF]


# --- the migration path --------------------------------------------------------------


def upgrade(url: str, monkeypatch: pytest.MonkeyPatch, target: str = "head") -> None:
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(alembic_config(), target)


def config_count(url: str) -> int:
    rows = fetch(
        url, f"SELECT count(*) AS n FROM pg_ts_config WHERE cfgname = '{CONFIG}'"
    )
    return int(rows[0].n)


def test_upgrade_fills_existing_chunks(
    fresh_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgrade(fresh_db_url, monkeypatch, "0002")
    fetch(fresh_db_url, "INSERT INTO stores (name) VALUES ('S')")
    fetch(
        fresh_db_url,
        "INSERT INTO kb_chunks (store_id, source_type, source_id, chunk_index, text,"
        f" embedding, content_hash) SELECT id, 'product', 1, 0, 'Detergenți Ariel',"
        f" '{VECTOR}', 'hash' FROM stores",
    )

    upgrade(fresh_db_url, monkeypatch)

    rows = fetch(fresh_db_url, "SELECT CAST(tsv AS text) AS tsv FROM kb_chunks")
    assert [row.tsv for row in rows] == ["'ariel':2 'detergent':1"]


def test_downgrade_to_0002_restores_the_plain_column(
    fresh_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgrade(fresh_db_url, monkeypatch)
    assert config_count(fresh_db_url) == 1

    command.downgrade(alembic_config(), "0002")

    assert config_count(fresh_db_url) == 0
    [column] = fetch(
        fresh_db_url,
        "SELECT is_generated, is_nullable, data_type FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = 'kb_chunks'"
        " AND column_name = 'tsv'",
    )
    assert (column.is_generated, column.is_nullable, column.data_type) == (
        "NEVER",
        "YES",
        "tsvector",
    )
    indexes = fetch(
        fresh_db_url,
        "SELECT indexname FROM pg_indexes WHERE tablename = 'kb_chunks'"
        " AND indexname = 'ix_kb_chunks_embedding'",
    )
    assert indexes == []
    versions = fetch(fresh_db_url, "SELECT version_num FROM alembic_version")
    assert [row.version_num for row in versions] == ["0002"]

    command.upgrade(alembic_config(), "head")

    assert config_count(fresh_db_url) == 1


def test_downgrade_to_base_drops_the_config(
    fresh_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgrade(fresh_db_url, monkeypatch)
    assert config_count(fresh_db_url) == 1

    command.downgrade(alembic_config(), "base")

    assert config_count(fresh_db_url) == 0
