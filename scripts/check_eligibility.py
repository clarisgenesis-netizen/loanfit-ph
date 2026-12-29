"""Test the eligibility checker on 3 synthetic profiles. No model calls."""
from loanfit.criteria import find_criteria, load_criteria
from loanfit.eligibility import check_eligibility
from loanfit.profile import BorrowerProfile

BANKS = ("BDO", "Security Bank", "RCBC", "EastWest", "BPI", "PSBank")

PROFILES = {
    "A. Employee, 45, house": BorrowerProfile(
        "RCBC", "House and lot or townhouse", 3_000_000, 20,
        "Locally employed", 45, 3, 85_000, monthly_debts=3_000,
    ),
    "B. Self-employed, 48, condo": BorrowerProfile(
        "Security Bank", "Condo", 800_000, 20,
        "Self-employed", 48, 2, 42_000, co_borrower_income=15_000,
    ),
    "C. Seafarer, 47, house": BorrowerProfile(
        "RCBC", "House and lot or townhouse", 2_000_000, 20,
        "OFW", 47, 2.5, 35_000, co_borrower_income=20_000, ofw_type="Seafarer",
    ),
}

# Worked out by hand from the criteria file: (failed checks, limits to confirm).
EXPECTED = {
    "A": {"BDO": (0, 0), "Security Bank": (0, 0), "RCBC": (0, 0), "EastWest": (0, 1), "BPI": (0, 1), "PSBank": (0, 3)},
    "B": {"BDO": (1, 1), "Security Bank": (4, 0), "RCBC": (1, 1), "EastWest": (1, 1), "BPI": (0, 1), "PSBank": (0, 3)},
    "C": {"BDO": (0, 1), "Security Bank": (2, 0), "RCBC": (1, 2), "EastWest": (1, 2), "BPI": (0, 1), "PSBank": (0, 3)},
}

rows = load_criteria()
correct = 0
for title, profile in PROFILES.items():
    print(f"\n{title}")
    for bank in BANKS:
        result = check_eligibility(profile, find_criteria(rows, bank, profile))
        actual = (len(result.failed), len(result.to_confirm))
        match = actual == EXPECTED[title[0]][bank]
        correct += match
        print(f"  [{'OK' if match else 'WRONG'}] {bank}: {result.status}")
        for check in result.checks:
            if check.result == "fail" or check.confirm:
                print(f"       {check.name} ({check.result}): {check.detail}")

print(f"\n{correct} of {len(PROFILES) * len(BANKS)} results match the hand-worked answers.")
