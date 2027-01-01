"""Runs the endorsement plan step by step and records what each step did."""
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from openai import OpenAIError

from config import DEFAULT_INTEREST_RATE
from loanfit.affordability import AffordabilityResult, check_affordability
from loanfit.criteria import BankCriteria, find_criteria
from loanfit.declines import Comparison, DeclineReading, advice, compare, met_published_limit, read_decline
from loanfit.documents import check_documents, combined_checklist, describe
from loanfit.explain import (
    CheckedExplanation, PlanExplanation, build_facts, check_sources, explain_plan, label_cards,
)
from loanfit.guardrails import WITHHELD_MESSAGE, InputBlocked, check_input, check_wording
from loanfit.llm import ModelAnswerError
from loanfit.memory import CaseMemory
from loanfit.profile import BorrowerProfile
from loanfit.rag import Passage, cards_for
from loanfit.ranking import BankReview, Ranking, rank_banks, review_bank
from loanfit.tracing import span, traced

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
    masked: tuple[str, ...] = ()  # kinds of personal data hidden by the input guardrail

    def run(self, name: str, action: Callable, summary: Callable[..., str]):
        """Do one step, time it, and record a one-line result."""
        start = time.perf_counter()
        with span(name) as current:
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
            current.set_attribute("result", result)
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


def _explain(
    log: StepLog,
    explain: Callable[[str], PlanExplanation],
    cards: dict[str, list[Passage]],
    make_facts: Callable[[dict[str, Passage]], str],
) -> tuple[str | None, dict[str, CheckedExplanation]]:
    """Get the model's explanation and verify its sources. Shared by both plans."""
    labels = label_cards(cards)
    try:
        answer = log.run(
            "Explain the banks with the model",
            lambda: explain(make_facts(labels)),
            lambda a: f"{len(a.banks)} explanations written.",
        )
    except (OpenAIError, ModelAnswerError):
        return None, {}  # the checks are still valid, so the plan shows without explanations
    kept = log.run(
        "Verify the cited sources",
        lambda: check_sources(answer, list(cards), labels),
        lambda k: f"{len(k)} of {len(cards)} explanations have valid sources.",
    )
    return log.run(
        "Check the wording",
        lambda: _screen(answer.overview, kept),
        lambda r: f"{len(kept) - len(r[1]) + (r[0] != answer.overview)} texts withheld.",
    )


def _screen(
    overview: str, explanations: dict[str, CheckedExplanation]
) -> tuple[str, dict[str, CheckedExplanation]]:
    """Output guardrail: drop any text that promises approval or chooses for the client."""
    safe = {bank: e for bank, e in explanations.items() if not check_wording(e.text)}
    return (WITHHELD_MESSAGE if check_wording(overview) else overview), safe


def guard_input(text: str, log: StepLog) -> str:
    """Input guardrail: return the masked text, or stop before any model call."""
    checked = log.run("Check the typed text", lambda: check_input(text), lambda c: c.summary)
    log.masked = tuple(dict.fromkeys([*log.masked, *checked.masked]))
    if checked.blocked:
        raise InputBlocked
    return checked.text


def compare_all(
    memory: CaseMemory, rows: list[BankCriteria], profile: BorrowerProfile
) -> dict[str, list[Comparison]]:
    """Compare every bank that has not declined with every decline so far."""
    others = sorted({row.bank for row in rows} - set(memory.declined))
    return {
        bank: [c for d in memory.declines for c in compare(d, bank, rows, profile)]
        for bank in others
    }


def same_blocker_banks(comparisons: dict[str, list[Comparison]]) -> set[str]:
    return {bank for bank, found in comparisons.items() if any(c.same_blocker for c in found)}


@traced("Build the endorsement plan")
def build_plan(
    profile: BorrowerProfile,
    rows: list[BankCriteria],
    rules: dict,
    annual_rate: float = DEFAULT_INTEREST_RATE,
    explain: Callable[[str], PlanExplanation] = explain_plan,
    memory: CaseMemory | None = None,
) -> EndorsementPlan:
    """First-choice pre-check, companion banks, one checklist, then the explanation.

    If this case already has declines, banks that declined are left out.
    """
    log = StepLog()
    memory = memory or CaseMemory()
    first = log.run(
        "Pre-check the client's first choice",
        lambda: review_bank(profile, profile.first_choice_bank, rows, rules),
        lambda r: f"{r.bank}: {r.eligibility.status}.",
    )
    ranking = log.run(
        "Check and rank the other banks",
        lambda: rank_banks(
            profile, rows, rules, exclude={first.bank, *memory.declined},
            same_blocker=same_blocker_banks(compare_all(memory, rows, profile))),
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

    roles = [(first, "client's first choice")]
    roles += [(r, f"companion bank, rank {n}") for n, r in enumerate(ranking.picks, start=1)]
    overview, explanations = _explain(log, explain, cards, lambda labels: build_facts(
        profile, roles, affordability, labels, rules))
    return EndorsementPlan(
        profile, first, ranking, affordability, checklist, cards,
        overview, explanations, tuple(log.steps),
    )


@dataclass(frozen=True)
class NextBanks:
    """The second turn: what to do after one or more declines."""
    ranking: Ranking
    comparisons: dict[str, list[Comparison]]
    same_blocker: set[str]
    at_risk: tuple[str, ...]  # still reviewing, but with the same blocker
    advice: tuple[str, ...]
    checklist: list[tuple[str, list[str]]]
    cards: dict[str, list[Passage]]
    overview: str | None
    explanations: dict[str, CheckedExplanation]
    steps: tuple[Step, ...]


def _next_checklist(
    profile: BorrowerProfile, memory: CaseMemory, ranking: Ranking,
    rows: list[BankCriteria], rules: dict,
) -> list[tuple[str, list[str]]]:
    """One checklist. After a document decline, that bank's missing items come first."""
    covered = {row.bank for row in rows}
    urgent = {
        describe(item, rules)
        for d in memory.declines if "documents" in d.categories and d.bank in covered
        for item in check_documents(profile, find_criteria(rows, d.bank, profile), rules).missing
    }
    items = combined_checklist([r.documents for r in ranking.picks], rules)
    return sorted(items, key=lambda item: item[0] not in urgent)


def interpret_reason(
    reason: str, read: Callable[[str], DeclineReading] = read_decline
) -> tuple[DeclineReading, StepLog]:
    """The first step after a decline. The log is passed on, so the UI shows every step."""
    log = StepLog()
    safe_reason = guard_input(reason, log)
    reading = log.run(
        "Interpret the decline reason with the model",
        lambda: read(safe_reason),
        lambda r: "Too vague, a follow-up question is needed." if r.is_vague
        else f"Category: {', '.join(r.categories)}.",
    )
    return reading, log


@traced("Suggest the next banks")
def plan_next_banks(
    profile: BorrowerProfile,
    memory: CaseMemory,
    rows: list[BankCriteria],
    rules: dict,
    annual_rate: float = DEFAULT_INTEREST_RATE,
    explain: Callable[[str], PlanExplanation] = explain_plan,
    log: StepLog | None = None,
) -> NextBanks:
    """Use the case memory to suggest banks that do not have the file yet."""
    log = log or StepLog()
    used = log.run(
        "Recall this case",
        lambda: memory.already_used,
        lambda _: f"Declined: {', '.join(memory.declined)}. "
                  f"Still reviewing: {', '.join(memory.still_reviewing) or 'none'}.",
    )
    comparisons = log.run(
        "Compare banks on the declined points",
        lambda: compare_all(memory, rows, profile),
        lambda c: f"Same blocker: {', '.join(sorted(same_blocker_banks(c))) or 'none'}.",
    )
    blocked = same_blocker_banks(comparisons)
    ranking = log.run(
        "Rank banks that do not have the file",
        lambda: rank_banks(profile, rows, rules, exclude=used, same_blocker=blocked),
        lambda r: f"Next banks: {_names(r.picks)}. Not fitting: {_names(r.not_fitting)}.",
    )
    checklist = log.run(
        "Build the checklist for the next banks",
        lambda: _next_checklist(profile, memory, ranking, rows, rules),
        lambda items: f"{len(items)} items still needed.",
    )
    cards = log.run(
        "Retrieve the source cards",
        lambda: {r.bank: cards_for(rows, r.eligibility.criteria) for r in ranking.picks},
        lambda c: f"{sum(map(len, c.values()))} cards for {len(c)} banks.",
    )
    overview, explanations = None, {}
    if ranking.picks:
        affordability = check_affordability(profile, annual_rate)
        roles = [(r, f"next bank, rank {n}") for n, r in enumerate(ranking.picks, start=1)]
        overview, explanations = _explain(log, explain, cards, lambda labels: build_facts(
            profile, roles, affordability, labels, rules, tuple(memory.declines), comparisons))
    covered = {row.bank for row in rows}
    notes = [line for d in memory.declines for line in advice(d)]
    notes += [line for d in memory.declines for line in met_published_limit(d, rows, profile)]
    notes += [f"{d.bank} is outside the covered banks, so its limits cannot be compared."
              for d in memory.declines if d.bank not in covered]
    return NextBanks(
        ranking, comparisons, blocked,
        tuple(b for b in memory.still_reviewing if b in blocked),
        tuple(dict.fromkeys(notes)),
        checklist, cards, overview, explanations, tuple(log.steps),
    )
