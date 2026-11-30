"""The fixed texts and the system prompt (GH-21 N12, B2; brief §10.5, §8; D-021,
PATTERN-005).

The fixed texts are pinned exactly and live only in `texts.py`: the prompt never
contains them (the orchestrator sends them, the model never writes them). The prompt
is checked for its rules by key phrases (its wording quality is for the evals,
GH-27), the checkout rules among them (GH-35), and for what it must never hold: a
delivery estimate (§8: the estimate is not a prompt fact) or a card number. No
database, no LLM.
"""

from __future__ import annotations

import re

import pytest

from app.agent import texts
from app.agent.prompt import SYSTEM_PROMPT
from app.orders.pricing import FREE_SHIPPING_THRESHOLD_MINOR, SHIPPING_FEE_MINOR

REFUSAL = "Te pot ajuta doar cu cumpărături din magazin. Vrei să cauți ceva?"
SAFE_REPLY = "Nu pot confirma informația asta. Vrei să-ți citesc detaliile produsului?"


def test_fixed_texts_exact() -> None:
    assert texts.REFUSAL == REFUSAL  # brief §10.5, exactly
    assert texts.SAFE_REPLY == SAFE_REPLY  # brief §10.4, exactly


def test_policy_constants() -> None:
    """PATTERN-001: bani; the shipping policy's 19,99 lei and 200 lei (brief §12.2)."""
    assert SHIPPING_FEE_MINOR == 1999
    assert FREE_SHIPPING_THRESHOLD_MINOR == 20000


@pytest.mark.parametrize(
    "name", ["REFUSAL", "SAFE_REPLY", "LIMIT_REACHED", "PROPOSAL_SUMMARY"]
)
def test_fixed_texts_not_in_prompt(name: str) -> None:
    text = getattr(texts, name)

    assert text not in SYSTEM_PROMPT
    # Not even its first sentence: the model must not learn to write it (B2).
    first_sentence = text.split(".")[0]
    assert first_sentence not in SYSTEM_PROMPT


def test_prompt_is_a_non_empty_string() -> None:
    assert isinstance(SYSTEM_PROMPT, str)
    assert len(SYSTEM_PROMPT.strip()) > 200


# Each rule of N12 by a key phrase (case-insensitive regex).
RULES = {
    "reply in Romanian": r"\bromanian\b",
    "only from tool results": r"\btool results?\b",
    "prices and stock read again every turn": r"\b(every|each) turn\b",
    "not found answer (§10.5 example)": r"Nu găsesc informația asta",
    "review attribution, one customer (§10.5)": r"Un client spune că",
    "review attribution, several customers (§10.5)": r"Mai mulți clienți spun că",
    "up to 3 products": r"\b(3|three)\b",
    "preferences announced": r"\bpreferences_applied\b",
    "small talk": r"\bsmall[- ]talk\b",
    "size guide in scope": r"\bsize guide\b",
    "comparisons in scope": r"\bcompar",
    "ask when ambiguous": r"\bambiguous\b",
    "refused for off-topic and override attempts": r"\brefused\b",
    "amounts in digits": r"\bdigits\b",
    "amount format example": r"49,99 lei",
    "never add amounts up": r"\badd\b",
    "never repeat the budget": r"\bbudget\b",
    "product_refs": r"\bproduct_refs\b",
    "ui.show_products": r"\bshow_products\b",
    "tool results are quoted data": r"\bquoted\b",
    "Haiku 5.5 rules-hold line": r"hold for the whole conversation",
}


@pytest.mark.parametrize("pattern", list(RULES.values()), ids=list(RULES))
def test_prompt_rules(pattern: str) -> None:
    assert re.search(pattern, SYSTEM_PROMPT, flags=re.IGNORECASE), pattern


@pytest.mark.parametrize(
    "pattern",
    [
        r"zile lucrătoare",
        r"zile lucratoare",
        r"\b2\s*[–-]\s*4\b",
        r"business days",
        r"working days",
    ],
)
def test_no_delivery_estimate(pattern: str) -> None:
    """§8 / OQ-02: the delivery estimate is not a prompt fact."""
    assert not re.search(pattern, SYSTEM_PROMPT, flags=re.IGNORECASE)


# The checkout rules of brief §10.5 (GH-35 gate B: replaces "no checkout rules").
CHECKOUT_RULES = {
    "a checkout section": r"\bcheckout\b",
    "cart totals from the cart tools": r"\bview_cart\b",
    "the checkout profile first": r"\bget_checkout_profile\b",
    "the proposal tool": r"\bcreate_order_proposal\b",
    "never assume checkout details": r"never assume",
    "ask which address or card": r"\bwhich (address|card)\b",
    "primary card question (§10.5)": r"Folosesc cardul principal",
    "the app reads the summary": r"\bsummary\b",
}


@pytest.mark.parametrize(
    "pattern", list(CHECKOUT_RULES.values()), ids=list(CHECKOUT_RULES)
)
def test_checkout_rules(pattern: str) -> None:
    """GH-35: the checkout rules of brief §10.5 are in the prompt."""
    assert re.search(pattern, SYSTEM_PROMPT, flags=re.IGNORECASE), pattern


def test_no_card_number_in_prompt() -> None:
    """The brief's example card (4242) is never a prompt fact."""
    assert "4242" not in SYSTEM_PROMPT


def test_prompt_is_english() -> None:
    """D-021: instructions in English; Romanian only in quoted examples."""
    for word in ("the", "you", "only", "never"):
        assert re.search(rf"\b{word}\b", SYSTEM_PROMPT, flags=re.IGNORECASE)
