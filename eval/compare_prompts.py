"""Compare prompts for the plan explanation on the same borrowers.

    uv run python -m eval.compare_prompts --ids P1          one borrower, 3 model calls
    uv run python -m eval.compare_prompts                   all 5 borrowers, 15 model calls
    uv run python -m eval.compare_prompts --votes 2,1,3,1,2 add the reviewer's choices, no model calls

--prompts D   use only these prompts (default A,B,C)
--repeat N    ask every prompt N times, because the wording changes between runs
--label NAME  used in the file names
--simulated   a stand-in replaces the model, so there are no API calls
Results go to eval/results: NAME.json (everything), NAME.md (the table) and NAME-review.md, where
the texts for each borrower are in random order, so the reviewer does not know which is which.
"""
import argparse
import json
import logging
import random
import re
import sys
import time
from pathlib import Path

from eval.prompt_variants import VARIANTS
from eval.run_eval import make_profile, rows, rules
from loanfit.explain import check_sources
from loanfit.guardrails import check_wording
from loanfit.llm import ModelAnswerError, ask_structured
from loanfit.memory import CaseMemory, Decline
from loanfit.planner import build_plan, plan_next_banks
from loanfit.tracing import setup_tracing, span

HERE = Path(__file__).parent

# P1 is the borrower used for the screenshots. The others come from scenarios.json.
P1 = {"first_choice_bank": "BPI", "property_type": "House and lot or townhouse", "loan_amount": 3000000,
      "term_years": 20, "borrower_type": "Locally employed", "age": 45, "tenure_years": 3,
      "monthly_income": 85000, "documents_on_hand": []}
INPUTS = {
    "P1": "No documents yet; RCBC's sources conflict on age, but the client meets the stricter limit",
    "S03": "Commission earner",
    "S06": "Payment is over our assumed limit",
    "S10": "First choice does not fit; OFW buying a condo",
    "S17": "Next banks after two declines",
}


# ---------- Inputs ----------

def capture_facts(case_id: str) -> str:
    """Run the app's own code up to the model call, and keep the text the model would receive."""
    kept = []

    def keep(facts: str):
        kept.append(facts)
        raise ModelAnswerError("Only the facts are needed here.")

    if case_id == "P1":
        build_plan(make_profile(P1), rows, rules, explain=keep)
        return kept[0]
    cases = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))
    case = next(c for c in cases if c["id"] == case_id)
    profile = make_profile(case["profile"])
    if case_id == "S17":
        memory = CaseMemory(endorsed=list(case["endorsed"]))
        for d in case["declines"]:
            memory.record(Decline(d["bank"], (d["expected_category"],)))
        plan_next_banks(profile, memory, rows, rules, explain=keep)
    else:
        build_plan(profile, rows, rules, explain=keep)
    return kept[0]


# ---------- Checks: plain Python, so every prompt is judged by the same rules ----------

TOPICS = {"Age at maturity": r"\bage\b", "Income": r"\bincome\b", "Tenure": r"\btenure\b|years of work|employment length",
          "Loan amount": r"loan amount|minimum loan|loan size|amount", "Loan term": r"\bterm\b"}
# "No limits to confirm" is fine. "The sources do not say which applies, so confirm it" is a request.
NOTHING_TO_CONFIRM = re.compile(
    r"\b(?:no|nothing|without)\b(?:(?!\bso\b)[^.;,]){0,40}\bconfirm\w*|\bnot need\w*(?: to)? confirm\w*", re.I)
DOCUMENTS = (r"\bCOE\b|certificate of employment", r"payslip", r"\bITR\b|income tax return", r"2316", r"bank statement")
INTERNAL_WORDS = re.compile(
    r"companion|flagged|confirm_with_bank|same_blocker|same blocker|documents_still_needed|to_confirm"
    r"|confirmation check|\bC\d+\b|\bsource cards?\b|\bin the input\b|\brank \d", re.I)


def numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def summary_gaps(overview: str, facts: dict) -> list[str]:
    """The summary must cover an affordability problem, a first choice that fails, and every decline."""
    gaps = []
    ratio, limit = re.search(r"is ([\d.]+)% of .* limit is (\d+)%", facts["affordability"]).groups()
    if float(ratio) > float(limit) and not (ratio in overview and f"{limit}%" in overview):
        gaps.append("affordability figures")
    first = next((b for b in facts["banks"] if b["role"] == "client's first choice"), None)
    if first and first["result"] == "Does not fit" and not (
            first["bank"] in overview and re.search(r"first choice|first-choice", overview, re.I)):
        gaps.append("first choice that does not fit")
    unknown = re.search(r"unknown|not given|no reason|not stated|unclear|without", overview, re.I)
    for d in facts.get("declines", []):
        if d["bank"] not in overview or ("not given" in d["reasons"] and not unknown):
            gaps.append(f"decline by {d['bank']}")
    return gaps


def check_answer(answer, facts_text: str) -> dict[str, list[str]]:
    """For each check, list the problems found. An empty list means it passed."""
    facts = json.loads(facts_text)
    banks = {b["bank"]: b for b in facts["banks"]}
    cards = {label: _Card(b["bank"], text) for b in banks.values() for label, text in b["cards"].items()}
    texts = {e.bank: e.explanation for e in answer.banks}
    everything = {**texts, "overview": answer.overview}
    cited = check_sources(answer, list(banks), cards)
    problems = {
        "every bank explained with valid sources": [b for b in banks if b not in cited],
        "needed confirmations mentioned": [],
        "no needless confirmation": [],
        "missing documents named": [],
        "summary covers the main problem": summary_gaps(answer.overview, facts),
        "no internal wording": [f"{n}: {m.group()}" for n, t in everything.items() if (m := INTERNAL_WORDS.search(t))],
        "no number outside the facts": [f"{n}: {', '.join(sorted(extra))}" for n, t in everything.items()
                                        if (extra := numbers(t) - numbers(facts_text))],
        "no broken wording rule": [n for n, t in everything.items() if check_wording(t)],
    }
    for name, bank in banks.items():
        text = texts.get(name, "")
        to_confirm = [c["check"] for c in bank["checks"] if c["confirm_with_bank"]]
        for check in to_confirm:
            if not (re.search("confirm", text, re.I) and re.search(TOPICS[check], text, re.I)):
                problems["needed confirmations mentioned"].append(f"{name}: {check}")
        for item in bank["documents_still_needed"]:  # naming one accepted alternative is enough
            accepted = [d for d in DOCUMENTS if re.search(d, item, re.I)]
            if accepted and not any(re.search(d, text, re.I) for d in accepted):
                problems["missing documents named"].append(f"{name}: {item.split(',')[0]}")
        # Any request to confirm is needless if nothing is open; a topic that passed is always needless.
        rest = NOTHING_TO_CONFIRM.sub("", text)
        reminder_asks = any("confirm" in r.lower() for r in bank["reminders"])
        asked = " ".join(re.findall(r"confirm([^.;]*)", rest, re.I))
        closed = [t for t in ("Age at maturity", "Tenure", "Loan term")
                  if t not in to_confirm and re.search(TOPICS[t], asked, re.I)]
        if closed or (not to_confirm and not reminder_asks and re.search("confirm", rest, re.I)):
            problems["no needless confirmation"].append(f"{name}: {closed[0]}" if closed else name)
    return problems


class _Card:
    """Just enough of a source card for check_sources."""
    def __init__(self, bank: str, text: str):
        self.bank, self.text = bank, text


# ---------- Report ----------

def summarise(results: list[dict], votes: list[str] | None = None) -> str:
    used = [v for v in VARIANTS if any(r["variant"] == v for r in results)]
    names = list(next(r for r in results if "problems" in r)["problems"])
    lines = ["| Measure | " + " | ".join(f"{v}: {VARIANTS[v][0]}" for v in used) + " |",
             "| --- |" + " --- |" * len(used)]
    by_variant = {v: [r for r in results if r["variant"] == v] for v in used}

    def row(label, value):
        lines.append(f"| {label} | " + " | ".join(value(by_variant[v]) for v in used) + " |")

    for name in names:
        row(name, lambda rs: f"{sum(not r['problems'][name] for r in rs if 'problems' in r)} of {len(rs)}")
    done = {v: [r for r in rs if "problems" in r] for v, rs in by_variant.items()}
    lines.append("| passed all checks | " + " | ".join(
        f"{sum(not any(r['problems'].values()) for r in done[v])} of {len(by_variant[v])}" for v in used) + " |")
    lines.append("| average words for a bank | " + " | ".join(
        f"{sum(r['words_per_bank'] for r in done[v]) / len(done[v]):.0f}" if done[v] else "none" for v in used) + " |")
    row("average seconds", lambda rs: f"{sum(r['seconds'] for r in rs) / len(rs):.1f}")
    if votes:
        lines.append("| reviewer's first choice, labels hidden | " + " | ".join(
            f"{votes.count(v)} of {len(votes)}" for v in used) + " |")
    lines += ["", "Problems found:", ""]
    found = [f"- {r['variant']}, {r['id']}, run {r['run']}: {r.get('error') or '; '.join(f'{n} ({', '.join(p)})' for n, p in r['problems'].items() if p)}"
             for r in results if "error" in r or any(r["problems"].values())]
    return "\n".join(lines + (found or ["- none"]))


def write_review(results: list[dict], path: Path) -> dict[str, list[str]]:
    """Show the first run of each prompt in random order. Return the key: which text is which prompt."""
    key, lines = {}, ["# Blind review", "", "For each borrower, pick the text you would rather give an officer: 1, 2 or 3.", ""]
    for case_id in dict.fromkeys(r["id"] for r in results):
        shown = [r for r in results if r["id"] == case_id and r["run"] == 1]
        random.shuffle(shown)
        key[case_id] = [r["variant"] for r in shown]
        lines += [f"## {case_id}: {INPUTS[case_id]}", ""]
        for number, r in enumerate(shown, start=1):
            lines += [f"### Text {number}", "", r.get("error") or r["overview"], ""]
            lines += [f"- **{bank}:** {text}" for bank, text in r.get("explanations", {}).items()] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return key


def stand_in(prompt: str, facts: str, form):
    """Writes one fixed sentence for each bank. Scores from it mean nothing."""
    banks = [{"bank": b["bank"], "to_confirm": [], "to_prepare": [], "explanation": "The client fits the published limits.",
              "card_ids": list(b["cards"])[:1]} for b in json.loads(facts)["banks"]]
    return form.model_validate({"overview": "Test overview.", "banks": banks})


def add_votes(base: Path, votes: str) -> None:
    saved = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
    picks = votes.split(",")
    if len(picks) != len(saved["key"]) or not set(picks) <= {"1", "2", "3"}:
        sys.exit(f"Give {len(saved['key'])} choices, each 1, 2 or 3, for: {', '.join(saved['key'])}")
    saved["votes"] = {case_id: order[int(pick) - 1] for (case_id, order), pick in zip(saved["key"].items(), picks)}
    base.with_suffix(".json").write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    table = summarise(saved["results"], list(saved["votes"].values()))
    base.with_suffix(".md").write_text(f"# Prompt comparison: {base.name}\n\n{table}\n", encoding="utf-8")
    print(f"Your choices: {saved['votes']}\n\n{table}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids")
    parser.add_argument("--prompts", default="A,B,C")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--label", default="prompt-variants")
    parser.add_argument("--votes")
    parser.add_argument("--simulated", action="store_true")
    args = parser.parse_args()
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    base = folder / (f"simulated-{args.label}" if args.simulated else args.label)
    if args.votes:
        add_votes(base, args.votes)
        return

    chosen = args.ids.split(",") if args.ids else list(INPUTS)
    if unknown := set(chosen) - set(INPUTS):
        sys.exit(f"Unknown borrower: {', '.join(unknown)}. Choose from {', '.join(INPUTS)}.")
    prompts = args.prompts.split(",")
    if unknown := set(prompts) - set(VARIANTS):
        sys.exit(f"Unknown prompt: {', '.join(unknown)}. Choose from {', '.join(VARIANTS)}.")
    logging.disable(logging.CRITICAL)
    facts = {case_id: capture_facts(case_id) for case_id in chosen}  # before tracing: not part of the test
    if not args.simulated:
        setup_tracing()
    ask = stand_in if args.simulated else ask_structured

    results = []
    for case_id in chosen:
        for name in prompts:
            _, prompt, form = VARIANTS[name]
            for run in range(1, args.repeat + 1):
                result = {"id": case_id, "variant": name, "run": run}
                start = time.perf_counter()
                try:
                    with span(f"Prompt {name} {case_id} run {run}"):
                        answer = ask(prompt, facts[case_id], form)
                    result["seconds"] = round(time.perf_counter() - start, 1)
                    texts = {e.bank: e.explanation for e in answer.banks}
                    result |= {
                        "overview": answer.overview, "explanations": texts,
                        "words_per_bank": round(sum(len(t.split()) for t in texts.values()) / max(len(texts), 1), 1),
                        "problems": check_answer(answer, facts[case_id]),
                    }
                except Exception as error:  # one failed call must not stop the comparison
                    result["seconds"] = round(time.perf_counter() - start, 1)
                    result["error"] = f"{type(error).__name__}: {str(error)[:300]}"
                results.append(result)
                print(f"{len(results)} of {len(chosen) * len(prompts) * args.repeat}  {result.get('error') or 'answered'}")

    key = write_review(results, base.with_name(f"{base.name}-review.md"))
    base.with_suffix(".json").write_text(
        json.dumps({"key": key, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    if not any("problems" in r for r in results):
        sys.exit("Every call failed, so there is no table.")
    table = summarise(results)
    base.with_suffix(".md").write_text(f"# Prompt comparison: {base.name}\n\n{table}\n", encoding="utf-8")
    print(f"\nSaved to {folder}. Read {base.name}-review.md first; the table would tell you which prompt is which.")


if __name__ == "__main__":
    main()
