"""Check that the criteria file loads and the right row is found. No model calls."""
from dataclasses import replace

from loanfit.criteria import find_criteria, load_criteria
from loanfit.profile import BorrowerProfile

rows = load_criteria()
print("Rows loaded:", len(rows))

employee = BorrowerProfile(
    first_choice_bank="RCBC",
    property_type="House and lot or townhouse",
    loan_amount=3_000_000,
    term_years=20,
    borrower_type="Locally employed",
    age=45,
    tenure_years=3,
    monthly_income=85_000,
)
broker = replace(employee, licensed_broker=True)

print("1. BDO minimum income:", find_criteria(rows, "BDO", employee).min_income)
print("2. PSBank age limit:", find_criteria(rows, "PSBank", employee).max_age)
print("3. Broker at Security Bank:", find_criteria(rows, "Security Bank", broker).borrower_type)
print("4. Broker at BPI:", find_criteria(rows, "BPI", broker).borrower_type)

try:
    find_criteria(rows, "Chinabank", employee)
except ValueError as error:
    print("5. Chinabank:", error)

try:
    replace(employee, age=5, loan_amount=0)
except ValueError as error:
    print("6. Bad input:", error)
