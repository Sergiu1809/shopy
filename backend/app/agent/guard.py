"""The output guard (GH-21 B4, N3–N5, A6–A9; brief §10.4; PATTERN-004, D-010).

Pure: no database, no LLM. `check_reply(reply, facts)` lists every violation of a
parsed reply against what the orchestrator gathered (`GuardFacts`):
- ids: each id in `product_refs` and `ui` exists in the store and appeared in this
  session's tool results;
- names and brands: catalog names and store brands found in the speech (folded,
  fuzzy over a window as long as the name in words, ratio ≥ 0.85; a fuzzy brand
  window at least as long as the brand in characters) must belong to a product of
  this session or occur in its tool results;
- money: each amount (digits next to `lei`, `leu`, `RON`, or `… lei și … bani`) must
  equal, in bani, a price in this turn's tool results or a policy constant;
- stock: a number right before `bucată/bucăți/buc.`, `N (în|pe) stoc` right after a
  verb (`avem`, `are`, `sunt`, `e`, `este`) or after `mai`/`doar`/`numai`/`încă`
  (with or without the verb), or `stoc: N` / `stoc(ul) e/este (de) N` must equal a
  stock value in this turn's tool results, unless the phrase is part of a matched
  catalog name or occurs, as whole words, in this turn's tool results (quoted data,
  such as a variant's `pack: "8 bucăți"`).
Known limit: an invented name that resembles no catalog name is not caught.
"""

import difflib
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.agent.reply import AgentReply
from app.orders.pricing import FREE_SHIPPING_THRESHOLD_MINOR, SHIPPING_FEE_MINOR

RATIO = 0.85
# Brands this short match only as the exact words (A7): "Lee", "Omo", "JBL", "Sony".
SHORT_BRAND_CHARS = 4
# Brands that are also Romanian words once folded match only exactly (A7):
# "adidași" (sneakers) folds to "adidasi", one letter from "adidas".
EXACT_BRANDS = frozenset({"adidas"})
# Store brands that are everyday Romanian words: their products' names are still
# scanned, the brand alone is not ("pur și simplu", "un hobby").
NOT_SCANNED_BRANDS = frozenset({"pur", "hobby"})
POLICY_AMOUNTS = frozenset({SHIPPING_FEE_MINOR, FREE_SHIPPING_THRESHOLD_MINOR})
# Kept in a word: letters, digits, `&` ("H&M") and the apostrophe ("Levi's").
_WORD_SYMBOLS = frozenset("&'")
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'"})


@dataclass(frozen=True)
class CatalogEntry:
    id: int
    name: str
    brand: str


@dataclass(frozen=True)
class GuardFacts:
    existing_ids: set[int]  # of the ids the reply names, those in the store
    known_ids: set[int]  # every product id in this session's tool results
    session_text: str  # this session's tool results, each `normalize`d, one per line
    turn_text: str  # this turn's tool results, the same form
    catalog: list[CatalogEntry]  # every product of the store
    prices: set[int]  # every `price_minor` in this turn's tool results
    stocks: set[int]  # every `stock` in this turn's tool results


@dataclass(frozen=True)
class Violation:
    kind: str  # schema, max_tokens, unknown_product, unseen_product, unseen_name,
    # unseen_brand, amount, stock
    value: str


@dataclass(frozen=True)
class Amount:
    minor: int
    span: tuple[int, int]
    text: str


@dataclass(frozen=True)
class StockClaim:
    value: int
    span: tuple[int, int]
    text: str


# --- folding and words ----------------------------------------------------------------


def fold(text: str) -> str:
    """Case and accents ignored (also the tools' brand filter, A10): NFKD, marks
    dropped, casefold."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


@dataclass(frozen=True)
class _Word:
    text: str  # folded
    start: int  # span in the original text
    end: int


def _words(text: str) -> list[_Word]:
    """Folded words with their spans in `text`; anything else separates words."""
    words: list[_Word] = []
    current: list[str] = []
    start = 0
    for index, char in enumerate(text.translate(_APOSTROPHES)):
        folded = fold(char)
        if folded and all(c.isalnum() or c in _WORD_SYMBOLS for c in folded):
            if not current:
                start = index
            current.append(folded)
        elif folded == "" and current:
            continue  # a combining mark inside a word
        elif current:
            words.append(_Word("".join(current), start, index))
            current = []
    if current:
        words.append(_Word("".join(current), start, len(text)))
    return words


def normalize(text: str) -> str:
    """Folded words joined by one space: the form names are compared in."""
    return " ".join(word.text for word in _words(text))


# Catalog names and brands repeat on every guard run; speech and session text don't.
_catalog_form = lru_cache(maxsize=4096)(normalize)


# --- money (N3, A8) -------------------------------------------------------------------

_SPACES = str.maketrans({"\u00a0": " ", "\u202f": " ", "\u2009": " "})
_NUMBER = r"(?<![\w.,])(?<!\d[.,])(\d{1,3}(?:[. ]\d{3})+|\d+)(?:[,.](\d{1,2}))?(?![\d])"
_AMOUNT = re.compile(
    rf"{_NUMBER}[ ]*(?:de[ ]+)?(?:lei|leu|ron)\b"
    r"(?:[ ]+(?:și|si|şi)[ ]+(\d{1,2})[ ]+(?:de[ ]+)?bani\b)?"
    rf"|\b(?:ron|lei)[ ]+{_NUMBER}"
    rf"|(?<![\w.,])(\d+)[ ]+(?:de[ ]+)?bani\b",
    re.IGNORECASE,
)


def _minor(whole: str, fraction: str | None) -> int:
    lei = int(re.sub(r"[. ]", "", whole))
    bani = 0 if fraction is None else int(fraction.ljust(2, "0"))
    return lei * 100 + bani


def extract_amounts(text: str) -> list[Amount]:
    """Every amount of money written in digits, in text order, in bani."""
    found = []
    for match in _AMOUNT.finditer(text.translate(_SPACES)):
        whole, fraction, extra_bani, prefix_whole, prefix_fraction, lone_bani = (
            match.groups()
        )
        if whole is not None:
            minor = _minor(whole, fraction)
            if extra_bani is not None:
                minor = _minor(whole, None) + int(extra_bani)
        elif prefix_whole is not None:
            minor = _minor(prefix_whole, prefix_fraction)
        else:
            minor = int(lone_bani)
        found.append(Amount(minor, match.span(), text[match.start() : match.end()]))
    return found


# --- stock (N4, A9) -------------------------------------------------------------------

# Option (b), user 2026-11-29: the bare `stoc N` ("Avem în stoc 3 culori") is no
# claim; `N în stoc` is one only right after a verb ("Mărimea 42 în stoc" is not).
# Review round 2, user 2026-11-30: `mai`/`doar`/`numai`/`încă` may sit between the
# verb and N ("Mai avem doar 3 în stoc"), or stand before N alone ("Doar 3 în stoc").
_ADVERB = r"(?:mai|doar|numai|încă|inca)"
_STOCK = re.compile(
    r"(?<![\w.,])(\d+)[ ]+(?:de[ ]+)?(?:bucată|bucata|bucăți|bucati|buc\.)"
    rf"|(?<![\w])(?:(?:avem|are|sunt|e|este)(?:[ ]+{_ADVERB})*|{_ADVERB})"
    r"[ ]+(\d+)[ ]+(?:(?:în|in|pe)[ ]+)?stoc\b"
    r"|\bstoc(?:ul)?(?:[ ]*:[ ]*|[ ]+(?:este|e)[ ]+(?:de[ ]+)?)(\d+)(?![\d,.]\d)",
    re.IGNORECASE,
)


def extract_stock_claims(text: str) -> list[StockClaim]:
    """Every number right next to a stock word, in text order (A9)."""
    claims = []
    for match in _STOCK.finditer(text.translate(_SPACES)):
        number = next(group for group in match.groups() if group is not None)
        claims.append(
            StockClaim(int(number), match.span(), text[match.start() : match.end()])
        )
    return claims


# --- names and brands (B4, A6, A7) ----------------------------------------------------


@dataclass(frozen=True)
class _Match:
    first: int  # word indexes, end exclusive
    last: int
    kind: str  # unseen_name | unseen_brand
    value: str
    known: bool


def _windows(
    words: Sequence[str], target: str, *, fuzzy: bool
) -> Iterable[tuple[int, int, str]]:
    """Each run of words as long as `target` in words that matches it."""
    size = target.count(" ") + 1
    matcher = difflib.SequenceMatcher(None, autojunk=False)
    matcher.set_seq2(target)
    for first in range(len(words) - size + 1):
        window = " ".join(words[first : first + size])
        if not fuzzy:
            if window == target:
                yield first, first + size, window
            continue
        matcher.set_seq1(window)
        if (
            matcher.real_quick_ratio() >= RATIO
            and matcher.quick_ratio() >= RATIO
            and matcher.ratio() >= RATIO
        ):
            yield first, first + size, window


def _scan(
    words: Sequence[str], facts: GuardFacts, in_session: Callable[..., bool]
) -> list[_Match]:
    matches = []
    known_brands = {
        _catalog_form(e.brand) for e in facts.catalog if e.id in facts.known_ids
    }
    brands: dict[str, str] = {}
    for entry in facts.catalog:
        name = _catalog_form(entry.name)
        if name:
            for first, last, window in _windows(words, name, fuzzy=True):
                known = entry.id in facts.known_ids or in_session(name, window)
                matches.append(_Match(first, last, "unseen_name", entry.name, known))
        brands.setdefault(_catalog_form(entry.brand), entry.brand)
    for brand, shown in brands.items():
        if not brand or brand in NOT_SCANNED_BRANDS:
            continue
        fuzzy = len(brand) > SHORT_BRAND_CHARS and brand not in EXACT_BRANDS
        for first, last, window in _windows(words, brand, fuzzy=fuzzy):
            if len(window) < len(brand):
                continue  # "lumina" is not "luminarc" (A7)
            known = brand in known_brands or in_session(brand, window)
            matches.append(_Match(first, last, "unseen_brand", shown, known))
    return matches


# --- the check ------------------------------------------------------------------------


def check_reply(reply: AgentReply, facts: GuardFacts) -> list[Violation]:
    """Every violation, in this order: ids, names and brands, amounts, stock."""
    violations: list[Violation] = []

    def add(kind: str, value: str) -> None:
        violation = Violation(kind, value)
        if violation not in violations:
            violations.append(violation)

    ids = list(reply.product_refs)
    for ui in reply.ui:
        ids.extend(ui.product_ids)
    for product_id in dict.fromkeys(ids):
        if product_id not in facts.existing_ids:
            add("unknown_product", str(product_id))
        elif product_id not in facts.known_ids:
            add("unseen_product", str(product_id))

    def in_text(stored: str, *texts: str) -> bool:
        """Whole words of a stored text, searched as stored (never re-folded)."""
        return any(
            re.search(rf"(?<!\S){re.escape(text)}(?!\S)", stored) for text in texts
        )

    def in_session(*texts: str) -> bool:
        return in_text(facts.session_text, *texts)

    speech = reply.speech
    words = _words(speech)
    matches = _scan([w.text for w in words], facts, in_session)
    known_spans = [(m.first, m.last) for m in matches if m.known]
    for m in matches:
        inside_known = any(a <= m.first and m.last <= b for a, b in known_spans)
        if not m.known and not inside_known:
            add(m.kind, m.value)

    allowed = facts.prices | POLICY_AMOUNTS
    for amount in extract_amounts(speech):
        if amount.minor not in allowed:
            add("amount", amount.text)

    # A stock-shaped phrase inside a catalog name ("Islande, 6 bucăți") is the name.
    name_spans = [
        (words[m.first].start, words[m.last - 1].end)
        for m in matches
        if m.kind == "unseen_name"
    ]
    for claim in extract_stock_claims(speech):
        start, end = claim.span
        if any(a <= start and end <= b for a, b in name_spans):
            continue
        if in_text(facts.turn_text, normalize(claim.text)):
            continue  # quoted this turn, such as a variant's `pack: "8 bucăți"` (A9)
        if claim.value not in facts.stocks:
            add("stock", claim.text)
    return violations
