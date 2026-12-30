"""Runs the endorsement plan step by step and records what each step did."""
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from openai import OpenAIError

from config import DEFAULT_INTEREST_RATE
from loanfit.affordability import AffordabilityResult, check_affordability
from loanfit.criteria import BankCriteria
from loanfit.documents import combined_checklist
from loanfit.explain import (
    CheckedExplanation, PlanExplanation, build_facts, check_sources, explain_plan, label_cards,
)
from loanfit.llm import ModelAnswerError
from loanfit.profile import BorrowerProfile
from loanfit.rag import Passage, cards_for
from loanfit.ranking import BankReview, Ranking, rank_banks, review_bank

logger = logging.getLogger("loanfit.planner")


class StepError(Exception):
    """A step failed, so the plan stops instead of guessing."""


@dataclass(frozen=True)
class Step:
    name: str
    result: str
    status: str  # "ok" or "error"
    latency_ms: int


@dataclass
class StepLog:
    """The list of steps shown in the UI and written to the log."""
    steps: list[Step] = field(default_factory=list)

    def run(self, name: str, action: Callable, summary: Callable[..., str]):
        """Do one step, time it, and record a one-line result."""
        start = time.perf_counter()
        try:
            output = action()
            result = summary(output)
        except (OpenAIError, ModelAnswerError):
            self._add(name, "The model did not give a usable answer.", "error", start)
            raise
        except Exception as error:
            self._add(name, "The step failed.", "error", start)
            logger.exception("Step failed: %s", name)
            raise StepError(name) from error
        self._add(name, result, "ok", start)
        return output

    def _add(self, name: str, result: str, status: str, start: float) -> None:
        step = Step(name, result, status, round((time.perf_counter() - start) * 1000))
        self.steps.append(step)
        # The log holds the step, status and time only, never the borrower's figures.
        logger.info(json.dumps({
            "event": "plan_step", "step": name, "status": status, "latency_ms": step.latency_ms,
        }))


@dataclass(frozen=True)
class EndorsementPlan:
    profile: BorrowerProfile
    first_choice: BankReview
    ranking: Ranking
    affordability: AffordabilityResult
    checklist: list[tuple[str, list[str]]]
    cards: dict[str, list[Passage]]
    overview: str | None  # None when the model was unavailable
    explanations: dict[str, CheckedExplanation]
    steps: tuple[Step, ...]


def _names(reviews: tuple[BankReview, ...]) -> str:
    return ", ".join(r.bank for r in reviews) or "none"


def build_plan(
    profile: BorrowerProfile,
    rows: list[BankCriteria],
    rules: dict,
    annual_rate: float = DEFAULT_INTEREST_RATE,
    explain: Callable[[str], PlanExplanation] = explain_plan,
) -> EndorsementPlan:
    """First-choice pre-check, companion banks, one checklist, then the explanation."""
    log = StepLog()
    first = log.run(
        "Pre-check the client's first choice",
        lambda: review_bank(profile, profile.first_choice_bank, rows, rules),
        lambda r: f"{r.bank}: {r.eligibility.status}.",
    )
    ranking = log.run(
        "Check and rank the other banks",
        lambda: rank_banks(profile, rows, rules, exclude=(first.bank,)),
        lambda r: f"Companion banks: {_names(r.picks)}. Not fitting: {_names(r.not_fitting)}.",
    )
    affordability = log.run(
        "Estimate affordability",
        lambda: check_affordability(profile, annual_rate),
        lambda a: "Within our assumed limit." if a.within_limit else "Over our assumed limit.",
    )
    chosen = (first, *ranking.picks)
    checklist = log.run(
        "Build one combined checklist",
        lambda: combined_checklist([r.documents for r in chosen], rules),
        lambda items: f"{len(items)} items still needed for {len(chosen)} banks.",
    )
    cards = log.run(
        "Retrieve the source cards",
        lambda: {r.bank: cards_for(rows, r.eligibility.criteria) for r in chosen},
        lambda c: f"{sum(map(len, c.values()))} cards for {len(c)} banks.",
    )

    labels = label_cards(cards)
    overview, explanations = None, {}
    try:
        answer = log.run(
            "Explain the plan with the model",
            lambda: explain(build_facts(
                profile, first, ranking.picks, affordability, labels, rules)),
            lambda a: f"{len(a.banks)} explanations written.",
        )
    except (OpenAIError, ModelAnswerError):
        pass  # the checks above are still valid, so the plan is shown without explanations
    else:
        overview = answer.overview
        explanations = log.run(
            "Verify the cited sources",
            lambda: check_sources(answer, list(cards), labels),
            lambda kept: f"{len(kept)} of {len(chosen)} explanations have valid sources.",
        )
    return EndorsementPlan(
        profile, first, ranking, affordability, checklist, cards,
        overview, explanations, tuple(log.steps),
    )
