"""Finds the income documents still missing for each bank. No model."""
import json
from dataclasses import dataclass
from pathlib import Path

from loanfit.criteria import BankCriteria
from loanfit.profile import BorrowerProfile

RULES_FILE = Path(__file__).parent.parent / "data" / "document_rules.json"


@dataclass(frozen=True)
class MissingItem:
    need: int                             # how many of the options are still needed
    options: tuple[tuple[str, ...], ...]  # each option is one document or its equivalents


@dataclass(frozen=True)
class DocumentGap:
    bank: str
    missing: tuple[MissingItem, ...]
    reminders: tuple[str, ...]  # conditions to mention, not counted as missing

    @property
    def missing_count(self) -> int:
        return sum(item.need for item in self.missing)


def load_rules(path: Path = RULES_FILE) -> dict:
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def expand(documents: set[str], rules: dict) -> set[str]:
    """Add what each document also covers: 6 months of payslips include 3 months."""
    covered = set(documents)
    for document in documents:
        covered.update(rules["covers"].get(document, []))
    return covered


def _applies(entry: dict, profile: BorrowerProfile) -> bool:
    """True when the entry has no condition, or the borrower meets it."""
    for field, wanted in entry.get("when", {}).items():
        if field == "holds":  # the borrower already has this document
            if wanted not in profile.documents_on_hand:
                return False
            continue
        actual = getattr(profile, field)
        if isinstance(wanted, list):
            if actual not in wanted:
                return False
        elif actual != wanted:
            return False
    return True


def _still_missing(group: dict, have: set[str]) -> list[MissingItem]:
    options = [(o,) if isinstance(o, str) else tuple(o) for o in group["of"]]
    not_held = [option for option in options if not have.intersection(option)]
    if group["need"] == "all":
        return [MissingItem(1, (option,)) for option in not_held]
    still_needed = group["need"] - (len(options) - len(not_held))
    return [MissingItem(still_needed, tuple(not_held))] if still_needed > 0 else []


def check_documents(profile: BorrowerProfile, row: BankCriteria, rules: dict) -> DocumentGap:
    """Compare the documents on hand with one bank's rules."""
    unknown = set(profile.documents_on_hand) - set(rules["documents"])
    if unknown:
        raise ValueError(f"Unknown documents: {', '.join(sorted(unknown))}.")
    for rule in rules["rules"]:
        if (rule["bank"], rule["borrower_type"]) == (row.bank, row.borrower_type):
            break
    else:
        raise ValueError(f"No document rules on file for {row.bank}, {row.borrower_type}.")
    have = expand(set(profile.documents_on_hand), rules)
    missing = []
    for group in rule["groups"]:
        if _applies(group, profile):
            missing.extend(_still_missing(group, have))
    reminders = tuple(r["text"] for r in rule["reminders"] if _applies(r, profile))
    return DocumentGap(row.bank, tuple(missing), reminders)


def describe(item: MissingItem, rules: dict) -> str:
    """Turn a missing item into words the officer can read."""
    names = [" or ".join(rules["documents"][d] for d in option) for option in item.options]
    if len(names) == 1:
        return names[0]
    return f"Any {item.need} of: " + "; ".join(names)


def _satisfies(getting: MissingItem, other: MissingItem, rules: dict) -> bool:
    """True when any way of meeting `getting` also meets `other`."""
    if getting == other or len(getting.options) != 1 or other.need != 1:
        return False
    accepted = {document for option in other.options for document in option}
    return all(expand({document}, rules) & accepted for document in getting.options[0])


def combined_checklist(gaps: list[DocumentGap], rules: dict) -> list[tuple[str, list[str]]]:
    """Merge several banks' gaps into one list of (what to get, which banks need it)."""
    needed: dict[MissingItem, list[str]] = {}
    for gap in gaps:
        for item in gap.missing:
            needed.setdefault(item, []).append(gap.bank)

    # Drop an item when another item on the list already takes care of it.
    for item in list(needed):
        for getting in needed:
            if _satisfies(getting, item, rules):
                needed[getting].extend(b for b in needed[item] if b not in needed[getting])
                del needed[item]
                break
    return [(describe(item, rules), banks) for item, banks in needed.items()]
