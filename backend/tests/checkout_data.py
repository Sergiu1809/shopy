"""Rows for the GH-35 cart and proposal tests, committed on `indexing_db`.

The catalog is `tool_data.make_catalog` (hoodie Nike 24999/24999/26999 with stock
5/0/3, tee Adidas 9999/4, lamp Philips 15000/2). Conversations, addresses and cards
are written with plain SQL, so the tests name their columns as the migrations do.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.tools import ToolContext, ToolResult, run_tool, tool_context_for
from app.search import QueryEmbeddingCache
from tests.indexing_data import ENV
from tests.llm_data import make_conversation, scalar_insert
from tests.stubs import StubEmbeddingProvider
from tests.tool_data import NOTE

Sessionmaker = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class Buyer:
    user_id: int
    conversation_id: int
    address_id: int  # the default address
    card_id: int  # the primary card, Visa 4242


async def add_address(
    sm: Sessionmaker,
    user_id: int,
    *,
    is_default: bool = True,
    label: str | None = "Acasă",
    full_name: str = "Ana Popescu",
    phone: str = "+40712345678",
    street: str = "Str. Lalelelor 5",
    city: str = "Cluj-Napoca",
    county: str = "Cluj",
    postal_code: str = "400001",
) -> int:
    return await scalar_insert(
        sm,
        "INSERT INTO addresses (user_id, label, full_name, phone, street, city,"
        " county, postal_code, is_default) VALUES (:user_id, :label, :full_name,"
        " :phone, :street, :city, :county, :postal_code, :is_default) RETURNING id",
        user_id=user_id,
        label=label,
        full_name=full_name,
        phone=phone,
        street=street,
        city=city,
        county=county,
        postal_code=postal_code,
        is_default=is_default,
    )


async def add_card(
    sm: Sessionmaker,
    user_id: int,
    *,
    brand: str = "visa",
    last4: str = "4242",
    is_primary: bool = True,
    stripe_id: str | None = None,
) -> int:
    return await scalar_insert(
        sm,
        "INSERT INTO payment_methods (user_id, stripe_payment_method_id, brand,"
        " last4, exp_month, exp_year, is_primary) VALUES (:user_id, :stripe_id,"
        " :brand, :last4, 12, 2030, :is_primary) RETURNING id",
        user_id=user_id,
        stripe_id=stripe_id or f"pm_test_{user_id}_{last4}_{brand}",
        brand=brand,
        last4=last4,
        is_primary=is_primary,
    )


async def make_buyer(sm: Sessionmaker, user_id: int) -> Buyer:
    conversation_id = await make_conversation(sm, user_id)
    address_id = await add_address(sm, user_id)
    card_id = await add_card(sm, user_id)
    return Buyer(user_id, conversation_id, address_id, card_id)


async def context_for(
    sm: Sessionmaker, user_id: int, conversation_id: int | None
) -> ToolContext:
    return await tool_context_for(
        sm,
        user_id=user_id,
        embedding_provider=StubEmbeddingProvider(),
        cache=QueryEmbeddingCache(),
        env=ENV,
        conversation_id=conversation_id,
    )


def data_of(result: ToolResult, source: str) -> Any:
    """The `data` of a successful quoted-data result, the envelope checked."""
    assert result.is_error is False, result.content
    envelope = json.loads(result.content)
    assert envelope == {
        "type": "quoted_data",
        "source": source,
        "note": NOTE,
        "data": envelope["data"],
    }
    return envelope["data"]


def error_code(result: ToolResult) -> str:
    assert result.is_error is True, result.content
    body = json.loads(result.content)
    assert set(body) == {"type", "code", "message"}
    assert body["type"] == "tool_error"
    return str(body["code"])


async def call(ctx: ToolContext, name: str, **arguments: Any) -> ToolResult:
    return await run_tool(name, arguments, ctx)
