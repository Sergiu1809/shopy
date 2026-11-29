"""The output guard, pure (GH-21 B4, N3–N5, A6–A9; brief §10.4, §17 tests 1 and 2;
PATTERN-004, PATTERN-001, D-010).

`check_reply(reply, facts) -> list[Violation]` with `GuardFacts(existing_ids,
known_ids, session_text, turn_text, catalog, prices, stocks)`;
`Violation(kind, value)`. Names and brands are scanned against the real seed catalog
(`backend/seed/catalog.json`, 200 products, 109 brands), so the A7 tuning is pinned
on the data it was tuned on; ids for the seed entries are their position (1-based).
No database, no LLM.

Brief test 1: `test_1_*` (an invented price is rejected, a valid one passes).
Brief test 2: `test_2_*` (a non-existent product id is rejected).
"""

from __future__ import annotations

import difflib
import json
import unicodedata
from collections.abc import Iterable, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from app.agent import texts
from app.agent.guard import (
    CatalogEntry,
    GuardFacts,
    Violation,
    check_reply,
    extract_amounts,
    extract_stock_claims,
    fold,
    normalize,
)
from app.agent.reply import AgentReply

SEED = Path(__file__).resolve().parents[1] / "seed" / "catalog.json"
THRESHOLD = 0.85
NAME_KINDS = {"unseen_name", "unseen_brand"}


# --- helpers --------------------------------------------------------------------------


@cache
def seed() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SEED.read_text(encoding="utf-8"))
    return data


@cache
def seed_products() -> tuple[dict[str, Any], ...]:
    return tuple(p for c in seed()["categories"] for p in c["products"])


@cache
def seed_catalog() -> tuple[CatalogEntry, ...]:
    return tuple(
        CatalogEntry(id=i, name=p["name"], brand=p["brand"])
        for i, p in enumerate(seed_products(), start=1)
    )


def seed_id(name_prefix: str) -> int:
    [entry] = [e for e in seed_catalog() if e.name.startswith(name_prefix)]
    return entry.id


def facts(
    *,
    existing: Iterable[int] = (),
    known: Iterable[int] = (),
    session_text: str = "",
    turn_text: str = "",
    catalog: Sequence[CatalogEntry] = (),
    prices: Iterable[int] = (),
    stocks: Iterable[int] = (),
) -> GuardFacts:
    return GuardFacts(
        existing_ids=set(existing),
        known_ids=set(known),
        session_text=session_text,
        turn_text=turn_text,
        catalog=list(catalog),
        prices=set(prices),
        stocks=set(stocks),
    )


def reply(
    speech: str, refs: Sequence[int] = (), ui: Sequence[int] | None = None
) -> AgentReply:
    return AgentReply.model_validate(
        {
            "speech": speech,
            "product_refs": list(refs),
            "ui": [] if ui is None else [{"type": "show_products", "product_ids": ui}],
            "refused": False,
        }
    )


def kinds(violations: Sequence[Violation]) -> set[str]:
    return {v.kind for v in violations}


def check(speech: str, **kwargs: Any) -> list[Violation]:
    return check_reply(reply(speech), facts(**kwargs))


def scan(speech: str, **kwargs: Any) -> list[Violation]:
    """Names and brands against the whole seed catalog."""
    return check_reply(reply(speech), facts(catalog=seed_catalog(), **kwargs))


def amounts(text: str) -> list[int]:
    return [a.minor for a in extract_amounts(text)]


def stock_values(text: str) -> list[int]:
    return [c.value for c in extract_stock_claims(text)]


# --- fold -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "folded"),
    [
        ("ȘOSETE în Stoc ȚARĂ", "sosete in stoc tara"),
        ("şosete ţară", "sosete tara"),  # cedilla forms too
        ("Avène", "avene"),
        ("L'Oréal", "l'oreal"),
        ("Râșniță", "rasnita"),
    ],
)
def test_fold(text: str, folded: str) -> None:
    assert fold(text) == folded


# --- money (N3, A8) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("amount", "minor"),
    [
        ("49,99 lei", 4999),
        ("49.99 lei", 4999),
        ("49 de lei", 4900),
        ("49,99 de lei", 4999),
        ("1.299,99 lei", 129999),
        ("1 299,99 lei", 129999),
        ("1 299,99 lei", 129999),
        ("1 299,99 lei", 129999),
        ("1.299 lei", 129900),
        ("1299 RON", 129900),
        ("49,99 RON", 4999),
        ("49.99 RON", 4999),
        ("RON 49,99", 4999),
        ("lei 49,99", 4999),
        ("1 leu", 100),
        ("19,9 lei", 1990),
        ("200 lei", 20000),
        ("49 lei și 99 de bani", 4999),
        ("49 lei și 99 bani", 4999),
        ("99 de bani", 99),
        ("99 bani", 99),
    ],
)
def test_amounts(amount: str, minor: int) -> None:
    assert amounts(f"Prețul este {amount} acum.") == [minor]


@pytest.mark.parametrize(
    "text",
    [
        "Are nota 4,5 stele.",
        "Flaconul are 250 ml.",
        "Garanția este de 2 ani.",
        "Fierbătorul Philips Seria 5000 e bun.",
        "O reducere de 90% nu există.",
        "Capacitatea este de 1,7 l.",
        "Lama are 20 cm.",
        "Mărimea 42 e disponibilă.",
        "Ajunge în 14 zile.",
        "Powerbank de 10000 mAh.",
        "Tricou de 2024.",
        "Leul românesc.",
    ],
)
def test_not_amounts(text: str) -> None:
    assert amounts(text) == []


def test_several_amounts_in_order() -> None:
    text = "Varianta de 1 l costă 37,99 lei, iar cea de 3 l costă 89,99 lei."

    assert amounts(text) == [3799, 8999]


def test_amounts_have_their_text() -> None:
    [amount] = extract_amounts("Costă 249,99 lei.")

    assert "249,99" in amount.text
    start, end = amount.span
    assert "249,99" in "Costă 249,99 lei."[start:end]


# --- brief test 1: an invented price is rejected, a valid one passes ------------------


def test_1_valid_price_passes() -> None:
    assert check("Hanoracul costă 249,99 lei.", prices={24999, 26999}) == []


def test_1_invented_price_rejected() -> None:
    violations = check("Hanoracul costă 199,99 lei.", prices={24999, 26999})

    [violation] = violations
    assert violation.kind == "amount"
    assert "199,99" in str(violation.value)


@pytest.mark.parametrize(
    "speech",
    [
        "Costă 49,99 RON.",
        "Costă RON 49,99.",
        "Costă 49 lei și 99 de bani.",
        "Costă 49,99 de lei.",
        "Costă 1 leu.",
        "Costă 1.299,99 lei.",
    ],
)
def test_1_formats_pass_when_grounded(speech: str) -> None:
    assert check(speech, prices={4999, 100, 129999}) == []


@pytest.mark.parametrize(
    "speech",
    [
        "Costă 48,99 RON.",
        "Costă RON 48,99.",
        "Costă 49 lei și 98 de bani.",
        "Costă 49 de lei.",
        "Costă 2 lei.",
        "Costă 1.299 lei.",
    ],
)
def test_1_formats_rejected_when_invented(speech: str) -> None:
    assert kinds(check(speech, prices={4999, 100, 129999})) == {"amount"}


def test_policy_constants() -> None:
    """19,99 lei and 200 lei pass with no tool result (shipping policy, PATTERN-001)."""
    speech = "Livrarea costă 19,99 lei pentru comenzile sub 200 lei."

    assert check(speech) == []
    assert kinds(check("Livrarea costă 199,99 lei.")) == {"amount"}


def test_budget_is_not_allowed() -> None:
    """N3: a budget the customer stated is not a price; only prices count."""
    speech = "Sub bugetul tău de 300 de lei am găsit un hanorac de 249,99 lei."

    [violation] = check(speech, prices={24999})
    assert violation.kind == "amount"
    assert "300" in str(violation.value)


def test_each_invented_amount_is_a_violation() -> None:
    violations = check("Costă 10 lei, 20 lei sau 249,99 lei.", prices={24999})

    assert [v.kind for v in violations] == ["amount", "amount"]


# --- stock (N4, A9) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("Mai sunt 5 bucăți.", [5]),
        ("Mai este 1 bucată.", [1]),
        ("Mai avem 3 buc.", [3]),
        ("Avem 12 în stoc.", [12]),
        ("Sunt 5 pe stoc.", [5]),
        ("Stoc: 7.", [7]),
        ("Stocul este de 7.", [7]),
        ("Varianta de 250 ml mai are 4 bucăți.", [4]),
        ("Mărimea M are 3 bucăți în stoc.", [3]),
        ("Fierbătorul Philips Seria 5000 e în stoc.", []),
        ("Mărimea 42 e disponibilă.", []),
        ("Are nota 4,5 din 5.", []),
        ("Setul are 3 piese și 24 de tacâmuri.", []),
        ("Garanția este de 2 ani.", []),
        ("Ajunge în 2 zile.", []),
    ],
)
def test_stock_claims(text: str, values: list[int]) -> None:
    assert stock_values(text) == values


def test_stock_violation() -> None:
    [violation] = check("Mai sunt 4 bucăți.", stocks={5, 0, 3})

    assert violation.kind == "stock"
    assert "4" in str(violation.value)


def test_stock_grounded_passes() -> None:
    assert check("Mai sunt 5 bucăți din S și 3 bucăți din M.", stocks={5, 0, 3}) == []


# A9 refined (user, 2026-11-29: "alege a"): a stock-shaped phrase inside a matched
# catalog product name is part of the name, not a stock claim.
NAMES_WITH_PIECES = [
    "Set cutii alimente Master Seal Fresh, 3 bucăți",
    "Draperii opace MAJGULL, set de 2 bucăți",
    "Set pahare înalte Islande, 6 bucăți, 360 ml",
    "Umerașe BUMERANG din lemn, set de 8 bucăți",
]


@pytest.mark.parametrize("name", NAMES_WITH_PIECES)
def test_stock_phrase_inside_a_product_name_is_not_a_claim(name: str) -> None:
    speech = f"Îți recomand {name}."

    violations = scan(speech, known={seed_id(name)}, stocks={11})

    assert violations == [], violations


@pytest.mark.parametrize("name", NAMES_WITH_PIECES)
def test_stock_claim_outside_the_name_still_checked(name: str) -> None:
    speech = f"Îți recomand {name}. Mai sunt 7 bucăți în stoc."

    violations = scan(speech, known={seed_id(name)}, stocks={11})

    assert [v.kind for v in violations] == ["stock"]
    assert len(violations) == 1
    assert "7" in str(violations[0].value)


def test_stock_is_not_a_price() -> None:
    """A stock value does not make an amount valid, nor a price a stock claim."""
    assert kinds(check("Costă 5 lei.", stocks={5})) == {"amount"}
    assert kinds(check("Mai sunt 4999 bucăți.", prices={4999})) == {"stock"}


# --- brief test 2: product ids (B4) ---------------------------------------------------


def test_2_unknown_product_rejected() -> None:
    violations = check_reply(
        reply("Îți recomand acest produs.", refs=[999]),
        facts(existing={1, 2}, known={1, 2}),
    )

    assert "unknown_product" in kinds(violations)
    assert any(
        v.kind == "unknown_product" and "999" in str(v.value) for v in violations
    )


def test_2_unknown_product_in_ui_rejected() -> None:
    violations = check_reply(
        reply("Îți arăt produsele.", refs=[1], ui=[1, 999]),
        facts(existing={1, 2}, known={1, 2}),
    )

    assert "unknown_product" in kinds(violations)


def test_unseen_product_rejected() -> None:
    """Exists, but never appeared in this session's tool results."""
    violations = check_reply(
        reply("Îți recomand acest produs.", refs=[2]),
        facts(existing={1, 2}, known={1}),
    )

    assert kinds(violations) == {"unseen_product"}
    assert "2" in str(violations[0].value)


def test_unseen_product_in_ui_rejected() -> None:
    violations = check_reply(
        reply("Îți arăt produsele.", refs=[1], ui=[1, 2]),
        facts(existing={1, 2}, known={1}),
    )

    assert kinds(violations) == {"unseen_product"}


def test_known_ids_pass() -> None:
    violations = check_reply(
        reply("Îți arăt produsele.", refs=[1, 2], ui=[1, 2]),
        facts(existing={1, 2, 3}, known={1, 2}),
    )

    assert violations == []


# --- names (B4, A6, A7) ---------------------------------------------------------------


@pytest.mark.parametrize(
    "index", range(len(seed_catalog())), ids=[e.name for e in seed_catalog()]
)
def test_seed_names_match_themselves(index: int) -> None:
    entry = seed_catalog()[index]

    unseen = scan(entry.name)
    known = scan(entry.name, known={entry.id})

    assert "unseen_name" in kinds(unseen), entry.name
    # Known by id: its name, its brand and any name or brand inside it pass. (Stock
    # claims inside a name, "3 bucăți", are not pinned here: see TESTS.md.)
    assert not kinds(known) & NAME_KINDS, (entry.name, known)


def test_seed_names_match_folded() -> None:
    """Case and accents ignored, punctuation is a space."""
    speech = "Îți recomand persil power gel deep clean detergent lichid."

    assert "unseen_name" in kinds(scan(speech))
    assert scan(speech, known={seed_id("Persil Power Gel")}) == []


def test_unseen_name_inside_a_sentence() -> None:
    speech = "Am găsit Boxa portabilă JBL Flip 6, la un preț bun."

    assert {"unseen_name", "unseen_brand"} <= kinds(scan(speech))


def test_name_known_by_id() -> None:
    speech = "Am găsit Boxa portabilă JBL Flip 6."

    assert scan(speech, known={seed_id("Boxă portabilă JBL Flip 6")}) == []


def test_name_known_by_session_text() -> None:
    """A6: a name in the session's tool results is known, whatever its id."""
    speech = "Un client o compară cu boxa portabilă JBL Flip 6."
    session_text = "un client spune ca boxa portabila jbl flip 6 suna mai bine"

    assert scan(speech, session_text=session_text) == []


def test_ratio_boundary() -> None:
    """A7: ratio ≥ 0.85 over a window as long as the name in words."""
    name = "protectie de saltea impermeabila din molton"
    at_threshold = "Protecție de saltea groasă din molton"
    below = "Husă de saltea impermeabilă din molton"

    def ratio(text: str) -> float:
        return difflib.SequenceMatcher(None, text, name, autojunk=False).ratio()

    assert ratio("protectie de saltea groasa din molton") == THRESHOLD
    assert ratio("husa de saltea impermeabila din molton") < THRESHOLD
    assert kinds(scan(at_threshold)) == {"unseen_name"}
    assert scan(below) == []


def test_near_name_above_threshold_is_matched() -> None:
    """A name with one number changed is still that name (ratio 0.97)."""
    assert "unseen_name" in kinds(scan("Un cuțit de bucătar Pro, lamă 25 cm."))


def test_known_limit_invented_name() -> None:
    """AC known limit: an invented name resembling nothing in the catalog passes."""
    assert scan("Îți recomand Hanoracul Zorblax Ultra 3000.") == []


# --- brands (B4, A7) ------------------------------------------------------------------


def test_brand_unseen() -> None:
    [violation] = scan("Avem și produse de la Samsung.")

    assert violation.kind == "unseen_brand"
    assert "samsung" in str(violation.value).casefold()


def test_brand_of_a_known_product_passes() -> None:
    known = {seed_id("Căști true wireless Samsung Galaxy Buds FE")}

    assert scan("Avem și produse de la Samsung.", known=known) == []


def test_brand_known_from_session_review() -> None:
    """A review that names JBL makes JBL known (A6)."""
    session_text = "un client spune ca boxa jbl suna mai bine"

    assert scan("Un client o compară cu o boxă JBL.", session_text=session_text) == []
    assert kinds(scan("Un client o compară cu o boxă JBL.")) == {"unseen_brand"}


def test_brand_multiword_with_symbols() -> None:
    for brand in ("Head & Shoulders", "L'Oréal Paris", "H&M", "Mr. Proper"):
        assert "unseen_brand" in kinds(scan(f"Avem produse {brand}.")), brand


@pytest.mark.parametrize("brand", ["Lee", "Omo", "Cif", "JBL", "Sony", "Nike"])
def test_short_brands_exact(brand: str) -> None:
    """A7: brands of ≤ 4 folded characters match only as an exact token."""
    assert kinds(scan(f"Am găsit ceva de la {brand}.")) == {"unseen_brand"}
    assert kinds(scan(f"Am găsit ceva de la {brand.lower()}.")) == {"unseen_brand"}


@pytest.mark.parametrize(
    "speech",
    [
        "Am o întrebare pentru Sonya.",  # sonya vs sony: 0.89 fuzzy, not exact
        "Am găsit niște nikes.",
        "Omor timpul.",  # omor vs omo: 0.86
        "Kevin Leer a scris o recenzie.",  # leer vs lee: 0.86
        "Am vorbit cu Clint.",  # clint vs clin: 0.89
        "Ducky e numele cățelului.",  # ducky vs duck: 0.89
    ],
)
def test_short_brands_no_fuzzy_match(speech: str) -> None:
    assert scan(speech) == []


def test_ariel_and_arielli_are_distinct() -> None:
    arielli = seed_id("Râșniță electrică de cafea Arielli")
    ariel = seed_id("Ariel Mountain Spring")

    assert scan("Râșnița Arielli e bună.", known={arielli}) == []
    assert scan("Detergentul Ariel e bun.", known={ariel}) == []
    assert kinds(scan("Detergentul Ariel e bun.", known={arielli})) == {"unseen_brand"}
    assert kinds(scan("Râșnița Arielli e bună.", known={ariel})) == {"unseen_brand"}


def test_brand_inside_a_known_brand_is_ignored() -> None:
    """`Heinner` inside a known `Heinner Home` (the kettle's brand stays unknown)."""
    pans = seed_id("Set tigăi cu strat ceramic, 3 piese")

    assert scan("Setul de la Heinner Home e bun.", known={pans}) == []
    assert kinds(scan("Fierbătorul este de la Heinner.", known={pans})) == {
        "unseen_brand"
    }


@pytest.mark.parametrize(
    "speech",
    [
        "Pur și simplu nu știu.",
        "Tricoul e din bumbac pur.",
        "Gătitul e un hobby frumos.",
        "Hobby-ul meu e alergarea.",
        "Este pur și simplu un hobby.",
    ],
)
def test_pur_and_hobby_not_scanned_as_brands(speech: str) -> None:
    assert scan(speech) == []


def test_pur_and_hobby_product_names_still_scanned() -> None:
    assert "unseen_name" in kinds(scan("Avem Pur Power Lemon, detergent de vase."))
    assert "unseen_name" in kinds(
        scan("Avem setul de prosoape Rainbow din bumbac turcesc, 4 piese.")
    )


# --- no false positives on the store's own texts (A7) ---------------------------------


def store_texts() -> list[str]:
    policies = [p["body"] for p in seed()["policies"]]
    fixed = [texts.REFUSAL, texts.SAFE_REPLY, texts.LIMIT_REACHED]
    examples = [
        "Nu găsesc informația asta în descrierea produsului.",
        "Un client spune că mărimea e mai mică.",
        "Mai mulți clienți spun că se spală ușor.",
        "Salut! Cu ce te pot ajuta azi?",
        "Cu plăcere! Mai cauți ceva?",
        "Acestea sunt singurele rezultate relevante.",
        "Am folosit mărimea ta salvată, M.",
        "Ce mărime porți de obicei?",
    ]
    return policies + fixed + examples


@pytest.mark.parametrize("speech", store_texts())
def test_no_false_positives_on_store_texts(speech: str) -> None:
    assert scan(speech) == []


# --- several kinds at once ------------------------------------------------------------


def test_violations_are_all_reported() -> None:
    violations = check_reply(
        reply("Boxa JBL costă 10 lei și mai sunt 9 bucăți.", refs=[999]),
        facts(
            existing={1},
            known={1},
            catalog=seed_catalog(),
            prices={4999},
            stocks={3},
        ),
    )

    assert {"unknown_product", "unseen_brand", "amount", "stock"} <= kinds(violations)


def test_violation_is_a_value_object() -> None:
    [violation] = check("Costă 10 lei.")

    assert isinstance(violation, Violation)
    assert violation == Violation(kind=violation.kind, value=violation.value)


# --- review round 1: A7/A9 tuned (user, 2026-11-29: "da") -----------------------------
# Measured on the real seed by the reviewer. (1) A fuzzy brand match counts only when
# the matched window is at least as long as the brand; "adidas" matches exactly only.
# (2) A stock-shaped phrase whose folded text occurs in this session's tool results is
# quoted data, not a claim. (3) `stoc … N` is dropped; a bare `N în stoc` is no claim.
# `session_text` is passed in the stored form: `normalize` of each tool result.


def seed_ids(brand: str) -> set[int]:
    return {e.id for e in seed_catalog() if e.brand == brand}


def seed_session_text(*ids: int) -> str:
    """The session text as the orchestrator stores it: each product, normalized."""
    products = seed_products()
    return "\n".join(
        normalize(json.dumps(products[i - 1], ensure_ascii=False)) for i in ids
    )


def test_adidasi_is_not_the_adidas_brand() -> None:
    """Romanian "adidași" (sneakers) is not Adidas: "adidas" matches exactly only."""
    speech = "Am găsit doi adidași Nike pentru tine."

    assert scan(speech, known=seed_ids("Nike")) == []
    assert "Adidas" not in {v.value for v in scan(speech)}


def test_lumina_is_not_the_luminarc_brand() -> None:
    """The word "lumină" (6 letters) is shorter than "luminarc" (8): no brand match."""
    assert scan("Lampa dă o lumină caldă.") == []
    assert scan("Lampa dă o lumină caldă.", known=seed_ids("Nike")) == []


@pytest.mark.parametrize(
    ("speech", "brand"),
    [
        ("Îți recomand Adidas Ultraboost.", "Adidas"),
        ("Îți recomand ADIDAS Ultraboost.", "Adidas"),
        ("Avem și un set Luminarc.", "Luminarc"),
        ("Avem și un set Luminark.", "Luminarc"),  # as long as the brand: fuzzy
    ],
)
def test_unseen_brand_still_caught_after_tuning(speech: str, brand: str) -> None:
    violations = scan(speech, known=seed_ids("Nike"))

    assert [(v.kind, v.value) for v in violations] == [("unseen_brand", brand)]


# Each speech quotes a variant attribute of its product (`pack: "N bucăți"`, as the
# tool result shows it); no stock value of the product equals N.
QUOTED_PACKS = [
    (
        "Vileda Microfibre Colors",
        "Lavetele Vileda vin în pachete de 4 bucăți sau 8 bucăți.",
    ),
    ("Gillette Mach3", "Varianta de 8 bucăți costă 79,99 lei."),
    ("Spontex Stop Grăsime", "Bureții vin câte 2 bucăți sau 10 bucăți."),
    ("Bref Power Aktiv Lemon", "Varianta de 3 bucăți costă 22,99 lei."),
]


def pack_facts(name: str) -> dict[str, Any]:
    product_id = seed_id(name)
    variants = seed_products()[product_id - 1]["variants"]
    return {
        "known": {product_id},
        "session_text": seed_session_text(product_id),
        "turn_text": seed_session_text(product_id),  # read this turn
        "prices": {v["price_minor"] for v in variants},
        "stocks": {v["stock"] for v in variants},
    }


@pytest.mark.parametrize(("name", "speech"), QUOTED_PACKS)
def test_stock_phrase_quoted_from_the_session_is_not_a_claim(
    name: str, speech: str
) -> None:
    assert scan(speech, **pack_facts(name)) == []


@pytest.mark.parametrize(("name", "speech"), QUOTED_PACKS)
def test_stock_number_not_in_the_session_still_checked(name: str, speech: str) -> None:
    violations = scan(f"{speech} Mai sunt 7 bucăți în stoc.", **pack_facts(name))

    assert [v.kind for v in violations] == ["stock"]
    assert "7" in str(violations[0].value)


def test_stock_phrase_quoted_from_another_product_is_a_claim() -> None:
    """Spontex comes in 2 and 10 pieces: "8 bucăți" is not in this session."""
    violations = scan(
        "Varianta de 8 bucăți e la reducere.", **pack_facts("Spontex Stop Grăsime")
    )

    assert [v.kind for v in violations] == ["stock"]
    assert "8" in str(violations[0].value)


def test_stock_phrase_in_session_matches_whole_words() -> None:
    """The session's "18 bucati" does not make "8 bucăți" quoted data."""
    violations = check("Mai sunt 8 bucăți.", session_text="setul are 18 bucati")

    assert [v.kind for v in violations] == ["stock"]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("Avem în stoc 3 culori.", []),  # `stoc … N` dropped
        ("Mărimea 42 în stoc.", []),  # bare `N în stoc`: no verb
        ("Produsul este în stoc, 5 bucăți.", [5]),  # `N bucăți` unchanged
    ],
)
def test_stock_claims_tuned(text: str, values: list[int]) -> None:
    assert stock_values(text) == values


@pytest.mark.parametrize("speech", ["Avem în stoc 3 culori.", "Mărimea 42 în stoc."])
def test_stock_form_tuned_no_violation(speech: str) -> None:
    assert check(speech, stocks={30}) == []


def test_stock_form_tuned_still_a_violation() -> None:
    violations = check("Produsul este în stoc, 5 bucăți.", stocks={30})

    assert [v.kind for v in violations] == ["stock"]


class _SpyText(str):
    """A session text that records being taken apart (iterated, translated, folded)."""

    used: list[str]

    def __new__(cls, value: str) -> _SpyText:
        spy = super().__new__(cls, value)
        spy.used = []
        return spy

    def translate(self, table: Any) -> str:
        self.used.append("translate")
        return super().translate(table)

    def __iter__(self) -> Any:
        self.used.append("iter")
        return super().__iter__()

    def casefold(self) -> str:
        self.used.append("casefold")
        return super().casefold()

    def lower(self) -> str:
        self.used.append("lower")
        return super().lower()

    def split(self, *args: Any, **kwargs: Any) -> list[str]:
        self.used.append("split")
        return super().split(*args, **kwargs)


def test_session_text_is_not_normalized_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 2: the session text is stored normalized once (when a tool result is
    learnt); `check_reply` only searches it, never folds or splits it again."""
    session_text = _SpyText(seed_session_text(seed_id("Gillette Mach3")))
    whole_text_folds: list[str] = []
    real_normalize = unicodedata.normalize

    def spy_normalize(form: Any, text: str) -> str:
        if len(text) > 1 and text in session_text:
            whole_text_folds.append(text[:40])
        return real_normalize(form, text)

    monkeypatch.setattr(unicodedata, "normalize", spy_normalize)

    violations = check(
        "Lamele de rezervă Gillette Mach3 sunt bune.",
        session_text=session_text,
        catalog=seed_catalog(),
    )

    assert violations == []  # found in the session text: the search still works
    assert session_text.used == []
    assert whole_text_folds == []


# --- review round 2 (core; user, 2026-11-30: "go with the recommended one for both") --
# (1) The quoted-data stock skip looks only at THIS TURN's tool results (`turn_text`,
# stored normalized like the session text), not the whole session. (2) A stock claim
# allows `mai`/`doar`/`numai`/`încă` between the verb and N, and before N with no verb.


def test_stock_phrase_quoted_from_an_earlier_turn_is_a_claim() -> None:
    """MAJGULL ("set de 2 bucăți") was shown in an earlier turn; this turn read the
    Nike hoodie (stocks include 15, not 2): "2 bucăți" is a stock claim."""
    majgull = seed_id("Draperii opace MAJGULL")
    hoodie = seed_id("Hanorac Nike Sportswear Club Fleece")

    violations = scan(
        "Din hanoracul Nike mai avem doar 2 bucăți.",
        known={majgull, hoodie},
        session_text=seed_session_text(majgull, hoodie),
        turn_text=seed_session_text(hoodie),
        stocks={15},
    )

    assert [v.kind for v in violations] == ["stock"]
    assert "2" in str(violations[0].value)


def test_stock_phrase_quoted_from_this_turn_still_passes() -> None:
    """The same session, but Gillette Mach3 (`pack: "8 bucăți"`) read this turn."""
    majgull = seed_id("Draperii opace MAJGULL")
    gillette = seed_id("Gillette Mach3")
    variants = seed_products()[gillette - 1]["variants"]

    violations = scan(
        "Varianta de 8 bucăți costă 79,99 lei.",
        known={majgull, gillette},
        session_text=seed_session_text(majgull, gillette),
        turn_text=seed_session_text(gillette),
        prices={v["price_minor"] for v in variants},
        stocks={v["stock"] for v in variants},
    )

    assert violations == []


def test_stock_phrase_in_this_turn_matches_whole_words() -> None:
    """This turn's "18 bucati" does not make "8 bucăți" quoted data."""
    violations = check(
        "Mai sunt 8 bucăți.",
        session_text="setul are 18 bucati",
        turn_text="setul are 18 bucati",
    )

    assert [v.kind for v in violations] == ["stock"]


def test_turn_text_is_not_normalized_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Like the session text, this turn's text is stored normalized, only searched."""
    stored = seed_session_text(seed_id("Gillette Mach3"))
    turn_text = _SpyText(stored)
    whole_text_folds: list[str] = []
    real_normalize = unicodedata.normalize

    def spy_normalize(form: Any, text: str) -> str:
        if len(text) > 1 and text in turn_text:
            whole_text_folds.append(text[:40])
        return real_normalize(form, text)

    monkeypatch.setattr(unicodedata, "normalize", spy_normalize)

    violations = check(
        "Varianta de 8 bucăți.", session_text=stored, turn_text=turn_text
    )

    assert violations == []  # quoted from this turn: the search still works
    assert turn_text.used == []
    assert whole_text_folds == []


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("Mai avem doar 3 în stoc.", [3]),
        ("Mai sunt doar 2 în stoc.", [2]),
        ("Avem încă 7 în stoc.", [7]),
        ("Doar 3 în stoc.", [3]),
        ("Avem inca 7 in stoc.", [7]),  # folded forms
        ("Mai sunt numai 4 pe stoc.", [4]),
        ("Numai 6 în stoc.", [6]),
        ("Încă 5 în stoc.", [5]),
        ("Mai are doar 1 în stoc.", [1]),
    ],
)
def test_stock_claims_with_adverbs(text: str, values: list[int]) -> None:
    assert stock_values(text) == values


@pytest.mark.parametrize(
    "speech",
    [
        "Mai avem doar 3 în stoc.",
        "Mai sunt doar 2 în stoc.",
        "Avem încă 7 în stoc.",
        "Doar 3 în stoc.",
    ],
)
def test_stock_claims_with_adverbs_are_checked(speech: str) -> None:
    violations = check(speech, stocks={30})

    assert [v.kind for v in violations] == ["stock"]


@pytest.mark.parametrize(
    "speech",
    [
        "Mărimea 42 în stoc.",
        "Fierbătorul Philips Seria 5000 e în stoc.",
        "Avem în stoc 3 culori.",
        "Fierbătorul Philips Seria 5000 e încă în stoc.",
    ],
)
def test_stock_adverbs_add_no_false_claim(speech: str) -> None:
    assert check(speech, stocks={30}) == []
