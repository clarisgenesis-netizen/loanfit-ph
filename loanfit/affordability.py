"""Estimates the monthly payment and compares it with income. No model."""
from dataclasses import dataclass

from config import DEFAULT_INTEREST_RATE, MAX_DEBT_RATIO
from loanfit.profile import BorrowerProfile


@dataclass(frozen=True)
class AffordabilityResult:
    monthly_payment: float
    total_monthly: float  # loan payment plus existing debts
    ratio: float          # 0.33 means 33% of gross income
    within_limit: bool
    detail: str


def payment_factor(annual_rate: float, years: int) -> float:
    """Monthly payment for each peso borrowed (standard amortization formula)."""
    months = years * 12
    monthly_rate = annual_rate / 100 / 12
    if monthly_rate == 0:
        return 1 / months
    return monthly_rate / (1 - (1 + monthly_rate) ** -months)


def check_affordability(
    profile: BorrowerProfile,
    annual_rate: float = DEFAULT_INTEREST_RATE,
    max_ratio: float = MAX_DEBT_RATIO,
) -> AffordabilityResult:
    """A warning on the whole file. It never rejects a bank."""
    if not 0 <= annual_rate <= 30:
        raise ValueError("Interest rate must be between 0 and 30 percent.")
    factor = payment_factor(annual_rate, profile.term_years)
    payment = profile.loan_amount * factor
    total = payment + profile.monthly_debts
    income = profile.monthly_income + profile.co_borrower_income
    ratio = total / income
    within_limit = ratio <= max_ratio

    detail = (
        f"Estimated payment of PHP {payment:,.0f} plus debts of PHP {profile.monthly_debts:,.0f} "
        f"is {ratio:.1%} of gross income. Our assumed limit is {max_ratio:.0%}."
    )
    if not within_limit:
        room = max_ratio * income - profile.monthly_debts
        if room > 0:
            detail += f" A loan of about PHP {room / factor:,.0f} would stay within it."
        else:
            detail += " Existing debts alone already reach it."
    return AffordabilityResult(payment, total, ratio, within_limit, detail)
