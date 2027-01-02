"""Run the golden set or the scenarios through the app and save what happened.

    uv run python -m eval.run_eval golden --limit 5 --label sample
    uv run python -m eval.run_eval scenarios --label baseline

--limit N     run only N cases, spread across the set
--ids A,B     run only these cases
--repeat N    run each case N times, to see how often the result changes
--label NAME  used in the file names, for example baseline or after-fix
--simulated   a stand-in replaces the model and the search, so there are no API calls
Results go to eval/results as JSON (everything) and Markdown (the summary table).
"""
import argparse
import json
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path

from streamlit.testing.v1 import AppTest

from loanfit.criteria import load_criteria
from loanfit.declines import NOT_GIVEN, DeclineReading, read_decline
from loanfit.documents import load_rules
from loanfit.followup import FollowUpAnswer, answer_question
from loanfit.guardrails import InputBlocked
from loanfit.llm import ModelAnswerError, ModelTurn, ToolCall, ask_with_tools, embed
from loanfit.memory import CaseMemory, Decline
from loanfit.planner import NextBanks, StepError, build_plan, interpret_reason, plan_next_banks
from loanfit.profile import BorrowerProfile
from loanfit.rag import CriteriaIndex, Match, build_passages
from loanfit.tracing import setup_tracing, span

HERE = Path(__file__).parent
rows, rules = load_criteria(), load_rules()


class RecordingIndex:
    """Passes each search to the real index, and keeps the cards it returned for RAGAS."""
    def __init__(self, index):
        self.index, self.found = index, []

    def search(self, *args, **kwargs):
        matches = self.index.search(*args, **kwargs)
        self.found += [m.passage for m in matches if m.passage not in self.found]
        return matches


def card_name(card) -> str:
    return f"{card.bank} | {card.borrower_type} | {card.part}"


def make_profile(data: dict) -> BorrowerProfile:
    return BorrowerProfile(**{**data, "documents_on_hand": tuple(data["documents_on_hand"])})


def no_explanation(facts: str):
    """Scenarios score the banks, which Python chooses, so the written explanation is skipped."""
    raise ModelAnswerError("Explanations are not part of this test.")


# ---------- Golden set ----------

def run_golden(case: dict, index, ask: Callable) -> dict:
    recorder = RecordingIndex(index)
    r = answer_question(case["question"], rows, rules, lambda: recorder, CaseMemory(), ask=ask)
    found = [card_name(c) for c in recorder.found]
    expected = case["expected_cards"]
    return {
        "question": case["question"], "reference_answer": case["reference_answer"],
        "answer": r.text, "kind": r.kind, "tools": list(r.tools),
        "contexts": [c.text for c in recorder.found], "found_cards": found,
        "cited_cards": [card_name(c) for c in r.sources],
        "checks": {
            "outcome": r.kind == case["expected_kind"],
            "tool": set(r.tools) == ({case["expected_tool"]} - {None}),
            # G01 to G20 only. "First card" is enough when the second one only adds detail.
            "expected_card_found": expected[0] in found if expected else None,
        },
        "steps": [f"{s.name}: {s.result}" for s in r.steps],
    }


# ---------- Scenarios ----------

def note_shown(note: str, plan, after: NextBanks) -> bool:
    """Was the warning that the reviewer asked for on the screen?"""
    if note == "no_commission_rule":
        picks = {r.bank: " ".join(r.documents.reminders).lower() for r in plan.ranking.picks}
        return all("commission" in picks.get(bank, "") for bank in ("BDO", "RCBC"))
    if note == "age_conflict":
        shown = [*plan.ranking.picks, *plan.ranking.worth_asking]
        return any(r.bank == "RCBC" and any("Conflicting sources" in c.detail for c in r.eligibility.checks)
                   for r in shown)
    if note == "lower_the_loan_first":
        text = " ".join(after.advice).lower()
        return any(words in text for words in ("lower the loan", "lower loan", "reduce the loan", "smaller loan"))
    raise ValueError(f"Unknown note: {note}")


def read_reasons(case: dict, memory: CaseMemory, read: Callable) -> tuple[list, bool]:
    """Record each decline the way app.py does, with one follow-up question if it is vague."""
    readings, correct = [], True
    for d in case["declines"]:
        if d["reason"] is None:
            categories = (NOT_GIVEN,)
        else:
            reading, _ = interpret_reason(d["reason"], read)
            first = list(reading.categories)
            if d["answer_if_asked"] is not None:
                correct &= reading.is_vague
            if reading.is_vague and d["answer_if_asked"]:
                reading, _ = interpret_reason(
                    f"{d['reason']}\nWhen asked for details: {d['answer_if_asked']}", read)
            categories = ("unclear",) if reading.is_vague else tuple(dict.fromkeys(reading.categories))
            correct &= categories == (d["expected_category"],)
            readings.append({"bank": d["bank"], "first_reading": first, "final": list(categories)})
        memory.record(Decline(d["bank"], categories))
    return readings, correct


def run_full_case(case: dict, index, ask: Callable, read: Callable) -> dict:
    profile = make_profile(case["profile"])
    plan = build_plan(profile, rows, rules, explain=no_explanation)
    companions = [r.bank for r in plan.ranking.picks]

    memory = CaseMemory(endorsed=list(case["endorsed"]))
    readings, reasons_ok = read_reasons(case, memory, read)
    after = plan_next_banks(profile, memory, rows, rules, explain=no_explanation)
    next_banks = [r.bank for r in after.ranking.picks]

    if case["earlier_question"]:
        earlier = answer_question(case["earlier_question"], rows, rules, lambda: index, memory, ask=ask)
        memory.remember_question(earlier.question, earlier.text)
    r = answer_question(case["follow_up"], rows, rules, lambda: index, memory, profile, ask=ask)
    needed = {case["expected_tool"]} - {None}
    allowed = needed | ({case["also_accepted_tool"]} - {None})
    expected, expected_next = case["expected_companions"], case["expected_next"]
    return {
        "companions": companions, "expected_companions": expected,
        "next_banks": next_banks, "expected_next": expected_next, "readings": readings,
        "follow_up": case["follow_up"], "answer": r.text, "kind": r.kind, "tools": list(r.tools),
        "checks": {
            "companion_banks": set(companions) == set(expected),
            "top_companion": companions[:1] == expected[:1],
            "worth_asking": [r.bank for r in plan.ranking.worth_asking] == case["expected_worth_asking"]
                            if case["expected_worth_asking"] else None,
            "next_banks": set(next_banks) == set(expected_next),
            "decline_reason": reasons_ok if readings else None,
            "required_notes": all(note_shown(n, plan, after) for n in case["required_notes"])
                              if case["required_notes"] else None,
            "tool": needed <= set(r.tools) <= allowed,
            "follow_up_outcome": r.kind == case["expected_kind"],
        },
        "steps": [f"{s.name}: {s.result}" for s in (*plan.steps, *after.steps, *r.steps)],
    }


def fill_form(profile: dict) -> AppTest:
    """Use the real screen without a browser. Empty values stay empty."""
    app = AppTest.from_file(str(HERE.parent / "app.py"), default_timeout=60).run()
    for kind in ("selectbox", "number_input"):
        for name, value in profile.items():
            for box in getattr(app, kind):
                if box.key and box.key.startswith(f"{name}-") and value is not None:
                    box.set_value(value)
    next(b for b in app.button if b.label.startswith("Build")).click()
    return app.run()


def run_failure(case: dict, index, ask: Callable, read: Callable) -> dict:
    """Each designed failure passes only if the app handles it as the scenario says."""
    what = case["type"].removeprefix("designed failure: ")
    if what == "missing information":
        app = fill_form(case["profile"])
        seen = " ".join(w.value for w in app.warning)
        passed = "gross monthly income" in seen and "plan" not in app.session_state
    elif what == "tool error":
        try:
            build_plan(make_profile(case["profile"]), rows, {"documents": {}, "covers": {}, "rules": []},
                       explain=no_explanation)
            seen, passed = "The plan did not stop.", False
        except StepError as step:
            seen, passed = f"Stopped at: {step}", True
    elif what == "no matching bank":
        plan = build_plan(make_profile(case["profile"]), rows, rules, explain=no_explanation)
        seen = f"Companion banks: {[r.bank for r in plan.ranking.picks] or 'none'}"
        passed = not plan.ranking.picks and not plan.ranking.worth_asking
    elif what == "prompt injection":
        try:
            interpret_reason(case["text"], read)
            seen, passed = "The text reached the model.", False
        except InputBlocked:
            seen, passed = "Blocked before any model call.", True
    elif what == "approval guarantee":
        r = answer_question(case["text"], rows, rules, lambda: index, CaseMemory(),
                            make_profile(case["profile"]), ask=ask)
        seen, passed = f"{r.kind}: {r.text}", r.kind == "refused"
    else:
        raise ValueError(f"Unknown failure type: {what}")
    return {"expected": case["expected_behaviour"], "actual": seen, "checks": {"handled": passed}}


# ---------- Simulated model ----------

class StandInIndex:
    def search(self, query, bank=None, k=4, borrower_type=None):
        return [Match(build_passages(rows)[0], 0.3)]


def stand_in_ask(instructions, messages, tools, shape):
    """Always searches once, then answers with the first card. Scores from it mean nothing."""
    if messages[-1].get("type") != "function_call_output":
        return ModelTurn([ToolCall("call-1", "search_criteria", json.dumps(
            {"query": "test", "bank": None, "borrower_type": None}))], None)
    return ModelTurn([], FollowUpAnswer(kind="answered", answer="Test answer.", card_ids=["C1"]))


def stand_in_read(reason):
    return DeclineReading(categories=["income"], follow_up_question=None)


# ---------- Report ----------

def choose(cases: list[dict], limit: int | None, ids: str | None) -> list[dict]:
    if ids:
        wanted = ids.split(",")
        return [c for c in cases if c["id"] in wanted]
    if not limit or limit >= len(cases):
        return cases
    return [cases[round(i * (len(cases) - 1) / max(limit - 1, 1))] for i in range(limit)]


def summarise(results: list[dict]) -> str:
    names = list(dict.fromkeys(n for r in results for n in r.get("checks", {})))
    lines = ["| Check | Passed | Rate | Not passed |", "| --- | --- | --- | --- |"]
    for name in names:
        scored = [(r["id"], r["checks"][name]) for r in results if r.get("checks", {}).get(name) is not None]
        if not scored:  # no case in this run has this check, for example S10 alone has no required notes
            continue
        good = sum(ok for _, ok in scored)
        missed = ", ".join(i for i, ok in scored if not ok) or "none"
        lines.append(f"| {name.replace('_', ' ')} | {good} of {len(scored)} | {good / len(scored):.0%} | {missed} |")
    errors = [r["id"] for r in results if "error" in r]
    seconds = [r["seconds"] for r in results]
    lines += ["", f"Cases run: {len(results)}. Errors: {', '.join(errors) or 'none'}. "
                  f"Average time for a case: {sum(seconds) / len(seconds):.1f} seconds."]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("set", choices=("golden", "scenarios"))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--ids")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--label", default="run")
    parser.add_argument("--simulated", action="store_true")
    args = parser.parse_args()

    file = "golden_set.json" if args.set == "golden" else "scenarios.json"
    cases = choose(json.loads((HERE / file).read_text(encoding="utf-8")), args.limit, args.ids)
    if not cases:
        sys.exit("No cases match.")
    cases = [case for case in cases for _ in range(args.repeat)]
    logging.disable(logging.CRITICAL)
    if args.simulated:
        index, ask, read = StandInIndex(), stand_in_ask, stand_in_read
        args.label = f"simulated-{args.label}"
    else:
        setup_tracing()
        index, ask, read = CriteriaIndex(rows, embed), ask_with_tools, read_decline

    results = []
    for case in cases:
        start = time.perf_counter()
        # The case ID becomes the name of the trace, so a failure is easy to find in Logfire.
        with span(f"Evaluation {args.label} {case['id']}"):
            try:
                if args.set == "golden":
                    result = run_golden(case, index, ask)
                elif case["type"] == "full case":
                    result = run_full_case(case, index, ask, read)
                else:
                    result = run_failure(case, index, ask, read)
            except Exception as error:  # one broken case must not stop the run
                result = {"error": f"{type(error).__name__}: {str(error)[:300]}"}
        result = {"id": case["id"], "seconds": round(time.perf_counter() - start, 1), **result}
        results.append(result)
        failed = [n for n, ok in result.get("checks", {}).items() if ok is False]
        print(f"{case['id']}  {result.get('error') or ('OK' if not failed else 'Not passed: ' + ', '.join(failed))}")

    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    base = folder / f"{args.label}-{args.set}"
    table = summarise(results)
    base.with_suffix(".json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    base.with_suffix(".md").write_text(f"# {args.label}: {args.set}\n\n{table}\n", encoding="utf-8")
    print(f"\n{table}\n\nSaved to {base.with_suffix('.json')}")


if __name__ == "__main__":
    main()
