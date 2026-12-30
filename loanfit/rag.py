"""Searches the bank criteria by meaning and returns passages with their sources."""
import csv
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import chromadb
from chromadb.config import Settings

from config import MAX_DISTANCE, TOP_K
from loanfit.criteria import BankCriteria

NOT_COVERED_FILE = Path(__file__).parent.parent / "data" / "banks_not_covered.csv"

# Other lenders an officer may ask about. Not a full list: the distance cutoff
# and the prompt catch the rest. Each pattern is matched as a whole word.
OTHER_LENDERS = {
    "Metrobank": r"metro\s?bank",
    "Landbank": r"land\s?bank",
    "PNB": r"pnb|philippine national bank",
    "AUB": r"aub|asia united bank",
    "Maybank": r"maybank",
    "Bank of Commerce": r"bank of commerce",
    "DBP": r"dbp|development bank of the philippines",
    "HSBC": r"hsbc",
    "Pag-IBIG": r"pag[\s-]?ibig",
}


@dataclass(frozen=True)
class Passage:
    """One index card: a single part of a single bank row."""
    bank: str
    borrower_type: str
    part: str  # "limits", "documents" or "notes"
    text: str
    source_url: str
    source_date: str
    retrieved_on: str

    @property
    def citation(self) -> str:
        dated = self.source_date or "undated"
        return (
            f"{self.bank}, {self.borrower_type}, {self.part}. "
            f"Source date: {dated}. Retrieved: {self.retrieved_on}. {self.source_url}"
        )


@dataclass(frozen=True)
class Match:
    passage: Passage
    distance: float  # smaller means closer in meaning


def _show(value: float | None, prefix: str = "", suffix: str = "") -> str:
    return "not published" if value is None else f"{prefix}{value:,.0f}{suffix}"


def build_passages(rows: list[BankCriteria]) -> list[Passage]:
    """Cut each bank row into three cards: limits, documents and notes."""
    passages = []
    for row in rows:
        who = f"{row.bank} home loan, {row.borrower_type}."
        parts = {
            "limits": (
                f"{who} Maximum age at loan maturity: {_show(row.max_age)}. "
                f"Minimum gross monthly income: {_show(row.min_income, 'PHP ')} "
                f"(income basis: {row.income_basis}). "
                f"Minimum tenure: {row.tenure_text}. "
                f"Minimum loan amount: {_show(row.min_loan, 'PHP ')}. "
                f"Maximum loan term: {_show(row.max_term_house, suffix=' years')} for house and lot, "
                f"{_show(row.max_term_condo, suffix=' years')} for condo."
            ),
            "documents": f"{who} Income documents required: {row.documents}",
            "notes": f"{who} Notes: {row.notes} {row.limits_notes}",
        }
        for part, text in parts.items():
            passages.append(Passage(
                row.bank, row.borrower_type, part, text,
                row.source_url, row.source_date, row.retrieved_on,
            ))
    return passages


def cards_for(rows: list[BankCriteria], row: BankCriteria) -> list[Passage]:
    """The three cards of one bank row. An exact lookup, so no embedding call is needed."""
    return [
        card for card in build_passages(rows)
        if (card.bank, card.borrower_type) == (row.bank, row.borrower_type)
    ]


def uncovered_banks(path: Path = NOT_COVERED_FILE) -> list[str]:
    """Partner banks that are outside the current scope."""
    with open(path, encoding="utf-8-sig", newline="") as file:
        return [row["Bank"] for row in csv.DictReader(file)]


def find_uncovered_bank(question: str) -> str | None:
    """Name the first bank in the question that we have no criteria for."""
    asked = question.lower().replace(" ", "")
    for bank in uncovered_banks():
        if bank.lower().removesuffix(" bank").replace(" ", "") in asked:
            return bank
    for lender, pattern in OTHER_LENDERS.items():
        if re.search(rf"\b(?:{pattern})\b", question, re.IGNORECASE):
            return lender
    return None


class CriteriaIndex:
    """Holds the cards in memory. Built once, when the app starts."""

    def __init__(self, rows: list[BankCriteria], embed: Callable[[list[str]], list[list[float]]]):
        self._embed = embed
        self._passages = build_passages(rows)
        client = chromadb.EphemeralClient(Settings(anonymized_telemetry=False))
        self._collection = client.create_collection(
            name=f"criteria-{uuid4().hex}",
            configuration={"hnsw": {"space": "cosine"}},
            embedding_function=None,  # we supply the embeddings ourselves
        )
        self._collection.add(
            ids=[str(number) for number in range(len(self._passages))],
            embeddings=embed([passage.text for passage in self._passages]),
            metadatas=[{"bank": passage.bank, "borrower_type": passage.borrower_type} for passage in self._passages],
        )

    def __len__(self) -> int:
        return len(self._passages)

    def nearest(self, question: str, bank: str | None = None, k: int = TOP_K,
                borrower_type: str | None = None) -> list[Match]:
        """The k closest cards, however far away they are."""
        filters = [{name: value} for name, value in
                   (("bank", bank), ("borrower_type", borrower_type)) if value]
        found = self._collection.query(
            query_embeddings=self._embed([question]),
            n_results=k,
            where={"$and": filters} if len(filters) > 1 else filters[0] if filters else None,
        )
        return [
            Match(self._passages[int(card_id)], distance)
            for card_id, distance in zip(found["ids"][0], found["distances"][0])
        ]

    def search(self, question: str, bank: str | None = None, k: int = TOP_K,
               borrower_type: str | None = None) -> list[Match]:
        """Only cards close enough to trust. An empty list means "I don't know"."""
        if not question.strip():
            raise ValueError("Please type a question first.")
        if find_uncovered_bank(question):
            return []
        return [m for m in self.nearest(question, bank, k, borrower_type) if m.distance <= MAX_DISTANCE]

