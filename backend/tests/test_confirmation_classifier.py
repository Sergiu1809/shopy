"""The confirmation classifier (GH-36 A4; brief §12.3, test 4; D-011).

A pure function: CLEAR_YES only when the whole utterance, normalized (lowercase,
diacritics and punctuation dropped), is one of the allow-listed phrases and carries
no question mark or digit; CLEAR_NO for a refusal without any affirmative word;
anything else is AMBIGUOUS. The LLM never decides a yes.
"""

from __future__ import annotations

import pytest

from app.agent.confirmation_classifier import classify


@pytest.mark.parametrize(
    "text",
    [
        "da",
        "Da.",
        "DA!",
        "confirm",
        "da, confirm",
        "plasează comanda",
        "Da, plasează comanda.",
        "sigur",
        "Da, sigur!",
        "confirmă",
        "da confirmă",
        "  da  ",
    ],
)
def test_clear_yes(text: str) -> None:
    assert classify(text) == "CLEAR_YES"


@pytest.mark.parametrize(
    "text",
    [
        "nu",
        "Nu.",
        "anulează",
        "Anulează comanda",
        "renunț",
        "nu mai vreau",
        "Nu, mulțumesc",
    ],
)
def test_clear_no(text: str) -> None:
    assert classify(text) == "CLEAR_NO"


@pytest.mark.parametrize(
    "text",
    [
        "nu, adică da",
        "da?",
        "da, dar schimbă mărimea",
        "da, 2 bucăți",
        "poate",
        "ok",
        "cred că da",
        "da da da",
        "da, nu",
        "",
        "   ",
        "hmm",
        "da și adaugă o lampă",
    ],
)
def test_ambiguous(text: str) -> None:
    assert classify(text) == "AMBIGUOUS"
