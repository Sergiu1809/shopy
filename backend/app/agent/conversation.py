"""Conversation and message rows of the assistant (GH-26 N7, N10, A22; D-020).

Each write is its own committed transaction, so a row survives whatever happens to
the turn after it (a cancel, an error). `messages.created_at` is the transaction's
`now()` and can tie: a conversation is read in `id` order.
"""

from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message

Role = Literal["user", "assistant", "tool"]

# D-026: a conversation active within this window is resumed on reconnect.
RESUME_WINDOW = timedelta(hours=24)


async def resume_conversation(
    sessionmaker: async_sessionmaker[AsyncSession], user_id: int
) -> tuple[int, list[dict[str, Any]]] | None:
    """The user's latest conversation, if active within RESUME_WINDOW, reopened;
    with its history: each user text followed by the assistant text sent (the shape
    of `AgentSession.history`). None: start a new one."""
    async with sessionmaker() as db, db.begin():
        last = func.coalesce(
            select(func.max(Message.created_at))
            .where(Message.conversation_id == Conversation.id)
            .scalar_subquery(),
            Conversation.started_at,
        )
        row = (
            await db.execute(
                select(Conversation.id)
                .where(
                    Conversation.user_id == user_id,
                    last > func.now() - RESUME_WINDOW,
                )
                .order_by(Conversation.id.desc())
                .limit(1)
            )
        ).first()
        if row is None:
            return None
        conversation_id = int(row.id)
        await db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(ended_at=None)
        )
        result = await db.execute(
            select(Message.role, Message.content)
            .where(
                Message.conversation_id == conversation_id,
                Message.role.in_(("user", "assistant")),
            )
            .order_by(Message.id)
        )
        history: list[dict[str, Any]] = []
        pending: str | None = None
        for role, content in result.all():
            if role == "user":
                pending = content
            elif pending is not None:
                history += [
                    {"role": "user", "content": pending},
                    {"role": "assistant", "content": content},
                ]
                pending = None
        return conversation_id, history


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
