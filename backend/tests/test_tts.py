"""Sentences and the speakable-Romanian normalizer (GH-52)."""

import pytest

from app.voice.tts import normalize, sentences


def test_sentences_keep_order() -> None:
    assert sentences("Bună! Costă 249,99 lei. Vrei?  ") == [
        "Bună!",
        "Costă 249,99 lei.",
        "Vrei?",
    ]


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        (
            "Costă 249,99 lei.",
            "Costă două sute patruzeci și nouă de lei și nouăzeci și nouă de bani.",
        ),
        ("Costă 50,00 lei.", "Costă cincizeci de lei."),
        ("Doar 1 lei.", "Doar un leu."),
        ("Doar 15 lei.", "Doar cincisprezece lei."),
        ("Total 1.299 lei.", "Total o mie două sute nouăzeci și nouă de lei."),
        ("Lungime 70 cm.", "Lungime șaptezeci de centimetri."),
        ("Reducere 20%.", "Reducere douăzeci la sută."),
        ("Am 3 produse.", "Am trei produse."),
        ("Mărimea 42.", "Mărimea patruzeci și doi."),
        ("Ai 2000 de puncte.", "Ai două mii de puncte."),
        ("Fără numere.", "Fără numere."),
    ],
)
def test_normalize(text: str, spoken: str) -> None:
    assert normalize(text) == spoken
