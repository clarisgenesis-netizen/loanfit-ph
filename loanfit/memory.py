"""What the app remembers about one client's file, for this browser session only."""
from dataclasses import dataclass, field

MAX_QUESTIONS = 3  # enough for "What about BPI?" without a long, costly history


@dataclass(frozen=True)
class Decline:
    """One bank's answer. The officer's original words are not kept."""
    bank: str
    categories: tuple[str, ...]  # for example ("income",); see declines.py


@dataclass
class CaseMemory:
    """Stored: banks that have the file, declines, and the last few follow-up questions.

    Reset replaces it with an empty one.
    """
    endorsed: list[str] = field(default_factory=list)
    declines: list[Decline] = field(default_factory=list)
    questions: list[tuple[str, str]] = field(default_factory=list)  # (question, answer)

    def remember_question(self, question: str, answer: str) -> None:
        self.questions = [*self.questions, (question, answer)][-MAX_QUESTIONS:]

    def record(self, decline: Decline) -> None:
        """Save a decline. A new answer from the same bank replaces the old one."""
        self.declines = [d for d in self.declines if d.bank != decline.bank] + [decline]

    @property
    def declined(self) -> list[str]:
        return [d.bank for d in self.declines]

    @property
    def still_reviewing(self) -> list[str]:
        return [bank for bank in self.endorsed if bank not in self.declined]

    @property
    def already_used(self) -> set[str]:
        """Banks that must not be suggested again."""
        return {*self.endorsed, *self.declined}
