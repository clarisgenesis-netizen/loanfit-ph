"""Test the whole plan. A stand-in replaces the model, so there are no API calls.

Add --live to make one real model call and print its explanations:
    uv run python -m scripts.check_plan --live
"""
import json
import logging
import sys

from loanfit.criteria import load_criteria
from loanfit.documents import load_rules
from loanfit.explain import BankExplanation, PlanExplanation
from loanfit.llm import ModelAnswerError
from loanfit.planner import StepError, build_plan
from loanfit.profile import BorrowerProfile
from loanfit.tracing import setup_tracing

profile = BorrowerProfile(
    "BPI", "House and lot or townhouse", 3_000_000, 20,
    "Locally employed", 45, 3, 85_000, documents_on_hand=("coe", "payslips_3m"),
)
rows, rules = load_criteria(), load_rules()


def stand_in(change=None):
    """A pretend model. It cites each bank's first card, then applies one planned mistake."""
    def answer(facts: str) -> PlanExplanation:
        banks = json.loads(facts)["banks"]
        entries = [
            BankExplanation(bank=b["bank"], explanation="Test text.", card_ids=[next(iter(b["cards"]))])
            for b in banks
        ]
        if change:
            change(entries)
        return PlanExplanation(overview="Test overview.", banks=entries)
    return answer


def invent_a_card(entries):
    entries[0].card_ids = ["C99"]


def cite_another_bank(entries):
    entries[0].card_ids = entries[1].card_ids


def cite_nothing(entries):
    entries[0].card_ids = []


def model_down(facts):
    raise ModelAnswerError("Planned failure.")


def report(name: str, passed: bool, detail: str) -> bool:
    print(f"[{'OK' if passed else 'WRONG'}] {name}: {detail}")
    return passed


logging.disable(logging.CRITICAL)  # planned failures would fill the screen
results = []

plan = build_plan(profile, rows, rules, explain=stand_in())
picks = [r.bank for r in plan.ranking.picks]
results.append(report("1. Full plan", picks == ["Security Bank", "BDO", "RCBC"] and len(plan.explanations) == 4
                      and len(plan.steps) == 7, f"{plan.first_choice.bank} first, then {', '.join(picks)}"))
results.append(report("2. One checklist", plan.checklist == [
    ("Income tax return (ITR), latest or signed BIR Form 2316", ["BPI", "BDO", "RCBC"])], str(plan.checklist)))

for number, (name, mistake) in enumerate({
    "Invented card": invent_a_card, "Another bank's card": cite_another_bank, "No card": cite_nothing,
}.items(), start=3):
    kept = build_plan(profile, rows, rules, explain=stand_in(mistake)).explanations
    results.append(report(f"{number}. {name}", "BPI" not in kept and len(kept) == 3,
                          "explanation for BPI withheld, the other 3 kept"))

plan = build_plan(profile, rows, rules, explain=model_down)
results.append(report("6. Model unavailable", plan.overview is None and len(plan.ranking.picks) == 3
                      and plan.steps[-1].status == "error", "checks shown without explanations"))

try:
    build_plan(profile, rows, {"documents": {}, "covers": {}, "rules": []}, explain=stand_in())
    results.append(report("7. Broken data file", False, "the plan should have stopped"))
except StepError as step:
    results.append(report("7. Broken data file", True, f"stopped at: {step}"))

print(f"\n{sum(results)} of {len(results)} plan checks passed.")

if "--live" in sys.argv:
    setup_tracing()
    logging.disable(logging.NOTSET)
    logging.basicConfig(level=logging.WARNING, format="%(name)s %(message)s")
    logging.getLogger("loanfit").setLevel(logging.INFO)
    print("\nLIVE RUN (1 model call)")
    plan = build_plan(profile, rows, rules)
    print("\nOverview:", plan.overview)
    for bank, explanation in plan.explanations.items():
        print(f"\n{bank}: {explanation.text}")
        for card in explanation.sources:
            print(f"    {card.citation}")
    print()
    for step in plan.steps:
        print(f"[{step.status}] {step.name} ({step.latency_ms} ms): {step.result}")
