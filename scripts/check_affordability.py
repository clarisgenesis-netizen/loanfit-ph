"""Test the affordability calculator on 3 synthetic cases. No model calls."""
from dataclasses import replace

from config import DEFAULT_INTEREST_RATE
from loanfit.affordability import check_affordability
from loanfit.profile import BorrowerProfile

employee = BorrowerProfile(
    "RCBC", "House and lot or townhouse", 3_000_000, 20,
    "Locally employed", 45, 3, 85_000, monthly_debts=3_000,
)
seafarer = BorrowerProfile(
    "RCBC", "House and lot or townhouse", 2_000_000, 20,
    "OFW", 47, 2.5, 35_000, co_borrower_income=20_000, ofw_type="Seafarer",
)

# Each case: the borrower, and whether it should stay within the limit.
CASES = {
    "1. Employee, 20-year term": (employee, True),
    "2. Same employee, 10-year term": (replace(employee, term_years=10), False),
    "3. Seafarer with co-borrower": (seafarer, True),
}


def balance_after_last_payment(loan: float, payment: float, years: int) -> float:
    """Pay the loan month by month. A correct payment leaves nothing owed."""
    balance = loan
    for _ in range(years * 12):
        interest = balance * DEFAULT_INTEREST_RATE / 100 / 12
        balance = balance + interest - payment
    return balance


correct = 0
for title, (profile, expected) in CASES.items():
    result = check_affordability(profile)
    left = balance_after_last_payment(
        profile.loan_amount, result.monthly_payment, profile.term_years
    )
    passed = result.within_limit == expected and abs(left) < 1
    correct += passed
    print(f"\n{title} [{'OK' if passed else 'WRONG'}]")
    print(f"  {'Within limit' if result.within_limit else 'Warning'}: {result.detail}")
    print(f"  Balance after the last payment: PHP {abs(left):,.2f}")

print(f"\n{correct} of {len(CASES)} cases are correct.")
