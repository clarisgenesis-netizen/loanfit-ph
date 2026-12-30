"""Asks the model to explain the plan, then checks its sources. The model decides nothing."""
import json
from dataclasses import dataclass

from pydantic import BaseModel

from loanfit.affordability import AffordabilityResult
from loanfit.declines import Comparison, advice
from loanfit.documents import describe
from loanfit.llm import ask_structured
from loanfit.memory import Decline
from loanfit.profile import BorrowerProfile
from loanfit.prompts import EXPLAIN_PLAN
from loanfit.rag import Passage
from loanfit.ranking import BankReview


class BankExplanation(BaseModel):
    """The exact shape the model must fill in for each bank."""
    bank: str
    explanation: str
    card_ids: list[str]


class PlanExplanation(BaseModel):
    overview: str
    banks: list[BankExplanation]


@dataclass(frozen=True)
class CheckedExplanation:
    text: str
    sources: tuple[Passage, ...]


def label_cards(cards: dict[str, list[Passage]]) -> dict[str, Passage]:
    """Give every card a short label (C1, C2...) that the model can cite."""
    every_card = [card for bank_cards in cards.values() for card in bank_cards]
    return {f"C{number}": card for number, card in enumerate(every_card, start=1)}


def build_facts(
    profile: BorrowerProfile,
    roles: list[tuple[BankReview, str]],
    affordability: AffordabilityResult,
    labels: dict[str, Passage],
    rules: dict,
    declines: tuple[Decline, ...] = (),
    comparisons: dict[str, list[Comparison]] | None = None,
) -> str:
    """Everything the model may use, as JSON. Each role says why that bank is on the list."""
    # Without these facts the model cannot tell which source rules apply to this borrower.
    facts = {
        "borrower": {
            "borrower_type": profile.borrower_type,
            "ofw_type": profile.ofw_type or "not applicable",
            "property_type": profile.property_type,
            "earns_commission": profile.earns_commission,
            "licensed_broker": profile.licensed_broker,
        },
        "affordability": affordability.detail,
        "banks": [{
            "bank": review.bank,
            "role": role,
            "result": review.eligibility.status,
            "checks": [
                {"check": c.name, "result": c.result, "detail": c.detail,
                 "confirm_with_bank": c.confirm}
                for c in review.eligibility.checks
            ],
            "documents_still_needed": [describe(m, rules) for m in review.documents.missing],
            "reminders": list(review.documents.reminders),
            "cards": {i: c.text for i, c in labels.items() if c.bank == review.bank},
        } for review, role in roles],
    }
    if declines:
        facts["declines"] = [
            {"bank": d.bank, "reasons": d.categories, "advice": advice(d)} for d in declines
        ]
        for entry in facts["banks"]:
            entry["compared_with_decline"] = [
                {"same_blocker": c.same_blocker, "detail": c.text}
                for c in (comparisons or {}).get(entry["bank"], [])
            ]
    return json.dumps(facts, ensure_ascii=False)


def explain_plan(facts: str) -> PlanExplanation:
    """One model call for the whole plan."""
    return ask_structured(EXPLAIN_PLAN, facts, PlanExplanation)


def check_sources(
    answer: PlanExplanation, banks: list[str], labels: dict[str, Passage]
) -> dict[str, CheckedExplanation]:
    """Keep an explanation only if it cites at least one real card, all from its own bank."""
    checked = {}
    for entry in answer.banks:
        if entry.bank not in banks or not entry.card_ids:
            continue
        cited = [labels.get(card_id) for card_id in dict.fromkeys(entry.card_ids)]
        if all(card is not None and card.bank == entry.bank for card in cited):
            checked[entry.bank] = CheckedExplanation(entry.explanation, tuple(cited))
    return checked
