"""The borrower's facts, checked once on entry. No names, birth dates or contacts."""
from dataclasses import dataclass

BORROWER_TYPES = ("Locally employed", "Self-employed", "OFW")
PROPERTY_TYPES = ("House and lot or townhouse", "Condo")
OFW_TYPES = ("Land-based", "Direct hire", "Seafarer")


@dataclass(frozen=True)
class BorrowerProfile:
    first_choice_bank: str
    property_type: str
    loan_amount: float
    term_years: int
    borrower_type: str
    age: int
    tenure_years: float
    monthly_income: float
    co_borrower_income: float = 0
    monthly_debts: float = 0
    ofw_type: str | None = None
    earns_commission: bool = False
    licensed_broker: bool = False
    documents_on_hand: tuple[str, ...] = ()

    def __post_init__(self):
        """Collect every problem first, so the officer can fix them all at once."""
        problems = []
        if self.property_type not in PROPERTY_TYPES:
            problems.append("Choose a property type.")
        if self.borrower_type not in BORROWER_TYPES:
            problems.append("Choose a borrower type.")
        if self.borrower_type == "OFW" and self.ofw_type not in OFW_TYPES:
            problems.append("Choose an OFW type.")
        if not 18 <= self.age <= 100:
            problems.append("Age must be between 18 and 100.")
        if not 1 <= self.term_years <= 30:
            problems.append("Loan term must be between 1 and 30 years.")
        if self.loan_amount <= 0:
            problems.append("Loan amount must be more than zero.")
        if self.monthly_income <= 0:
            problems.append("Gross monthly income must be more than zero.")
        if min(self.tenure_years, self.co_borrower_income, self.monthly_debts) < 0:
            problems.append("Years of work, co-borrower income and debts cannot be negative.")
        if problems:
            raise ValueError(" ".join(problems))
