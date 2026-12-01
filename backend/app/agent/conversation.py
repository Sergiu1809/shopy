"""Conversation and message rows of the assistant (GH-26 N7, N10, A22; D-020).

Each write is its own committed transaction, so a row survives whatever happens to
the turn after it (a cancel, an error). `messages.created_at` is the transaction's
`now()` and can tie: a conversation is read in `id` order.
"""

from typing import Literal

from sqlalchemy import func, insert, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message

Role = Literal["user", "assistant", "tool"]


async def start_conversation(
    sessionmaker: async_sessionmaker[AsyncSession], user_id: int
) -> int:
    """A new `text` conversation; its id."""
    async with sessionmaker() as db, db.begin():
        result = await db.execute(
            insert(Conversation)
            .values(user_id=user_id, channel="text")
            .returning(Conversation.id)
        )
        return int(result.scalar_one())


async def end_conversation(
    sessionmaker: async_sessionmaker[AsyncSession], conversation_id: int
) -> None:
    async with sessionmaker() as db, db.begin():
        await db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(ended_at=func.now())
        )


async def add_message(
    sessionmaker: async_sessionmaker[AsyncSession],
    conversation_id: int,
    role: Role,
    content: str,
    tool_name: str | None = None,
    transcript_audio_ms: int | None = None,
) -> None:
    async with sessionmaker() as db, db.begin():
        await db.execute(
            insert(Message).values(
                conversation_id=conversation_id,
                role=role,
                content=content,
                tool_name=tool_name,
                transcript_audio_ms=transcript_audio_ms,
            )
        )
