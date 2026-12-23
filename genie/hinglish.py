"""Deterministic Hinglish / Hindi / English constraint & intent extractor.

Preserves hard dietary, allergen, Jain, spice-negation, budget, quantity,
and checkout-confirmation signals without relying solely on LLM interpretation.
"""

import re
from typing import Literal

from pydantic import Field

from genie.schemas import Schema

HINDI_NUMBERS: dict[str, int] = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
}

HINGLISH_MARKERS = re.compile(
    r"\b(bhai|yaar|karo|karna|chahiye|nahi|mat|bilkul|andar|pehle|batao|hata|nikal|"
    r"daal|logon|liye|kitna|kitne|jaldi|thoda|zyada|kam|teekha|mirchi|pyaaz|lehsun|"
    r"haan|theek|order\s+karo|confirm\s+karo)\b",
    re.IGNORECASE,
)


class HardConstraints(Schema):
    """Hard constraints that MUST survive summarization, routing, and voice interruptions."""

    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    jain: bool = False
    allergens: list[str] = Field(default_factory=list)
    max_budget_inr: int | None = None
    max_spice_level: int | None = None
    max_eta_minutes: int | None = None
    quantity_hint: int | None = None
    detected_language: Literal["en", "hinglish"] = "en"


class SoftPreferences(Schema):
    """Soft preferences (e.g. weather, meal-time, cuisine cravings) that never override hard constraints."""

    preferred_cuisines: list[str] = Field(default_factory=list)
    meal_period: str | None = None
    weather_tags: list[str] = Field(default_factory=list)
    preferred_restaurants: list[str] = Field(default_factory=list)


class CheckoutSignal(Schema):
    """Strict classification of user checkout utterance (prevents false voice approvals)."""

    kind: Literal[
        "none", "preview_requested", "explicit_confirm", "cancel_or_modify"
    ] = "none"


def extract_hard_constraints(text: str) -> HardConstraints:
    """Extract deterministic hard constraints from English or Hinglish text."""
    low = text.lower()
    lang: Literal["en", "hinglish"] = (
        "hinglish" if HINGLISH_MARKERS.search(low) else "en"
    )

    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    jain = False
    if re.search(
        r"\b(jain|no\s+onion|without\s+onion|onion\s+garlic\s+(bilkul\s+)?nahi|"
        r"pyaaz\s+lehsun\s+(bilkul\s+)?nahi|bina\s+pyaaz)\b",
        low,
    ):
        diet = "jain"
        jain = True
    elif re.search(r"\b(veg|vegetarian|shakahari)\b", low) and not re.search(
        r"\bnon[-\s]?veg\b", low
    ):
        diet = "veg"
    elif re.search(r"\b(eggetarian|egg\s+only)\b", low):
        diet = "eggetarian"
    elif re.search(r"\bnon[-\s]?veg\b", low):
        diet = "nonveg"

    allergens: list[str] = []
    for label, pattern in (
        ("peanut", r"\b(peanuts?|moongfali|groundnuts?)\b"),
        ("milk", r"\b(dairy|milk|lactose|doodh)\b"),
        ("tree nut", r"\b(tree\s*nuts?|almonds?|cashews?|badam|kaju)\b"),
        ("gluten", r"\b(gluten)\b"),
        ("egg", r"\b(no\s+egg|egg\s+allergy|anda\s+nahi)\b"),
        ("soy", r"\b(soy|soya)\b"),
        ("shellfish", r"\b(shellfish|prawns?|shrimp)\b"),
    ):
        if re.search(pattern, low) and re.search(
            r"\b(no|without|exclude|excluding|allergic|allergy|avoid|nahi|mat|bina)\b",
            low,
        ):
            allergens.append(label)

    budget: int | None = None
    m_budget = re.search(
        r"(?:under|below|within|max|budget(?:\s+is)?|₹|rs\.?)\s*([0-9]{2,5})\b|"
        r"\b([0-9]{2,5})\s*(?:rupees?|rs\.?|₹)?\s*(?:ke\s+andar|tak|mein|under)\b",
        low,
    )
    if m_budget:
        val = m_budget.group(1) or m_budget.group(2)
        if val:
            budget = int(val)

    max_spice: int | None = None
    if re.search(
        r"\b(not\s+spicy|no\s+spice|non[-\s]?spicy|spicy\s+(bilkul\s+)?nahi|"
        r"teekha\s+(bilkul\s+)?nahi|kam\s+mirchi|mild\s+only)\b",
        low,
    ):
        max_spice = 2

    max_eta: int | None = None
    m_eta = re.search(
        r"\b(?:within|under|in)\s*([0-9]{1,3})\s*(?:min|mins|minutes)\b", low
    )
    if m_eta:
        max_eta = int(m_eta.group(1))

    qty: int | None = None
    m_qty = re.search(
        r"\b([0-9]{1,2})\s*(?:people|persons|logon|plates?|items?|pcs?)\b", low
    )
    if m_qty:
        qty = int(m_qty.group(1))
    else:
        for word, num in HINDI_NUMBERS.items():
            if re.search(
                rf"\b{word}\s+(?:logon|plates?|naan|roti|biryani|items?)\b", low
            ):
                qty = num
                break

    return HardConstraints(
        diet=diet,
        jain=jain,
        allergens=sorted(set(allergens)),
        max_budget_inr=budget,
        max_spice_level=max_spice,
        max_eta_minutes=max_eta,
        quantity_hint=qty,
        detected_language=lang,
    )


def merge_hard_constraints(
    existing: HardConstraints, incoming: HardConstraints
) -> HardConstraints:
    """Tighten hard constraints across turns without ever relaxing prior safety rules."""
    # Jain is strictly narrower than veg; never relax jain -> veg or veg -> nonveg.
    diet = existing.diet
    if incoming.diet is not None:
        if (
            diet is None
            or incoming.diet == "jain"
            or (diet == "nonveg" and incoming.diet in {"veg", "eggetarian"})
        ):
            diet = incoming.diet
        elif diet == "eggetarian" and incoming.diet == "veg":
            diet = "veg"

    budgets = [
        b for b in (existing.max_budget_inr, incoming.max_budget_inr) if b is not None
    ]
    spices = [
        s for s in (existing.max_spice_level, incoming.max_spice_level) if s is not None
    ]
    etas = [
        e for e in (existing.max_eta_minutes, incoming.max_eta_minutes) if e is not None
    ]

    return HardConstraints(
        diet=diet,
        jain=existing.jain or incoming.jain,
        allergens=sorted(set(existing.allergens) | set(incoming.allergens)),
        max_budget_inr=min(budgets) if budgets else None,
        max_spice_level=min(spices) if spices else None,
        max_eta_minutes=min(etas) if etas else None,
        quantity_hint=incoming.quantity_hint or existing.quantity_hint,
        detected_language="hinglish"
        if "hinglish" in {existing.detected_language, incoming.detected_language}
        else "en",
    )


def classify_checkout_signal(text: str) -> CheckoutSignal:
    """Distinguish explicit checkout approval from ambiguous speech or modifications.

    Ambiguous acknowledgements ('ok', 'hmm', 'yeah', 'theek hai') return 'none'
    and MUST NOT authorize place_order.
    """
    low = text.strip().lower()
    if re.search(
        r"\b(hata\s+do|remove|cancel|change|badal|replace|add\s+karo|wait|ruko|ek\s+minute|stop)\b",
        low,
    ):
        return CheckoutSignal(kind="cancel_or_modify")
    if re.search(
        r"\b(total\s+batao|preview|show\s+total|kitna\s+hua|before\s+confirm|confirm\s+karne\s+se\s+pehle)\b",
        low,
    ):
        return CheckoutSignal(kind="preview_requested")
    if re.search(
        r"\b(yes[\s,]+(please\s+)?(place|confirm)\s+(the\s+)?order|"
        r"confirm\s+(and\s+)?place\s+(the\s+)?order|"
        r"haan[\s,]+order\s+(place|confirm)\s+karo|"
        r"place\s+the\s+order\s+now)\b",
        low,
    ):
        return CheckoutSignal(kind="explicit_confirm")
    return CheckoutSignal(kind="none")
