"""The assistant runtime the api builds at startup (GH-26 A24; PATTERN-012,
PATTERN-019).

`runtime_from_env` builds the real providers only when their key and model are set;
otherwise each is `None` and an utterance gets `assistant_unavailable`. No test
builds a real client: the SDK classes are replaced by recorders here (and by the
conftest guard everywhere else). No Docker.
"""

from __future__ import annotations

import secrets
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent import llm as llm_module
from app.agent.llm import AnthropicLlmProvider
from app.api.assistant import AssistantRuntime, runtime_from_env
from app.indexing import embeddings as embeddings_module
from app.indexing.embeddings import OpenAIEmbeddingProvider
from app.main import app

UNREACHABLE_DB = "postgresql+asyncpg://shopy:secret@db.invalid:5432/shopy"
PLACEHOLDER = "test-key-not-real"
FULL_ENV = {
    "ANTHROPIC_API_KEY": PLACEHOLDER,
    "LLM_MODEL": "claude-haiku-5-5",
    "OPENAI_API_KEY": PLACEHOLDER,
    "EMBEDDING_MODEL": "text-embedding-3-small",
}


class FakeClient:
    """Stands for an SDK client: records how it was built, never calls out."""

    built: list[dict[str, Any]] = []

    def __init__(self, **kwargs: Any) -> None:
        FakeClient.built.append(kwargs)


@pytest.fixture
def fake_clients(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    FakeClient.built = []
    monkeypatch.setattr(llm_module, "AsyncAnthropic", FakeClient)
    monkeypatch.setattr(embeddings_module, "AsyncOpenAI", FakeClient)
    return FakeClient.built


def sessionmaker() -> Any:
    return async_sessionmaker()


def test_no_keys_no_providers() -> None:
    sm = sessionmaker()
    runtime = runtime_from_env({}, sm)

    assert isinstance(runtime, AssistantRuntime)
    assert runtime.llm is None
    assert runtime.embeddings is None
    assert runtime.sessionmaker is sm


@pytest.mark.parametrize(
    "missing", ["ANTHROPIC_API_KEY", "LLM_MODEL", "OPENAI_API_KEY", "EMBEDDING_MODEL"]
)
def test_a_missing_variable_leaves_its_provider_out(
    fake_clients: list[dict[str, Any]], missing: str
) -> None:
    env = {**FULL_ENV, missing: "  "}

    runtime = runtime_from_env(env, sessionmaker())

    if missing in ("ANTHROPIC_API_KEY", "LLM_MODEL"):
        assert runtime.llm is None
        assert isinstance(runtime.embeddings, OpenAIEmbeddingProvider)
    else:
        assert runtime.embeddings is None
        assert isinstance(runtime.llm, AnthropicLlmProvider)


def test_with_keys_both_providers(fake_clients: list[dict[str, Any]]) -> None:
    runtime = runtime_from_env(FULL_ENV, sessionmaker())

    assert isinstance(runtime.llm, AnthropicLlmProvider)
    assert runtime.llm.model == "claude-haiku-5-5"
    assert isinstance(runtime.embeddings, OpenAIEmbeddingProvider)
    assert runtime.embeddings.model == "text-embedding-3-small"
    assert runtime.env is FULL_ENV
    assert len(fake_clients) == 2
    assert all(c["api_key"] == PLACEHOLDER for c in fake_clients)


async def test_the_lifespan_builds_the_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without keys (as in every test run) the providers stay unset."""
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DB)

    async with app.router.lifespan_context(app):
        runtime = app.state.assistant
        assert isinstance(runtime, AssistantRuntime)
        assert runtime.sessionmaker is app.state.sessionmaker
        assert runtime.llm is None
        assert runtime.embeddings is None
