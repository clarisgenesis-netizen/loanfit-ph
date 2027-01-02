"""Read the saved "what if" answers and check the limits they tell the officer to confirm.

    uv run python -m eval.check_limits baseline

It makes no API calls and never changes the saved results, so the same check can score
the answers from before and after a fix. Output: eval/results/<label>-limits.md

Two questions for each answer to a "what if" question that needs check_banks:
1. wrong limit:  does it say that a limit is unpublished, or needs confirming, when the bank publishes it?
2. limits named: for each bank that fits with limits to confirm, does it name every one of those limits?
"""
import json
import re
import sys
from dataclasses import replace

from eval.run_eval import HERE, make_profile, rows, rules
from loanfit.ranking import review_bank

BANKS = sorted({row.bank for row in rows})

# The words an answer may use for each of the five checks in loanfit/eligibility.py.
WORDS = {
    "Age at maturity": r"\bages?\b",
    "Income": r"\bincomes?\b",
    "Tenure": r"\btenure\b|\b(?:years|length|time) (?:in|of) (?:work|business|employment|service|operation)",
    "Loan amount": r"\bloan[- ]amounts?\b|\bloan size\b|\bminimum loan\b",
    "Loan term": r"\bterms?\b",
}
# "a 15-year term" or "term is 15 years" repeats the question. It is not a statement about a limit.
REPEATED_QUESTION = r"\b\d+[- ]years?(?:[- ]loan)?[- ]term\b|\bterm (?:is|of|to|were|was) \d+ years?\b"
# "confirm the loan amount, though the term fits": only the words before "though" are to confirm.
CONTRAST = r"\b(?:but|though|although|while|because|since)\b"
TO_CONFIRM_BEFORE = r"(?:no published|unpublished|not publish\w*|n't publish\w*|\bconfirm\w*)(.*)"
TO_CONFIRM_AFTER = r"(.{0,40})(?:\bnot published|n't published|\bunpublished)"


def limits_in(text: str) -> set[str]:
    return {name for name, words in WORDS.items() if re.search(words, text, re.IGNORECASE)}


def read_answer(answer: str) -> list[tuple[set[str], str]]:
    """Cut the answer into parts, each with the banks it is about."""
    parts, banks = [], set()
    for part in re.split(r"(?<=[.;])\s+|(?<=\)),?\s+|\n+", answer):
        banks = {b for b in BANKS if b in part} or banks  # no bank named: still about the last one
        parts.append((banks, re.sub(REPEATED_QUESTION, "", part, flags=re.IGNORECASE)))
    return parts


def check_answer(answer: str, truth: dict[str, tuple[str, set[str]]]) -> tuple[list[str], list[str]]:
    """Compare the answer with the true limits to confirm. Returns (wrong, missing)."""
    wrong, named = [], {bank: set() for bank in truth}
    for banks, text in read_answer(answer):
        for bank in banks:
            named[bank] |= limits_in(text)
        allowed = set().union(*(truth[bank][1] for bank in banks))
        claimed = set()
        for pattern in (TO_CONFIRM_BEFORE, TO_CONFIRM_AFTER):
            for match in re.finditer(pattern, text, re.IGNORECASE):
                claimed |= limits_in(re.split(CONTRAST, match.group(1), flags=re.IGNORECASE)[0])
        if banks:
            wrong += [f"{', '.join(sorted(banks))}: {name}" for name in sorted(claimed - allowed)]
    missing = [f"{bank}: {', '.join(sorted(confirm - named[bank]))}"
               for bank, (status, confirm) in truth.items()
               if status == "Fits, with limits to confirm" and confirm - named[bank]]
    return list(dict.fromkeys(wrong)), missing


def true_limits(case: dict) -> dict[str, tuple[str, set[str]]]:
    """Run the Python checks on the changed borrower. The change comes from the scenario, not the model."""
    borrower = replace(make_profile(case["profile"]), **case["follow_up_change"])
    reviews = {bank: review_bank(borrower, bank, rows, rules).eligibility for bank in BANKS}
    return {bank: (r.status, {c.name for c in r.to_confirm}) for bank, r in reviews.items()}


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Give one label, for example: uv run python -m eval.check_limits baseline")
    label = sys.argv[1]
    cases = {c["id"]: c for c in json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))}
    saved = json.loads((HERE / "results" / f"{label}-scenarios.json").read_text(encoding="utf-8"))

    lines, no_wrong, all_named, scored = [], 0, 0, 0
    for result in saved:
        case = cases[result["id"]]
        if "follow_up_change" not in case or "answer" not in result:
            continue
        # An answer from the wrong tool is scored too, so a failure never drops out of the total.
        wrong, missing = check_answer(result["answer"], true_limits(case))
        scored, no_wrong, all_named = scored + 1, no_wrong + (not wrong), all_named + (not missing)
        lines.append(f"| {case['id']} | {'; '.join(wrong) or 'none'} | {'; '.join(missing) or 'none'} |")
    if not scored:
        sys.exit("No what-if answers to score.")

    table = "\n".join([
        "| Check | Passed |", "| --- | --- |",
        f"| No wrong limit | {no_wrong} of {scored} |",
        f"| Every limit to confirm is named | {all_named} of {scored} |", "",
        "| Case | Wrong limit | Limits not named |", "| --- | --- | --- |", *lines])
    path = HERE / "results" / f"{label}-limits.md"
    path.write_text(f"# {label}: limits to confirm in what-if answers\n\n{table}\n", encoding="utf-8")
    print(f"{table}\n\nSaved to {path}")


if __name__ == "__main__":
    main()
