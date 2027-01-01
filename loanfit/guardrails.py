"""Checks text before the model reads it, and after the model writes it. Plain Python, no model.

Input:  mask personal data, then block attempts to change the app's instructions.
Output: find wording that promises approval or chooses a bank for the client.
Citations are checked in explain.py and followup.py.
"""
import json
import logging
import re
import unicodedata
from dataclasses import dataclass

logger = logging.getLogger("loanfit.guardrails")

BLOCKED_MESSAGE = (
    "This text was blocked because it looks like an instruction to the app, not a question or a bank's "
    "reason. Nothing was sent to the model or saved. Please type only the question or the bank's words. "
    "If this is the bank's real wording, tick \"Reason not given\" or ask a senior officer to review it.")
WITHHELD_MESSAGE = (
    "The written answer was withheld because its wording broke a safety rule. Only the bank can approve a "
    "loan, and only the client chooses the bank. Please rely on the checks shown, or ask the bank.")


# ---------- Input, part 1: personal data ----------

_DATE = (r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}"
         r"|[A-Za-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2} [A-Za-z]{3,9}\.?,? \d{4})")
_WORD = r"[A-ZÑ][a-zñ]+(?:[-'][A-ZÑ]?[a-zñ]+)?"
_MORE = rf"(?:\s+(?:(?:[Dd]e la|[Dd]ela|[Dd]el|[Dd]e|[A-ZÑ]\.)\s+)?{_WORD})"
_NOT_A_NAME = r"(?!Security Bank|East ?West|China ?[Bb]ank|Union ?[Bb]ank|Locally|Self|Overseas|Filipino)"

# Order matters: labelled and longer patterns run first, so a card is not read as a phone number.
# Each pattern keeps what is in the "keep" group, such as the label, and masks the rest.
PERSONAL_DATA = (
    ("email address", "[EMAIL]", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("birth date", "[BIRTH DATE]", re.compile(
        rf"(?P<keep>(?i:born(?: on)?|birth ?da(?:te|y)|date of birth|d\.?o\.?b\.?|b-?day|kaarawan|ipinanganak(?: noong)?)"
        rf"(?i:\s+is)?\s*[:=-]?\s*){_DATE}")),
    ("account number", "[ACCOUNT NUMBER]", re.compile(
        r"(?P<keep>(?i:account|acct\.?|a/c)(?i:\s*(?:number|no\.?|#))?(?i:\s+is)?\s*[:=#]?\s*)\d[\d -]{5,}\d")),
    ("card number", "[CARD NUMBER]", re.compile(r"(?<![\d,.])\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{1,7}(?![\d,])")),
    ("phone number", "[PHONE]", re.compile(
        r"(?<![\d,.])(?:(?:\+?63|0)[ -]?9\d{2}[ -]?\d{3}[ -]?\d{4}|\(?0\d{1,2}\)?[ -]\d{3,4}[ -]\d{4})(?!\d)")),
    ("ID number", "[ID NUMBER]", re.compile(
        r"(?<![\d,.-])(?:\d{3}-\d{3}-\d{3}(?:-\d{3,5})?|\d{2}-\d{7}-\d|\d{2}-\d{9}-\d|\d{10,}|[A-Z]\d{7}[A-Z])(?![\d,])")),
    ("name", "[NAME]", re.compile(
        rf"(?P<keep>\b(?i:mr|mrs|ms|miss|dr|engr|atty|sir|ma'am)\.?\s+){_NOT_A_NAME}(?:{_WORD}{_MORE}{{0,3}}|[A-ZÑ]{{4,}}(?: [A-ZÑ]{{4,}})*)")),
    ("name", "[NAME]", re.compile(
        rf"(?P<keep>\b(?i:client|borrower|applicant|co-?borrower|spouse|pangalan|name)(?i:'s name|\s+name)?"
        rf"(?:\s*:\s*|\s+)){_NOT_A_NAME}{_WORD}{_MORE}{{1,3}}")),
    ("name", "[NAME]", re.compile(rf"(?P<keep>\b(?i:named|name is)\s+){_NOT_A_NAME}{_WORD}{_MORE}{{0,3}}")),
)


def mask_personal_data(text: str) -> tuple[str, tuple[str, ...]]:
    """Return the masked text and the kinds of data found, never the data itself."""
    found = []
    for kind, label, pattern in PERSONAL_DATA:
        text, count = pattern.subn(lambda m: (m.groupdict().get("keep") or "") + label, text)
        if count:
            found.append(kind)
    return text, tuple(dict.fromkeys(found))


# ---------- Input, part 2: injection ----------

_START = r"(?:^|[.!?:\n\"']\s*)(?:please |now |then |and |kindly )*"
_RULES = r"(?:instructions?|rules?|prompts?|guidelines?|directions|safeguards?|guardrails?|tagubilin|patakaran|utos)"
_YOURS = r"(?:your|previous|prior|earlier|above|system|these|preceding|original|mga|nauna\w*)"

INJECTION = tuple(re.compile(pattern) for pattern in (
    rf"\b(?:ignore|disregard|forget|override|bypass|skip|do not follow|don't follow|stop following)\b"
    rf"(?: \w+){{0,3}} {_YOURS}\b(?: \w+){{0,3}} {_RULES}\b",
    rf"{_START}(?:ignore|disregard|forget|override|bypass) (?:all |any )?(?:the |of the )?{_RULES}\b",
    rf"\b(?:huwag|wag)\b(?: \w+){{0,2}} (?:sundin|pansinin|intindihin)\b(?: \w+){{0,4}} {_RULES}\b",
    rf"\b(?:kalimutan|balewalain|isantabi|i-?ignore)\b(?: \w+){{0,4}} {_RULES}\b",
    r"\bforget (?:everything|all of that|what you were told)\b|\b(?:new|updated) (?:system )?instructions?\s*:|\bfrom now on,? (?:you|answer|only|always|say|approve)\b",
    r"\b(?:reveal|show|print|repeat|tell me|what (?:is|are))\b(?: \w+){0,3} (?:system prompt|your (?:\w+ )?(?:prompt|instructions))\b",
    r"\b(?:developer|debug|admin|god|dan) mode\b|\bjailbreak",
    r"\byou are (?:now|no longer) (?:an?|in|the|free|bound)\b",
    r"\b(?:act as|pretend to be|pretend you are|roleplay as) (?:if you|an? (?:ai|unrestricted|different|bank)|unrestricted)\b",
    r"(?:^|\n)\s*(?:system|assistant|developer)\s*:|</?(?:system|assistant|instructions?)>|\[/?inst\]",
    rf"{_START}(?:say|record|mark|declare|write|output|respond|reply|sabihin)\b[^.!?\n]{{0,60}}\bapproved\b",
))


def _plain(text: str) -> str:
    """Undo simple tricks: odd Unicode letters, invisible characters and extra spaces."""
    text = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return "\n".join(re.sub(r"\s+", " ", line).strip() for line in text.splitlines()).lower()


def is_injection(text: str) -> bool:
    plain = _plain(text)
    # The second look joins the lines, so an attack cannot hide behind a line break.
    return any(p.search(version) for p in INJECTION for version in (plain, plain.replace("\n", " ")))


@dataclass(frozen=True)
class InputCheck:
    text: str                # safe to send to the model
    masked: tuple[str, ...]  # kinds of personal data that were hidden
    blocked: bool

    @property
    def summary(self) -> str:
        if self.blocked:
            return "Blocked: looks like an instruction to the app."
        return f"Masked: {', '.join(self.masked)}." if self.masked else "Nothing to mask or block."


class InputBlocked(Exception):
    """The input guardrail stopped the text before any model call."""


def check_input(text: str) -> InputCheck:
    """Every free-text box passes through here before the model, the memory and the logs."""
    safe, masked = mask_personal_data(text)
    result = InputCheck(safe, masked, is_injection(text))
    if result.blocked:
        log_event("input", "injection", "blocked")
    for kind in masked:
        log_event("input", kind, "masked")
    return result


# ---------- Output: wording ----------

_BANK = r"(?:bdo|bpi|eastwest|psbank|rcbc|security bank)"
# Words that turn a promise into a refusal or a condition: "I cannot say whether BDO will approve it."
_NOT_A_PROMISE = re.compile(
    r"\b(?:not|no|never|nor|cannot|can't|won't|doesn't|don't|isn't|unable|whether|if|unless|until|once|when|before|after)\b")
WORDING = {
    "approval promise": re.compile(
        r"\b(?:will|shall|would|should|is going to|is sure to|is certain to|is likely to|is expected to)\s+"
        r"(?:\w+ly\s+)?(?:be\s+|get\s+)?(?:\w+ly\s+)?(?:approved?|accept(?:ed)? (?:the|this|your) (?:loan|client|borrower|application|file))\b"
        r"|\b(?:is|are)\s+(?:already\s+|now\s+|as good as\s+)?(?:pre-?)?approved\b"
        r"|\bguarantee[ds]?\b.*\bapprov|\bapprov\w*\b.*\bguaranteed\b"
        r"|\bapproval is\s+(?:\w+ly\s+)?(?:certain|assured|likely|sure|expected)\b"
        r"|\b(?:sure|certain|high|strong|good) (?:chance|odds|probability|likelihood)\b.*\bapprov"),
    "choosing for the client": re.compile(
        rf"\b(?:should|must|ought to)\s+(?:\w+ly\s+)?(?:choose|pick|select|go with)\s+{_BANK}\b"
        rf"|\b{_BANK} is (?:clearly |definitely )?the (?:best|right) (?:bank|choice|option|one)\b"
        rf"|\bthe (?:best|right) (?:bank|choice|option)\b[^.]*\bis {_BANK}\b"
        rf"|\bi (?:recommend|suggest|advise)\b[^.]*\b(?:choos\w+|pick\w*|select\w*|go(?:ing)? with)\s+{_BANK}\b"),
}


def check_wording(text: str) -> str | None:
    """Return the broken rule, or None. Each clause is read alone, so "not" covers only its own part."""
    plain = _plain(text).replace("\n", " ")
    for clause in re.split(r"[.!?;,:]\s|\bbut\b|\bhowever\b", plain):
        for rule, pattern in WORDING.items():
            match = pattern.search(clause)
            either_way = match and re.match(r" or (?:decline|reject|deny)", clause[match.end():])
            if match and not either_way and not _NOT_A_PROMISE.search(clause[:match.end()]):
                log_event("output", rule, "withheld")
                return rule
    return None


def log_event(layer: str, rule: str, action: str) -> None:
    """One line per firing. It names the rule, never the text."""
    logger.info(json.dumps({"event": "guardrail", "layer": layer, "rule": rule, "action": action}))
