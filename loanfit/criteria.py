"""Reads the bank criteria file and finds the row that applies to a borrower."""
import csv
from dataclasses import dataclass
from pathlib import Path

from loanfit.profile import BorrowerProfile

CRITERIA_FILE = Path(__file__).parent.parent / "data" / "bank_criteria.csv"

# The form's wording on the left, the file's wording on the right.
ROW_NAMES = {
    "Locally employed": "Locally-employed / Commission earner",
    "Self-employed": "Self-employed",
    "OFW": "OFW",
}


@dataclass(frozen=True)
class BankCriteria:
    bank: str
    borrower_type: str
    status: str
    max_age: float | None
    min_income: float | None
    min_tenure: float | None
    tenure_text: str
    income_basis: str
    min_loan: float | None
    max_term_house: float | None
    max_term_condo: float | None
    documents: str
    source_url: str
    source_date: str
    retrieved_on: str
    notes: str
    limits_notes: str


def to_number(text: str) -> float | None:
    """Turn "50,000" into 50000.0, and "Not published" into None."""
    cleaned = text.strip().replace(",", "")
    if cleaned == "Not published":
        return None
    return float(cleaned)  # anything unexpected stops here with a ValueError


def load_criteria(path: Path = CRITERIA_FILE) -> list[BankCriteria]:
    """Read every row of the criteria file."""
    with open(path, encoding="utf-8-sig", newline="") as file:
        return [
            BankCriteria(
                bank=row["Bank"],
                borrower_type=row["Borrower type"],
                status=row["Status"],
                max_age=to_number(row["Max age at maturity"]),
                min_income=to_number(row["Min gross monthly income (PHP)"]),
                min_tenure=to_number(row["Min tenure (years)"]),
                tenure_text=row["Min tenure"],
                income_basis=row["Income basis"],
                min_loan=to_number(row["Min loan amount (PHP)"]),
                max_term_house=to_number(row["Max term, house and lot (years)"]),
                max_term_condo=to_number(row["Max term, condo (years)"]),
                documents=row["Key income documents"],
                source_url=row["Source URL"],
                source_date=row["Source date"],
                retrieved_on=row["Retrieved on"],
                notes=row["Notes"],
                limits_notes=row["Limits source and notes"],
            )
            for row in csv.DictReader(file)
        ]


def find_criteria(
    rows: list[BankCriteria], bank: str, profile: BorrowerProfile
) -> BankCriteria:
    """Return the one row that applies to this bank and borrower."""
    row_name = ROW_NAMES[profile.borrower_type]
    # Security Bank lists licensed brokers under self-employed.
    if (
        bank == "Security Bank"
        and profile.licensed_broker
        and profile.borrower_type == "Locally employed"
    ):
        row_name = "Self-employed"
    for row in rows:
        if row.bank == bank and row.borrower_type == row_name:
            return row
    raise ValueError(f"{bank} is not covered: no published criteria on file.")
