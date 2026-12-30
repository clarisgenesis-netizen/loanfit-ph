"""Ranks the banks that could take the file. Plain Python, no model."""
from collections.abc import Collection
from dataclasses import dataclass

from loanfit.criteria import BankCriteria, find_criteria
from loanfit.documents import DocumentGap, check_documents
from loanfit.eligibility import EligibilityResult, check_eligibility
from loanfit.profile import BorrowerProfile

MAX_PICKS = 3


@dataclass(frozen=True)
class BankReview:
    """Everything we know about one bank for one borrower."""
    bank: str
    eligibility: EligibilityResult
    documents: DocumentGap
    years_to_spare: float | None  # years below the age limit; None if not published

    @property
    def worth_asking(self) -> bool:
        """True when every failed limit comes from conflicting official sources."""
        failed = self.eligibility.failed
        return bool(failed) and all(check.confirm for check in failed)


@dataclass(frozen=True)
class Ranking:
    picks: tuple[BankReview, ...]         # the best banks, at most MAX_PICKS
    also_fit: tuple[BankReview, ...]      # fit too, but ranked lower
    worth_asking: tuple[BankReview, ...]  # not recommended: the bank's sources conflict
    not_fitting: tuple[BankReview, ...]   # fail at least one published limit


def review_bank(
    profile: BorrowerProfile, bank: str, rows: list[BankCriteria], rules: dict
) -> BankReview:
    """Run the eligibility and document checks for one bank."""
    row = find_criteria(rows, bank, profile)
    age_at_maturity = profile.age + profile.term_years
    return BankReview(
        bank=bank,
        eligibility=check_eligibility(profile, row),
        documents=check_documents(profile, row, rules),
        years_to_spare=None if row.max_age is None else row.max_age - age_at_maturity,
    )


def _sort_key(review: BankReview) -> tuple:
    """Python compares these left to right, so a later item only breaks a tie."""
    spare = review.years_to_spare
    return (
        len(review.eligibility.to_confirm),  # fewest limits to confirm
        review.documents.missing_count,      # fewest documents still needed
        spare is None,                       # published age limits first
        -(spare or 0),                       # most years below the age limit
        review.bank,                         # alphabetical
    )


def rank_banks(
    profile: BorrowerProfile,
    rows: list[BankCriteria],
    rules: dict,
    exclude: Collection[str] = (),
    same_blocker: Collection[str] = (),
) -> Ranking:
    """Rank every covered bank, except those that already have the file.

    Banks in same_blocker go last, because another bank declined on the same limit.
    """
    banks = sorted({row.bank for row in rows} - set(exclude))
    reviews = sorted((review_bank(profile, b, rows, rules) for b in banks),
                     key=lambda r: (r.bank in same_blocker, *_sort_key(r)))
    fitting = [r for r in reviews if not r.eligibility.failed]
    return Ranking(
        picks=tuple(fitting[:MAX_PICKS]),
        also_fit=tuple(fitting[MAX_PICKS:]),
        worth_asking=tuple(r for r in reviews if r.worth_asking),
        not_fitting=tuple(r for r in reviews if r.eligibility.failed and not r.worth_asking),
    )
