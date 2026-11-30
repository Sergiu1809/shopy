"""The confirmation classifier (GH-36 A4; brief §12.3; D-011).

A pure function of the customer's own words; the LLM never decides a yes.

- Hedged: a `?` or a digit anywhere → never CLEAR_YES.
- Normalized: lowercase, diacritics stripped (NFKD), punctuation → space, spaces
  collapsed.
- CLEAR_YES: the whole normalized text is one allow-listed phrase, not hedged.
- CLEAR_NO: a refusal word or phrase and no affirmative word.
- Anything else: AMBIGUOUS.
"""

import re
import unicodedata
from typing import Literal

Classification = Literal["CLEAR_YES", "CLEAR_NO", "AMBIGUOUS"]

YES_PHRASES = frozenset(
    {
        "da",
        "confirm",
        "da confirm",
        "plaseaza comanda",
        "da plaseaza comanda",
        "sigur",
        "da sigur",
        "confirma",
        "da confirma",
    }
)
NO_WORDS = frozenset({"nu", "anuleaza", "renunt"})
NO_PHRASES = ("nu mai vreau",)
AFFIRMATIVE_WORDS = frozenset({"da", "confirm", "confirma", "sigur", "plaseaza"})
_PUNCTUATION = re.compile(r"[^\w\s]|_")


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(_PUNCTUATION.sub(" ", stripped).split())


def classify(text: str) -> Classification:
    hedged = "?" in text or any(c.isdigit() for c in text)
    normalized = normalize(text)
    if not hedged and normalized in YES_PHRASES:
        return "CLEAR_YES"
    words = set(normalized.split())
    refuses = bool(words & NO_WORDS) or any(
        phrase in normalized for phrase in NO_PHRASES
    )
    if refuses and not words & AFFIRMATIVE_WORDS:
        return "CLEAR_NO"
    return "AMBIGUOUS"
