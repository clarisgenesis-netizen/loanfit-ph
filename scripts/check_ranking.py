"""Test the ranking rule and the refusal by bank name. No model calls."""
from dataclasses import replace

from loanfit.criteria import load_criteria
from loanfit.documents import load_rules
from loanfit.profile import BorrowerProfile
from loanfit.rag import find_uncovered_bank
from loanfit.ranking import rank_banks

employee = BorrowerProfile(
    "BPI", "House and lot or townhouse", 3_000_000, 20,
    "Locally employed", 45, 3, 85_000, documents_on_hand=("coe", "payslips_3m"),
)
self_employed = BorrowerProfile(
    "Security Bank", "Condo", 800_000, 20,
    "Self-employed", 48, 2, 42_000, co_borrower_income=15_000,
)

# Each case: borrower, banks that already have the file, expected picks in order,
# and banks expected under "worth asking". Worked out from the criteria file.
CASES = {
    "1. Employee without an ITR, BPI first": (
        employee, ("BPI",), ("Security Bank", "BDO", "RCBC"), ()),
    "2. Self-employed, only two banks fit": (
        self_employed, ("Security Bank",), ("BPI", "PSBank"), ()),
    "3. Employee aged 48, RCBC sources conflict": (
        replace(employee, age=48), ("BDO",), ("BPI", "PSBank"), ("RCBC",)),
    "4. Full documents, tie broken by age then alphabet": (
        replace(employee, documents_on_hand=("coe", "payslips_3m", "itr")),
        ("PSBank",), ("BDO", "RCBC", "Security Bank"), ()),
    "5. Four banks already have the file": (
        employee, ("BPI", "Security Bank", "BDO", "RCBC"), ("EastWest", "PSBank"), ()),
    "6. No bank fits": (
        replace(employee, age=60, term_years=25, loan_amount=300_000), (), (), ()),
}

# Each question, and the uncovered bank it should be refused for (None: do not refuse).
NAMES = {
    "What is the minimum income at Metrobank?": "Metrobank",
    "Does Land Bank accept seafarers?": "Landbank",
    "Can we endorse to China Bank?": "Chinabank",
    "Is a Pag-IBIG loan better?": "Pag-IBIG",
    "How many months of bank statements does BPI need?": None,
    "May bank statements replace payslips at Security Bank?": None,
}

rows, rules = load_criteria(), load_rules()
correct = 0
for title, (profile, exclude, picks, asking) in CASES.items():
    ranking = rank_banks(profile, rows, rules, exclude)
    actual = tuple(r.bank for r in ranking.picks), tuple(r.bank for r in ranking.worth_asking)
    match = actual == (picks, asking)
    correct += match
    print(f"\n[{'OK' if match else 'WRONG'}] {title}")
    for place, r in enumerate(ranking.picks, start=1):
        spare = "no age limit published" if r.years_to_spare is None else f"{r.years_to_spare:g} years to spare"
        print(f"    {place}. {r.bank}: {len(r.eligibility.to_confirm)} to confirm, "
              f"{r.documents.missing_count} documents needed, {spare}")
    if not ranking.picks:
        print("    No bank fits the published limits.")
    for r in ranking.worth_asking:
        print(f"    Worth asking: {r.bank}. {r.eligibility.failed[0].detail}")

print("\nRefusal by bank name")
for question, expected in NAMES.items():
    found = find_uncovered_bank(question)
    match = found == expected
    correct += match
    print(f"  [{'OK' if match else 'WRONG'}] {question} Refused for: {found}")

print(f"\n{correct} of {len(CASES) + len(NAMES)} results match the expected answers.")
