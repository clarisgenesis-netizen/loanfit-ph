"""Test the document-gap checker on 6 synthetic borrowers. No model calls."""
from dataclasses import replace

from loanfit.criteria import find_criteria, load_criteria
from loanfit.documents import check_documents, combined_checklist, describe, load_rules
from loanfit.profile import BorrowerProfile

BANKS = ("BDO", "Security Bank", "RCBC", "EastWest", "BPI", "PSBank")

employee = BorrowerProfile(
    "RCBC", "House and lot or townhouse", 3_000_000, 20,
    "Locally employed", 45, 3, 85_000, documents_on_hand=("coe", "payslips_3m"),
)
full_set = ("coe", "payslips_3m", "itr")
seafarer = replace(
    employee, borrower_type="OFW", ofw_type="Seafarer",
    documents_on_hand=("crew_contract", "payslips_3m"),
)

# Each case: the borrower, and the number of documents still needed at each bank,
# worked out from the "Key income documents" column in the order of BANKS.
CASES = {
    "1. Employee without an ITR": (employee, (1, 0, 1, 1, 1, 1)),
    "2. Commission earner with COE, payslips and ITR": (
        replace(employee, earns_commission=True, documents_on_hand=full_set), (0, 1, 0, 2, 2, 0)),
    "3. Licensed broker with COE, payslips and ITR": (
        replace(employee, licensed_broker=True, documents_on_hand=full_set), (0, 2, 0, 0, 0, 0)),
    "4. Seafarer with crew contract and payslips": (seafarer, (0, 0, 0, 2, 1, 0)),
    "5. Direct-hire OFW with a COE only": (
        replace(seafarer, ofw_type="Direct hire", documents_on_hand=("coe",)), (0, 1, 1, 3, 2, 1)),
    "6. Employee with a signed Form 2316": (
        replace(employee, documents_on_hand=("coe", "payslips_3m", "bir_2316")), (0, 0, 0, 0, 0, 0)),
}

# Banks to merge into one combined checklist, by case number.
COMBINED = {"1": ("RCBC", "BDO", "BPI", "PSBank"), "2": ("Security Bank", "EastWest", "BPI")}

rows = load_criteria()
rules = load_rules()

# Every bank row in the criteria file must have its own document rule.
row_keys = {(r.bank, r.borrower_type) for r in rows}
rule_keys = {(r["bank"], r["borrower_type"]) for r in rules["rules"]}
print("Rules match the 18 criteria rows:", row_keys == rule_keys and len(rules["rules"]) == 18)

correct = 0
for title, (profile, expected) in CASES.items():
    print(f"\n{title}")
    gaps = []
    for bank, expected_count in zip(BANKS, expected):
        gap = check_documents(profile, find_criteria(rows, bank, profile), rules)
        gaps.append(gap)
        match = gap.missing_count == expected_count
        correct += match
        print(f"  [{'OK' if match else 'WRONG'}] {bank}: {gap.missing_count} still needed")
        for item in gap.missing:
            print(f"       {describe(item, rules)}")
    if title[0] in COMBINED:
        print(f"  Combined checklist for {', '.join(COMBINED[title[0]])}:")
        chosen = [gap for gap in gaps if gap.bank in COMBINED[title[0]]]
        for text, banks in combined_checklist(chosen, rules):
            print(f"       {text} ({', '.join(banks)})")

print(f"\n{correct} of {len(CASES) * len(BANKS)} counts match the hand-worked answers.")
