"""Compares a borrower with one bank's published limits. Plain Python, no model."""
from dataclasses import dataclass

from loanfit.criteria import BankCriteria
from loanfit.profile import BorrowerProfile

PASS = "pass"
FAIL = "fail"
NOT_PUBLISHED = "not published"

# RCBC's website says 65 and its application form says 70. We apply 65.
RCBC_FORM_MAX_AGE = 70


@dataclass(frozen=True)
class Check:
    name: str
    result: str           # PASS, FAIL or NOT_PUBLISHED
    detail: str           # one sentence the officer can read
    confirm: bool = False  # True when the bank should be asked


@dataclass(frozen=True)
class EligibilityResult:
    bank: str
    criteria: BankCriteria
    checks: tuple[Check, ...]

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if c.result == FAIL]

    @property
    def to_confirm(self) -> list[Check]:
        return [c for c in self.checks if c.confirm]

    @property
    def status(self) -> str:
        if self.failed:
            return "Does not fit"
        if self.to_confirm:
            return "Fits, with limits to confirm"
        return "Fits published limits"


def _not_published(name: str) -> Check:
    return Check(name, NOT_PUBLISHED, "No published limit found. Confirm with the bank.", True)


def check_age(profile: BorrowerProfile, row: BankCriteria) -> Check:
    name = "Age at maturity"
    if row.max_age is None:
        return _not_published(name)
    age_at_maturity = profile.age + profile.term_years
    sum_text = f"Age {profile.age} plus a {profile.term_years}-year term is {age_at_maturity}"
    if age_at_maturity <= row.max_age:
        return Check(name, PASS, f"{sum_text}, within the limit of {row.max_age:g}.")
    detail = f"{sum_text}, over the limit of {row.max_age:g}."
    longest_term = int(row.max_age - profile.age)
    if longest_term >= 1:
        detail += f" A term of {longest_term} years or less would meet it."
    conflict = (
        row.bank == "RCBC"
        and row.status == "Conflict"
        and age_at_maturity <= RCBC_FORM_MAX_AGE
    )
    if conflict:
        detail += " Conflicting sources: RCBC's application form says 70 for employed applicants. Confirm with the bank."
    return Check(name, FAIL, detail, conflict)


def check_income(profile: BorrowerProfile, row: BankCriteria) -> Check:
    name = "Income"
    if row.min_income is None:
        return _not_published(name)
    combined = profile.monthly_income + profile.co_borrower_income
    highest = max(profile.monthly_income, profile.co_borrower_income)
    needs_one_earner = row.income_basis == "Single borrower"
    counted = highest if needs_one_earner else combined
    label = "Highest single income" if needs_one_earner else "Total income"
    if counted < row.min_income:
        return Check(name, FAIL, f"{label} of PHP {counted:,.0f} is below PHP {row.min_income:,.0f}.")
    detail = f"{label} of PHP {counted:,.0f} meets PHP {row.min_income:,.0f}."
    if row.income_basis == "Not stated" and highest < row.min_income:
        detail += " This needs both incomes. Confirm that the bank counts the co-borrower."
        return Check(name, PASS, detail, True)
    return Check(name, PASS, detail)


def check_tenure(profile: BorrowerProfile, row: BankCriteria) -> Check:
    name = "Tenure"
    if row.min_tenure is None:
        return _not_published(name)
    years = profile.tenure_years
    if years < row.min_tenure:
        return Check(name, FAIL, f"{years:g} years is below the minimum of {row.min_tenure:g}.")
    if row.tenure_text.startswith("2 to 3 years") and years < 3:
        return Check(name, PASS, f"{years:g} years, but the bank says 2 to 3. Confirm with the bank.", True)
    return Check(name, PASS, f"{years:g} years meets the minimum of {row.min_tenure:g}.")


def check_loan_amount(profile: BorrowerProfile, row: BankCriteria) -> Check:
    name = "Loan amount"
    # BDO states a minimum for house and lot or townhouse, but not for condo.
    bdo_condo = row.bank == "BDO" and profile.property_type == "Condo"
    if row.min_loan is None or bdo_condo:
        return _not_published(name)
    if profile.loan_amount < row.min_loan:
        return Check(name, FAIL, f"PHP {profile.loan_amount:,.0f} is below the minimum of PHP {row.min_loan:,.0f}.")
    return Check(name, PASS, f"PHP {profile.loan_amount:,.0f} meets the minimum of PHP {row.min_loan:,.0f}.")


def check_term(profile: BorrowerProfile, row: BankCriteria) -> Check:
    name = "Loan term"
    limit = row.max_term_condo if profile.property_type == "Condo" else row.max_term_house
    if limit is None:
        return _not_published(name)
    if profile.term_years > limit:
        return Check(name, FAIL, f"{profile.term_years} years is over the maximum of {limit:g}.")
    return Check(name, PASS, f"{profile.term_years} years is within the maximum of {limit:g}.")


def check_eligibility(profile: BorrowerProfile, row: BankCriteria) -> EligibilityResult:
    """Run all five checks for one bank."""
    checks = (
        check_age(profile, row),
        check_income(profile, row),
        check_tenure(profile, row),
        check_loan_amount(profile, row),
        check_term(profile, row),
    )
    return EligibilityResult(row.bank, row, checks)
