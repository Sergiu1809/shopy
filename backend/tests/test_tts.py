"""Sentences and the speakable-Romanian normalizer (GH-52)."""

import pytest

from app.voice.tts import normalize, sentences, ssml_body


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


def test_ssml_body_reads_english_words_in_romanian_spelling() -> None:
    body = ssml_body("Hanorac Nike & fleece, adidași Adidas <noi>.")
    assert '<sub alias="naichi">Nike</sub>' in body
    assert '<sub alias="flis">fleece</sub>' in body
    assert '<sub alias="adidas">Adidas</sub>' in body
    assert "&amp;" in body and "&lt;noi&gt;" in body


def test_addresses_and_sizes_read_naturally() -> None:
    from app.voice.tts import normalize, sentences

    said = [
        normalize(s)
        for s in sentences(
            "Livrăm la Str. Lalelelor nr. 8, bl. A2, ap. 12. Ai mărimea M sau XL?"
        )
    ]
    assert said == [
        "Livrăm la strada Lalelelor numărul opt, blocul A2, apartamentul doisprezece.",
        "Ai mărimea M sau xel?",
    ]


def test_catalog_english_words_and_brand_phrases() -> None:
    from app.voice.tts import ssml_body

    body = ssml_body("Care e secretul? The North Face și CeraVe cu USB-C.")
    assert body.startswith("Care e secretul? ")  # Romanian words untouched
    assert '<sub alias="dă nort feis">The North Face</sub>' in body
    assert '<sub alias="sirăvi">CeraVe</sub>' in body
    assert '<sub alias="iu es bi si">USB-C</sub>' in body


def test_english_word_with_romanian_suffix() -> None:
    from app.voice.tts import ssml_body

    assert ssml_body("Mouse-ul e bun") == '<sub alias="mausul">Mouse-ul</sub> e bun'


def test_letter_sizes_are_ipa_phonemes() -> None:
    from app.voice.tts import ssml_body

    assert (
        ssml_body("mărimea L") == 'mărimea <phoneme alphabet="ipa" ph="el">L</phoneme>'
    )
