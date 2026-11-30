"""The structured final reply (GH-21 N1, B2, A4, A5; C-003, PATTERN-004).

`REPLY_FORMAT` is the `output_config.format` object sent on every call of a turn:
`{"type": "json_schema", "schema": …}` (python/claude-api/tool-use.md "Using Both
Together"). Its schema keeps to what structured outputs accept
(shared/tool-use-concepts.md "JSON Schema Limitations": `additionalProperties: false`
on every object; no numeric or string-length constraints). `AgentReply` enforces the
rest (lengths, at most 3 ids, one `show_products` entry). `parse_reply(text)` returns
the model or a violation text. No database, no LLM.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.agent.reply import REPLY_FORMAT, AgentReply, ShowProductsUi, parse_reply

FIELDS = {"speech", "product_refs", "ui", "refused"}
# shared/tool-use-concepts.md: not supported by structured outputs.
UNSUPPORTED = {
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "maxItems",
}


def valid(**overrides: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "speech": "Am găsit un hanorac negru.",
        "product_refs": [7],
        "ui": [{"type": "show_products", "product_ids": [7]}],
        "refused": False,
    }
    reply.update(overrides)
    return reply


def walk(node: Any) -> list[dict[str, Any]]:
    """Every dict in the schema, depth first."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(walk(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(walk(value))
    return found


# --- the wire schema (A4) -------------------------------------------------------------


def test_wire_format_envelope() -> None:
    assert REPLY_FORMAT["type"] == "json_schema"
    assert set(REPLY_FORMAT) == {"type", "schema"}


def test_wire_schema() -> None:
    schema = REPLY_FORMAT["schema"]

    assert schema["type"] == "object"
    assert set(schema["properties"]) == FIELDS
    # The model always writes all four, `refused` included (A4).
    assert set(schema["required"]) == FIELDS
    props = schema["properties"]
    assert props["speech"]["type"] == "string"
    assert props["refused"]["type"] == "boolean"
    assert props["product_refs"]["type"] == "array"
    assert props["product_refs"]["items"]["type"] == "integer"
    ui_item = props["ui"]["items"]
    assert props["ui"]["type"] == "array"
    assert ui_item["type"] == "object"
    assert set(ui_item["properties"]) == {"type", "product_ids"}
    assert set(ui_item["required"]) == {"type", "product_ids"}
    ui_type = ui_item["properties"]["type"]
    assert ui_type.get("enum") == ["show_products"] or ui_type.get("const") == (
        "show_products"
    )
    product_ids = ui_item["properties"]["product_ids"]
    assert product_ids["type"] == "array"
    assert product_ids["items"]["type"] == "integer"


def test_wire_schema_keeps_to_structured_output_limits() -> None:
    nodes = walk(REPLY_FORMAT["schema"])

    objects = [n for n in nodes if n.get("type") == "object"]
    assert len(objects) == 2  # the reply and the ui entry
    for node in objects:
        assert node.get("additionalProperties") is False, node
    for node in nodes:
        assert not (UNSUPPORTED & set(node)), node
        assert "$ref" not in node  # no recursion, nothing to resolve


def test_wire_schema_is_json() -> None:
    assert json.loads(json.dumps(REPLY_FORMAT)) == REPLY_FORMAT


# --- AgentReply (A4, A5) --------------------------------------------------------------


def test_valid_reply() -> None:
    reply = AgentReply.model_validate(valid())

    assert reply.speech == "Am găsit un hanorac negru."
    assert reply.product_refs == [7]
    assert reply.refused is False
    [ui] = reply.ui
    assert isinstance(ui, ShowProductsUi)
    assert ui.type == "show_products"
    assert ui.product_ids == [7]


def test_refused_defaults_to_false() -> None:
    reply = valid()
    del reply["refused"]

    assert AgentReply.model_validate(reply).refused is False


def test_refused_true() -> None:
    reply = AgentReply.model_validate(valid(refused=True, product_refs=[], ui=[]))

    assert reply.refused is True


def test_empty_lists_are_valid() -> None:
    reply = AgentReply.model_validate(valid(product_refs=[], ui=[]))

    assert (reply.product_refs, reply.ui) == ([], [])


@pytest.mark.parametrize(
    "speech", ["a", "a" * 1000, "  " + "a" * 1000 + "  "], ids=["1", "1000", "strip"]
)
def test_speech_length_accepted(speech: str) -> None:
    assert AgentReply.model_validate(valid(speech=speech)).speech.strip() == (
        speech.strip()
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"speech": ""},
        {"speech": "   "},
        {"speech": "a" * 1001},
        {"speech": 5},
        {"speech": None},
        {"product_refs": ["7"]},
        {"product_refs": [7.0]},
        {"product_refs": [True]},
        {"product_refs": None},
        {"ui": [{"type": "show_products", "product_ids": []}]},
        {"ui": [{"type": "show_products", "product_ids": [1, 2, 3, 4]}]},
        {"ui": [{"type": "show_products", "product_ids": ["1"]}]},
        {"ui": [{"type": "show_images", "product_ids": [1]}]},
        {"ui": [{"type": "show_products", "product_ids": [1], "extra": 1}]},
        {"ui": [{"product_ids": [1]}]},
        {
            "ui": [
                {"type": "show_products", "product_ids": [1]},
                {"type": "show_products", "product_ids": [2]},
            ]
        },
        {"refused": "true"},
        {"refused": 1},
        {"extra": "field"},
    ],
    ids=[
        "speech-empty",
        "speech-blank",
        "speech-1001",
        "speech-int",
        "speech-null",
        "ref-string",
        "ref-float",
        "ref-bool",
        "refs-null",
        "ui-no-ids",
        "ui-4-ids",
        "ui-string-id",
        "ui-other-type",
        "ui-extra-field",
        "ui-no-type",
        "ui-two-entries",
        "refused-string",
        "refused-int",
        "unknown-field",
    ],
)
def test_reply_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AgentReply.model_validate(valid(**overrides))


@pytest.mark.parametrize("missing", ["speech", "product_refs", "ui"])
def test_required_fields(missing: str) -> None:
    reply = valid()
    del reply[missing]

    with pytest.raises(ValidationError):
        AgentReply.model_validate(reply)


def test_three_ids_in_ui() -> None:
    reply = AgentReply.model_validate(
        valid(ui=[{"type": "show_products", "product_ids": [1, 2, 3]}])
    )

    assert reply.ui[0].product_ids == [1, 2, 3]


# --- parse_reply ----------------------------------------------------------------------


def test_parse_valid() -> None:
    reply = parse_reply(json.dumps(valid(), ensure_ascii=False))

    assert isinstance(reply, AgentReply)
    assert reply.speech == "Am găsit un hanorac negru."


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Bună ziua",
        "{",
        "[]",
        "null",
        '"speech"',
        json.dumps(valid(speech="")),
        json.dumps(valid(product_refs=["x"])),
        json.dumps({"speech": "Bună"}),
    ],
    ids=[
        "empty",
        "prose",
        "broken",
        "array",
        "null",
        "string",
        "empty-speech",
        "bad-ref",
        "missing-fields",
    ],
)
def test_parse_invalid_is_a_violation_text(text: str) -> None:
    result = parse_reply(text)

    assert isinstance(result, str)
    assert result.strip()


def test_parse_violation_never_quotes_long_input() -> None:
    secret_tail = "Z" * 500
    result = parse_reply("{" + secret_tail)

    assert isinstance(result, str)
    assert secret_tail not in result
    assert "Z" * 201 not in result
