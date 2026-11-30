"""Canonical JSON for the proposal hash (GH-35; C-005, Q-010: RFC 8785).

RFC 8785 (JCS) over the values a snapshot holds: strings, integers, booleans, null,
arrays and objects. Floats are rejected (money is in bani, PATTERN-001), as are
integers outside the I-JSON range and non-string keys. Vectors from RFC 8785
§3.2.2.2 (string escaping) and §3.2.3 (key order by UTF-16 code units).
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from app.orders.canonical import canonical_json, proposal_hash


def test_no_whitespace_and_sorted_keys() -> None:
    value = {"b": [1, 2, {"z": None, "a": True}], "a": "x", "c": False}

    assert canonical_json(value) == '{"a":"x","b":[1,2,{"a":true,"z":null}],"c":false}'


def test_rfc_8785_string_escaping() -> None:
    # RFC 8785 §3.2.2.2: the input "\u20ac$\u000F\u000aA'\u0042\u0022\u005c\\\"\/"
    value = "".join(
        [chr(0x20AC), "$", chr(0x0F), chr(0x0A), "A", "'", "B", '"', "\\", "\\"]
        + ['"', "/"]
    )
    expected = "".join(
        ['"', chr(0x20AC), "$", "\\u000f", "\\n", "A'B", '\\"', "\\\\"]
        + ["\\\\", '\\"', "/", '"']
    )

    assert canonical_json(value) == expected


@pytest.mark.parametrize(
    ("char", "encoded"),
    [
        ("\b", "\\b"),
        ("\t", "\\t"),
        ("\n", "\\n"),
        ("\f", "\\f"),
        ("\r", "\\r"),
        ("\x00", "\\u0000"),
        ("\x1f", "\\u001f"),
        ("\x7f", "\x7f"),
        ("ș", "ș"),
        (" ", " "),
    ],
)
def test_control_characters(char: str, encoded: str) -> None:
    assert canonical_json(char) == f'"{encoded}"'


def test_rfc_8785_key_order_by_utf16() -> None:
    # RFC 8785 §3.2.3: U+1F600 (D83D DE00 in UTF-16) sorts before U+FB33.
    value = {
        "€": "Euro Sign",
        "\r": "Carriage Return",
        "דּ": "Hebrew Letter Dalet With Dagesh",
        "1": "One",
        "\U0001f600": "Emoji: Grinning Face",
        "\u0080": "Control",
        "ö": "Latin Small Letter O With Diaeresis",
    }

    assert canonical_json(value) == (
        '{"\\r":"Carriage Return","1":"One","\u0080":"Control",'
        '"ö":"Latin Small Letter O With Diaeresis","€":"Euro Sign",'
        '"\U0001f600":"Emoji: Grinning Face",'
        '"דּ":"Hebrew Letter Dalet With Dagesh"}'
    )


def test_integers() -> None:
    assert canonical_json([0, -1, 24999, 2**53 - 1, -(2**53 - 1)]) == (
        "[0,-1,24999,9007199254740991,-9007199254740991]"
    )


@pytest.mark.parametrize(
    "value",
    [
        1.5,
        [0.0],
        {"a": float("nan")},
        2**53,
        -(2**53),
        {1: "x"},
        ("a", "b"),
        b"bytes",
        {"a": object()},
        "\ud800",
    ],
)
def test_unsupported_values_are_rejected(value: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        canonical_json(value)


def test_bool_is_not_an_integer() -> None:
    assert canonical_json([True, False, 1, 0]) == "[true,false,1,0]"


def test_proposal_hash_is_sha256_hex_of_the_utf8() -> None:
    snapshot = {"b": "ș", "a": 1}

    expected = hashlib.sha256('{"a":1,"b":"ș"}'.encode()).hexdigest()

    assert proposal_hash(snapshot) == expected
    assert len(proposal_hash(snapshot)) == 64
