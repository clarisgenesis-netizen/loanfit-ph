"""Follow-up questions. The model chooses a tool, Python runs it, the model explains the result."""
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import BaseModel

from config import DEFAULT_INTEREST_RATE
from loanfit.affordability import check_affordability
from loanfit.criteria import ROW_NAMES, BankCriteria
from loanfit.documents import check_documents, describe
from loanfit.guardrails import BLOCKED_MESSAGE, WITHHELD_MESSAGE, InputBlocked, check_wording
from loanfit.llm import ModelAnswerError, ModelTurn, ask_with_tools
from loanfit.memory import CaseMemory
from loanfit.planner import Step, StepLog, compare_all, guard_input, same_blocker_banks
from loanfit.profile import BorrowerProfile
from loanfit.prompts import FOLLOW_UP, SAVED_BORROWER
from loanfit.rag import CriteriaIndex, Passage, find_uncovered_bank
from loanfit.ranking import rank_banks, review_bank
from loanfit.tracing import traced

logger = logging.getLogger("loanfit.followup")

MAX_TURNS = 4  # model calls for one question, so a confused model cannot loop forever


class FollowUpAnswer(BaseModel):
    """The form the model fills in when it is ready to answer."""
    kind: Literal["answered", "not_in_sources", "refused"]
    answer: str
    card_ids: list[str]


@dataclass(frozen=True)
class FollowUpResult:
    kind: str  # the three above, "withheld" (output guardrail) or "blocked" (input guardrail)
    text: str
    sources: tuple[Passage, ...]
    tools: tuple[str, ...]
    steps: tuple[Step, ...]
    question: str = ""             # with personal data masked; empty when blocked
    masked: tuple[str, ...] = ()   # kinds of personal data that were hidden


# What a "what if" question may change, with the JSON type of each value.
CHANGES = {
    "loan_amount": "number", "term_years": "integer", "age": "integer", "tenure_years": "number",
    "monthly_income": "number", "co_borrower_income": "number", "monthly_debts": "number",
}


def _tool(name: str, description: str, properties: dict) -> dict:
    """Describe one function to the model. Strict mode makes it follow the shape exactly."""
    return {
        "type": "function", "name": name, "description": description, "strict": True,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties), "additionalProperties": False},
    }


def _changes(*names: str) -> dict:
    return {name: {"type": [CHANGES[name], "null"],
                   "description": "New value, or null to keep the saved one."} for name in names}


def build_tools(banks: list[str], documents: dict[str, str]) -> list[dict]:
    a_bank = {"type": ["string", "null"], "enum": [*banks, None], "description": "One bank, or null for all."}
    return [
        _tool("search_criteria", "Search the banks' published home loan criteria.", {
            "query": {"type": "string", "description": "A full question naming the bank, borrower type and topic."},
            "bank": a_bank,
            "borrower_type": {"type": ["string", "null"], "enum": [*ROW_NAMES, None],
                              "description": "Only if the question is about one borrower type, else null."},
        }),
        _tool("check_banks", "Check the saved borrower against every bank's limits and rank the banks, "
                             "with optional changed details.", _changes(*CHANGES)),
        _tool("check_affordability", "Estimate the monthly payment and its share of income, "
                                     "with optional changed details.", {
            **_changes("loan_amount", "term_years", "monthly_income", "co_borrower_income", "monthly_debts"),
            "interest_rate": {"type": ["number", "null"], "description": "Percent per year, or null to keep it."},
        }),
        _tool("check_documents", "List the documents the saved borrower still needs.", {
            "bank": a_bank,
            "documents_to_add": {
                "type": "array", "items": {"type": "string", "enum": list(documents)},
                "description": "Documents to treat as already on hand, or an empty list."},
        }),
    ]


@dataclass
class Toolbox:
    """Runs the tools for one question, and remembers which cards were shown to the model."""
    rows: list[BankCriteria]
    rules: dict
    get_index: Callable[[], CriteriaIndex]
    memory: CaseMemory
    profile: BorrowerProfile | None
    annual_rate: float
    cards: dict[str, Passage] = field(default_factory=dict)

    @property
    def banks(self) -> list[str]:
        return sorted({row.bank for row in self.rows})

    def _borrower(self, changes: dict) -> BorrowerProfile:
        if self.profile is None:
            raise ValueError("No borrower yet. Build the endorsement plan first.")
        return replace(self.profile, **{k: v for k, v in changes.items() if v is not None})

    def search_criteria(self, query: str, bank: str | None, borrower_type: str | None) -> dict:
        found = self.get_index().search(query, bank, borrower_type=ROW_NAMES.get(borrower_type))
        for match in found:
            if match.passage not in self.cards.values():
                self.cards[f"C{len(self.cards) + 1}"] = match.passage
        shown = [match.passage for match in found]
        return {"cards": {label: card.text for label, card in self.cards.items() if card in shown}}

    def check_banks(self, **changes) -> dict:
        borrower = self._borrower(changes)
        reviews = [review_bank(borrower, bank, self.rows, self.rules) for bank in self.banks]
        ranking = rank_banks(
            borrower, self.rows, self.rules,
            exclude={borrower.first_choice_bank, *self.memory.declined},
            same_blocker=same_blocker_banks(compare_all(self.memory, self.rows, borrower)))
        return {
            "is_what_if": borrower != self.profile,
            "first_choice": borrower.first_choice_bank,
            "declined": self.memory.declined,
            "companion_banks_in_order": [r.bank for r in ranking.picks],
            "banks": [{
                "bank": r.bank, "result": r.eligibility.status,
                # The name matters: "No published limit found" alone does not say which limit it means.
                "points": [f"{c.name}: {c.detail}" for c in r.eligibility.checks
                           if c.result == "fail" or c.confirm],
            } for r in reviews],
        }

    def check_affordability(self, interest_rate: float | None, **changes) -> dict:
        borrower = self._borrower(changes)
        rate = self.annual_rate if interest_rate is None else interest_rate
        result = check_affordability(borrower, rate)
        return {"is_what_if": borrower != self.profile or rate != self.annual_rate,
                "interest_rate": rate, "within_our_assumed_limit": result.within_limit,
                "detail": result.detail}

    def check_documents(self, bank: str | None, documents_to_add: list[str]) -> dict:
        borrower = self._borrower({})
        held = tuple(dict.fromkeys([*borrower.documents_on_hand, *documents_to_add]))
        borrower = replace(borrower, documents_on_hand=held)
        gaps = []
        for name in [bank] if bank else self.banks:
            row = review_bank(borrower, name, self.rows, self.rules).eligibility.criteria
            gaps.append(check_documents(borrower, row, self.rules))
        return {"is_what_if": bool(documents_to_add), "banks": [{
            "bank": gap.bank, "still_needed": [describe(m, self.rules) for m in gap.missing],
            "reminders": gap.reminders} for gap in gaps]}

    def run(self, name: str, arguments: str) -> dict:
        """Run one tool. A problem goes back to the model as text, so it can tell the officer."""
        if name not in ("search_criteria", "check_banks", "check_affordability", "check_documents"):
            return {"error": "There is no such tool."}
        try:
            return getattr(self, name)(**json.loads(arguments))
        except ValueError as problem:  # a missing borrower or an impossible value
            return {"error": str(problem)}
        except Exception:
            logger.exception("Tool failed: %s", name)
            return {"error": "The tool failed, so there is no result."}


def _instructions(profile: BorrowerProfile | None) -> str:
    """Tell the model that a borrower is saved, so a "what if" question goes to the right tool."""
    if profile is None:
        return FOLLOW_UP
    return FOLLOW_UP + SAVED_BORROWER.format(borrower_type=profile.borrower_type,
                                             property_type=profile.property_type,
                                             bank=profile.first_choice_bank)


def _summary(result: dict) -> str:
    """One line for the step list and the trace. It never repeats figures or text."""
    if "error" in result:
        return "The tool could not give a result."
    if "cards" in result:
        return f"{len(result['cards'])} source cards found."
    return "What-if result." if result.get("is_what_if") else "Result for the saved borrower."


def _finish(question: str, answer: FollowUpAnswer, box: Toolbox, tools: list[str], log: StepLog) -> FollowUpResult:
    """Output guardrail: check the citations and the wording before the officer sees the answer."""
    def verify() -> tuple[str, tuple[Passage, ...]]:
        cited = [box.cards.get(card_id) for card_id in dict.fromkeys(answer.card_ids)]
        only_searched = bool(tools) and set(tools) == {"search_criteria"}
        unsupported = answer.kind == "answered" and (not tools or (only_searched and not cited))
        if None in cited or unsupported:
            return "withheld", ()
        return answer.kind, tuple(cited)

    kind, sources = log.run("Verify the answer's sources", verify, lambda r: f"Outcome: {r[0]}.")
    text = answer.answer if kind != "withheld" else (
        "I could not verify the sources for this answer, so it is not shown. "
        "Please rephrase the question, or check the bank's page.")
    broken_rule = log.run("Check the wording", lambda: check_wording(text),
                          lambda rule: f"Withheld: {rule}." if rule else "No broken rule.")
    if broken_rule:
        kind, text, sources = "withheld", WITHHELD_MESSAGE, ()
    return FollowUpResult(kind, text, sources, tuple(dict.fromkeys(tools)), tuple(log.steps),
                          question, log.masked)


@traced("Answer a follow-up question")
def answer_question(
    question: str,
    rows: list[BankCriteria],
    rules: dict,
    get_index: Callable[[], CriteriaIndex],
    memory: CaseMemory,
    profile: BorrowerProfile | None = None,
    annual_rate: float = DEFAULT_INTEREST_RATE,
    ask: Callable[..., ModelTurn] = ask_with_tools,
) -> FollowUpResult:
    """Ask the model, run the tools it requests, and repeat until it answers."""
    log = StepLog()
    box = Toolbox(rows, rules, get_index, memory, profile, annual_rate)
    try:
        question = guard_input(question, log)
    except InputBlocked:
        return FollowUpResult("blocked", BLOCKED_MESSAGE, (), (), tuple(log.steps), "", log.masked)
    uncovered = find_uncovered_bank(question)
    if uncovered:
        text = (f"{uncovered} is outside the banks this app covers, so I have no source for it. "
                f"I can answer about {', '.join(box.banks)}.")
        log.run("Check that the bank is covered", lambda: uncovered, lambda b: f"{b} is not covered.")
        return FollowUpResult("not_in_sources", text, (), (), tuple(log.steps), question, log.masked)

    messages = []
    for earlier_question, earlier_answer in memory.questions:
        messages += [{"role": "user", "content": earlier_question},
                     {"role": "assistant", "content": earlier_answer}]
    messages.append({"role": "user", "content": question})
    tools = build_tools(box.banks, rules["documents"])
    instructions = _instructions(profile)
    used: list[str] = []

    for _ in range(MAX_TURNS):
        turn = log.run(
            "Choose a tool or answer, with the model",
            lambda: ask(instructions, messages, tools, FollowUpAnswer),
            lambda t: f"Tools chosen: {', '.join(c.name for c in t.tool_calls)}." if t.tool_calls
            else "Ready to answer.",
        )
        if not turn.tool_calls:
            return _finish(question, turn.answer, box, used, log)
        for call in turn.tool_calls:
            result = log.run(f"Run {call.name}", lambda: box.run(call.name, call.arguments), _summary)
            used.append(call.name)
            messages += [
                {"type": "function_call", "call_id": call.call_id, "name": call.name,
                 "arguments": call.arguments},
                {"type": "function_call_output", "call_id": call.call_id,
                 "output": json.dumps(result, ensure_ascii=False)},
            ]
    raise ModelAnswerError("The model did not reach an answer.")
