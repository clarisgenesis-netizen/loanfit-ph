"""Reads a decline reason with the model, then compares banks on that reason in code."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from loanfit.criteria import BankCriteria, find_criteria
from loanfit.eligibility import PASS, check_eligibility
from loanfit.llm import ask_structured
from loanfit.memory import Decline
from loanfit.profile import BorrowerProfile
from loanfit.prompts import READ_DECLINE

Category = Literal[
    "age at maturity", "income", "tenure", "loan amount", "loan term",
    "documents", "debts or affordability", "credit", "employment verification", "income source",
    "property", "other", "unclear",
]
NOT_GIVEN = "not given"


class DeclineReading(BaseModel):
    """The form the model fills in after reading the bank's words."""
    categories: list[Category]
    follow_up_question: str | None

    @property
    def is_vague(self) -> bool:
        return not self.categories or set(self.categories) == {"unclear"}


def read_decline(reason: str) -> DeclineReading:
    """One small model call."""
    return ask_structured(READ_DECLINE, reason, DeclineReading)


@dataclass(frozen=True)
class Limit:
    """How to find and compare one kind of published limit."""
    name: str
    find: Callable[[BankCriteria, BorrowerProfile], float | None]
    show: Callable[[float], str]
    is_maximum: bool  # for a maximum, a higher number is easier to meet


def _min_loan(row: BankCriteria, profile: BorrowerProfile) -> float | None:
    # BDO states its minimum for house and lot or townhouse, but not for condo.
    return None if row.bank == "BDO" and profile.property_type == "Condo" else row.min_loan


def _max_term(row: BankCriteria, profile: BorrowerProfile) -> float | None:
    return row.max_term_condo if profile.property_type == "Condo" else row.max_term_house


LIMITS = {
    "age at maturity": Limit("maximum age at maturity", lambda r, p: r.max_age, "{:g}".format, True),
    "income": Limit("minimum income", lambda r, p: r.min_income, "PHP {:,.0f}".format, False),
    "tenure": Limit("minimum tenure", lambda r, p: r.min_tenure, "{:g} years".format, False),
    "loan amount": Limit("minimum loan amount", _min_loan, "PHP {:,.0f}".format, False),
    "loan term": Limit("maximum term", _max_term, "{:g} years".format, True),
}

ADVICE = {
    "documents": "Complete the checklist before endorsing again. Items {bank} also asks for are listed first.",
    "debts or affordability": "This affects the whole file, not one bank. Review the affordability result first.",
    "credit": "No covered bank publishes a credit rule. Clarify the finding with {bank} before endorsing again. "
              "If it is a loan already paid, ask whether a certificate of full payment would help. "
              "The banks below fit the other published criteria only.",
    "employment verification": "Correct the employer or business contact details and ask {bank} whether it will "
                               "check again. Another bank may run a similar check.",
    "income source": "No published rule on accepted employers, countries or types of work is on file. Ask each "
                     "bank below whether it accepts this income source before endorsing.",
    "property": "The sources do not cover property rules. Ask {bank} what the issue was before endorsing again.",
    "other": "This reason is not a published limit, so it did not change the order.",
    "unclear": "The reason is still unclear, so it did not change the order.",
    NOT_GIVEN: "The cause is unknown, so the suggestions rest on published criteria only.",
}


@dataclass(frozen=True)
class Comparison:
    same_blocker: bool
    text: str


def compare(
    decline: Decline, bank: str, rows: list[BankCriteria], profile: BorrowerProfile
) -> list[Comparison]:
    """Compare another bank with the one that declined, on each declined limit."""
    results = []
    covered = {row.bank for row in rows}
    for category in decline.categories:
        limit = LIMITS.get(category)
        if limit is None or decline.bank not in covered:
            continue
        theirs = limit.find(find_criteria(rows, decline.bank, profile), profile)
        ours = limit.find(find_criteria(rows, bank, profile), profile)
        if theirs is None:
            text = f"{decline.bank} publishes no {limit.name}, so {bank} cannot be compared on it."
            results.append(Comparison(False, text))
        elif ours is None:
            results.append(Comparison(False, f"{bank} publishes no {limit.name}. Confirm with the bank."))
        else:
            easier = ours > theirs if limit.is_maximum else ours < theirs
            # Neutral words: "easier" could make an officer or a client expect an easier approval.
            how = "the same as" if ours == theirs else "higher than" if ours > theirs else "lower than"
            text = (f"{bank}'s {limit.name} is {limit.show(ours)}, "
                    f"{how} {decline.bank}'s {limit.show(theirs)}.")
            results.append(Comparison(not easier, text))
    return results


def met_published_limit(
    decline: Decline, rows: list[BankCriteria], profile: BorrowerProfile
) -> list[str]:
    """Point out a decline that the published limit does not explain."""
    if decline.bank not in {row.bank for row in rows}:
        return []
    checks = check_eligibility(profile, find_criteria(rows, decline.bank, profile)).checks
    passed = {check.name.lower() for check in checks if check.result == PASS}
    return [
        f"The borrower meets {decline.bank}'s published {LIMITS[category].name}, so the bank may use a "
        "stricter internal standard or may have read the file differently. Ask what it based this on."
        for category in decline.categories if category in LIMITS and category in passed
    ]


def advice(decline: Decline) -> list[str]:
    """What to do about reasons that are not published limits."""
    return [ADVICE[c].format(bank=decline.bank) for c in decline.categories if c in ADVICE]
