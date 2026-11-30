"""Canonical JSON for the proposal hash (C-005, Q-010: RFC 8785; GH-35).

An in-repo encoder for the values a proposal snapshot holds: strings, integers,
booleans, null, lists and string-keyed dicts. RFC 8785 (JCS) for these: no
whitespace, object keys sorted by their UTF-16 code units, strings escaped as
ECMAScript's `JSON.stringify` does (only `"`, `\\` and control characters; the rest
as UTF-8), integers in decimal. Anything else is rejected rather than guessed:
floats (money is in bani, PATTERN-001), integers outside the I-JSON range
(±(2^53 − 1)), tuples, bytes, non-string keys and lone surrogates.
"""

import hashlib
import json
from typing import Any

MAX_SAFE_INTEGER = 2**53 - 1


def _string(value: str) -> str:
    # Python's escaping with ensure_ascii=False matches JSON.stringify: `"`, `\`,
    # \b \t \n \f \r, other controls as \u00xx (lowercase); a lone surrogate fails.
    value.encode("utf-8")
    return json.dumps(value, ensure_ascii=False)


def _utf16_key(key: str) -> bytes:
    return key.encode("utf-16-be")


def _encode(value: Any, out: list[str]) -> None:
    if value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif type(value) is int:
        if abs(value) > MAX_SAFE_INTEGER:
            raise ValueError("integer outside the I-JSON range")
        out.append(str(value))
    elif type(value) is str:
        out.append(_string(value))
    elif type(value) is list:
        out.append("[")
        for index, item in enumerate(value):
            if index:
                out.append(",")
            _encode(item, out)
        out.append("]")
    elif type(value) is dict:
        if not all(type(key) is str for key in value):
            raise TypeError("object keys must be strings")
        out.append("{")
        for index, key in enumerate(sorted(value, key=_utf16_key)):
            if index:
                out.append(",")
            out.append(_string(key))
            out.append(":")
            _encode(value[key], out)
        out.append("}")
    else:
        raise TypeError(f"not a canonical JSON value: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    out: list[str] = []
    _encode(value, out)
    return "".join(out)


def proposal_hash(snapshot: dict[str, Any]) -> str:
    """Hex SHA-256 of the UTF-8 canonical JSON (C-005)."""
    return hashlib.sha256(canonical_json(snapshot).encode("utf-8")).hexdigest()
