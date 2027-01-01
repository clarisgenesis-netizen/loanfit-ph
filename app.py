"""LoanFit PH: the account officer's screen. All decisions are made in loanfit/."""
import logging

import streamlit as st
from openai import OpenAIError

from config import DEFAULT_INTEREST_RATE
from loanfit.criteria import load_criteria
from loanfit.declines import NOT_GIVEN
from loanfit.documents import load_rules
from loanfit.followup import FollowUpResult, answer_question
from loanfit.guardrails import BLOCKED_MESSAGE, InputBlocked, mask_personal_data
from loanfit.llm import ModelAnswerError, embed
from loanfit.memory import CaseMemory, Decline
from loanfit.planner import (
    EndorsementPlan, NextBanks, StepError, StepLog, build_plan, interpret_reason, plan_next_banks,
)
from loanfit.profile import BORROWER_TYPES, OFW_TYPES, PROPERTY_TYPES, BorrowerProfile
from loanfit.rag import CriteriaIndex, uncovered_banks
from loanfit.ranking import BankReview, Ranking
from loanfit.tracing import setup_tracing

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)

# The number is the width of the side panel in pixels.
st.set_page_config(page_title="LoanFit PH", layout="wide", initial_sidebar_state=380)
# Use more of the page: smaller margins and a smaller title.
st.markdown("""<style>
[data-testid="stHeader"] {background: transparent; height: 2.5rem;}
[data-testid="stMainBlockContainer"] {padding: 1.5rem 2.5rem 1.5rem;}
[data-testid="stMainBlockContainer"] h1 {font-size: 2rem; padding: 0;}
[data-testid="stMainBlockContainer"] h1 span span {color: #FF8904 !important;}
[data-testid="stMainBlockContainer"] h3 {font-size: 1.25rem; padding: 0.4rem 0;}
[data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"] {gap: 0.7rem;}
[data-testid="stAlertContainer"] {padding: 0.7rem 1rem;}
[data-testid="stMainBlockContainer"] [data-testid="stExpander"] summary {padding: 0.35rem 0.75rem;}
[data-testid="stSidebarHeader"] {height: 2.5rem; margin-bottom: 0;}
[data-testid="stWidgetLabel"] p {color: #8EC5FF; font-weight: 600;}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color: #A9B8D0 !important; opacity: 1;}
[data-testid="stSidebar"] h3 {background: linear-gradient(90deg, #F54900, #CA3500); color: white;
  padding: 0.6rem 1rem; border-radius: 0.6rem; font-size: 1.1rem; margin-bottom: 0.6rem;}
button[kind="primary"], button[kind="primaryFormSubmit"] {font-weight: 700;}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def start_tracing() -> None:
    """Connect to Logfire once, not on every click."""
    setup_tracing()


@st.cache_data
def load_data():
    """Read the data files once, not on every click."""
    return load_criteria(), load_rules()


@st.cache_resource(show_spinner="Preparing the bank criteria...")
def load_index() -> CriteriaIndex:
    """Build the search index once, when the first question needs it."""
    return CriteriaIndex(load_criteria(), embed)


def show_form(banks: list[str], documents: dict[str, str], case: int) -> tuple[dict, float]:
    """Draw the inputs. An empty box returns None, so we can tell it apart from zero.

    The case number is part of every key: after a Reset the keys change, so Streamlit
    draws new, empty boxes.
    """
    values = {}
    values["first_choice_bank"] = st.selectbox(
        "Client's first-choice bank", banks, index=None, placeholder="Choose a bank", key=f"first_choice_bank-{case}")
    values["property_type"] = st.selectbox(
        "Property type", PROPERTY_TYPES, index=None, placeholder="Choose a type", key=f"property_type-{case}")
    left, right = st.columns([3, 2])
    values["loan_amount"] = left.number_input(
        "Loan amount (PHP)", min_value=0, value=None, step=100_000, key=f"loan_amount-{case}")
    values["term_years"] = right.number_input(
        "Term (years)", min_value=1, max_value=30, value=None, key=f"term_years-{case}")
    values["borrower_type"] = st.selectbox(
        "Borrower type", BORROWER_TYPES, index=None, placeholder="Choose a type", key=f"borrower_type-{case}")
    # These appear only when they matter for the borrower type.
    if values["borrower_type"] == "OFW":
        values["ofw_type"] = st.selectbox(
            "OFW type", OFW_TYPES, index=None, placeholder="Choose a type", key=f"ofw_type-{case}")
    if values["borrower_type"] == "Locally employed":
        values["earns_commission"] = st.checkbox("Earns commission", key=f"earns_commission-{case}")
    if values["borrower_type"] in ("Locally employed", "Self-employed"):
        values["licensed_broker"] = st.checkbox("Licensed real estate or insurance broker", key=f"licensed_broker-{case}")
    values["monthly_income"] = st.number_input(
        "Gross monthly income (PHP)", min_value=0, value=None, step=5_000, key=f"monthly_income-{case}")
    left, right = st.columns(2)
    values["age"] = left.number_input("Age", min_value=18, max_value=100, value=None, key=f"age-{case}")
    values["tenure_years"] = right.number_input(
        "Years of work", min_value=0.0, value=None, step=0.5, format="%.1f",
        help="With the present employer, in the business, or working abroad.", key=f"tenure_years-{case}")

    with st.expander("Optional details"):
        values["co_borrower_income"] = st.number_input(
            "Co-borrower gross monthly income (PHP)", min_value=0, value=0, step=5_000, key=f"co_borrower_income-{case}")
        values["monthly_debts"] = st.number_input(
            "Existing monthly debt payments (PHP)", min_value=0, value=0, step=1_000, key=f"monthly_debts-{case}")
        values["documents_on_hand"] = tuple(st.multiselect(
            "Documents on hand", list(documents), format_func=documents.get, key=f"documents_on_hand-{case}"))
        rate = st.number_input(
            "Interest rate (% per year)", min_value=0.0, max_value=30.0,
            value=DEFAULT_INTEREST_RATE, step=0.25, help="An assumption, not a bank's offer.", key=f"rate-{case}")
    return values, rate


FIELD_NAMES = {
    "first_choice_bank": "first-choice bank", "property_type": "property type",
    "loan_amount": "loan amount", "term_years": "loan term", "borrower_type": "borrower type",
    "age": "age", "tenure_years": "years of work or business",
    "monthly_income": "gross monthly income", "ofw_type": "OFW type",
}


def show_bank(title: str, review: BankReview, plan: EndorsementPlan | NextBanks) -> None:
    """One bank: result, explanation, points to act on, and sources."""
    comparisons = plan.comparisons.get(review.bank, []) if isinstance(plan, NextBanks) else []
    with st.container(border=True):
        color = "red" if review.eligibility.failed else "yellow" if review.eligibility.to_confirm else "green"
        count = review.documents.missing_count
        needed = "No documents needed" if not count else f"{count} document{'s' if count > 1 else ''} needed"
        st.markdown(f"**{title}: {review.bank}** &nbsp; :{color}-badge[{review.eligibility.status}] :blue-badge[{needed}]")
        explanation = plan.explanations.get(review.bank)
        if explanation:
            st.write(explanation.text)
        elif plan.overview is not None:
            st.caption("Explanation withheld: its sources or wording did not pass our checks.")
        points = [f"**{'Same blocker' if c.same_blocker else 'Compared with the decline'}:** {c.text}"
                  for c in comparisons]
        points += [f"**{c.name}:** {c.detail}" for c in review.eligibility.checks
                   if c.result == "fail" or c.confirm]
        points += [f"**Reminder:** {reminder}" for reminder in review.documents.reminders]
        if points:
            st.markdown("\n".join(f"- {point}" for point in points))
        with st.expander("Sources"):
            for card in explanation.sources if explanation else plan.cards[review.bank]:
                st.caption(card.citation)


def show_overview(overview: str | None) -> None:
    if overview is None:
        st.warning("The written explanation is unavailable right now. "
                   "The checks below do not depend on it and are complete.")
    else:
        st.info(overview)


def show_cards(cards: list[tuple[str, BankReview]], plan: EndorsementPlan | NextBanks, across: int) -> None:
    """Bank cards side by side, in rows, so they fill the width of the page."""
    for start in range(0, len(cards), across):
        for column, (title, review) in zip(st.columns(across), cards[start:start + across]):
            with column:
                show_bank(title, review, plan)


def show_other_banks(ranking: Ranking) -> None:
    """The banks we do not recommend, and why."""
    for review in ranking.worth_asking:
        st.warning(f"Not recommended, worth asking the bank: **{review.bank}**. "
                   f"{review.eligibility.failed[0].detail}")
    others = [f"{r.bank}: {' '.join(c.detail for c in r.eligibility.failed)}"
              for r in ranking.not_fitting]
    others += [f"{r.bank}: fits, but ranked lower." for r in ranking.also_fit]
    if others:
        with st.expander("Other banks checked"):
            for line in others:
                st.markdown(f"- {line}")


def show_checklist(checklist: list[tuple[str, list[str]]]) -> None:
    if checklist:
        st.table([{"Still needed": item, "For": ", ".join(banks)} for item, banks in checklist])
    else:
        st.success("The documents on hand cover the published lists for these banks.")


def show_steps(plan: EndorsementPlan | NextBanks | FollowUpResult) -> None:
    with st.expander("Steps taken"):
        st.table([
            {"Step": f"{n}. {s.name}", "Result": s.result, "Status": s.status, "Time (ms)": s.latency_ms}
            for n, s in enumerate(plan.steps, start=1)
        ])


def show_plan(plan: EndorsementPlan) -> None:
    show_overview(plan.overview)
    st.subheader("First-choice bank and recommended companion banks")
    count = len(plan.ranking.picks)
    if not count:
        st.warning("No other covered bank fits the published limits. "
                   "Please review the file with a senior officer.")
    elif count < 3:
        st.caption(f"Only {count} other covered bank(s) can be recommended.")
    cards = [("First choice", plan.first_choice)]
    cards += [(f"Companion {place}", review) for place, review in enumerate(plan.ranking.picks, start=1)]
    show_cards(cards, plan, across=2)
    show_other_banks(plan.ranking)

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Combined document checklist")
        show_checklist(plan.checklist)
    with right:
        st.subheader("Affordability")
        (st.success if plan.affordability.within_limit else st.warning)(plan.affordability.detail)
    show_steps(plan)


def show_next(plan: NextBanks) -> None:
    for line in plan.advice:
        st.warning(line)
    for bank in plan.at_risk:
        details = " ".join(c.text for c in plan.comparisons[bank] if c.same_blocker)
        st.warning(f"**{bank}** is still reviewing the file and has the same blocker. {details}")
    if not plan.ranking.picks:
        st.warning("No covered bank is left that fits the published limits. Wait for the pending "
                   "results, strengthen the file, or review it with a senior officer.")
    else:
        show_overview(plan.overview)
    picks = plan.ranking.picks
    if picks:
        show_cards([(f"{place}", r) for place, r in enumerate(picks, start=1)], plan, across=len(picks))
    show_other_banks(plan.ranking)
    if picks:
        st.markdown("**Checklist for the next banks**")
        show_checklist(plan.checklist)
    show_steps(plan)


def show_masked(kinds: tuple[str, ...]) -> None:
    if kinds:
        st.warning(f"Personal data was hidden before processing: {', '.join(kinds)}. "
                   "Please do not enter names or contact details.")


def suggest_next(memory: CaseMemory, log: StepLog | None = None) -> None:
    """Run the second turn and keep the result for this session."""
    state = st.session_state
    state.pop("next", None)
    with st.spinner("Checking the remaining banks..."):
        try:
            state["next"] = plan_next_banks(
                state["plan"].profile, memory, rows, rules, state["inputs"][1], log=log)
            state["next_for"] = (tuple(memory.endorsed), tuple(memory.declines))
        except StepError as step:
            st.error(f"The suggestion stopped at this step: {step}. Nothing was guessed. Please try again.")


def record_decline(memory: CaseMemory, bank: str, reason: str, asked_before: bool) -> None:
    """Read the reason. If it is vague, ask one follow-up question before saving."""
    state = st.session_state
    state.pop("masked", None)
    try:
        with st.spinner("Reading the reason..."):
            reading, log = interpret_reason(reason)
    except InputBlocked:
        st.error(BLOCKED_MESSAGE)
        return
    except (OpenAIError, ModelAnswerError):
        st.error("The reason could not be read, so nothing was saved. Try again, or tick "
                 "\"Reason not given\" to continue without it.")
        return
    except StepError:
        st.error("The reason could not be read, so nothing was saved. Please try again.")
        return
    state["masked"] = log.masked
    if reading.is_vague and not asked_before:
        question = reading.follow_up_question or "Which requirement was not met?"
        state["pending"] = {"bank": bank, "reason": mask_personal_data(reason)[0], "question": question}
        return
    state.pop("pending", None)  # the typed words are dropped here; only categories are kept
    categories = ("unclear",) if reading.is_vague else tuple(dict.fromkeys(reading.categories))
    memory.record(Decline(bank, categories))
    suggest_next(memory, log)


def show_declines(memory: CaseMemory, case: int) -> None:
    """The second turn: endorsed banks, the decline form and the next banks."""
    state = st.session_state
    covered = sorted({row.bank for row in rows})
    memory.endorsed = st.multiselect(
        "Endorsed so far", covered, key=f"endorsed-{case}",
        help="Banks that already have the file. Add or remove banks to match what you sent.")

    pending = state.get("pending")
    if pending:
        st.info(f"{pending['bank']}'s reason is not specific. Question for the bank: "
                f"**{pending['question']}**")
        answer = st.text_input("The bank's answer", max_chars=500, key=f"answer-{case}")
        send, skip = st.columns(2)
        if send.button("Send the answer"):
            if not answer.strip():
                st.warning("Please type the answer, or continue without it.")
            else:
                record_decline(memory, pending["bank"],
                               f"{pending['reason']}\nWhen asked for details: {answer}", True)
                if "pending" not in state:
                    st.rerun()
        if skip.button("Continue without an answer"):
            state.pop("pending")
            memory.record(Decline(pending["bank"], ("unclear",)))
            suggest_next(memory)
            st.rerun()
    else:
        # A form sends all its boxes together, on one click.
        with st.form(f"decline-{case}"):
            bank = st.selectbox("Declined by", covered + uncovered_banks(), index=None,
                                placeholder="Choose a bank")
            reason = st.text_area("Reason, in the bank's words", max_chars=500,
                                  help="Do not include names or contact details.")
            not_given = st.checkbox("Reason not given")
            sent = st.form_submit_button("Record the decline and suggest next banks", type="primary")
        if sent:
            if bank is None:
                st.warning("Please choose the bank that declined.")
            elif not_given:
                memory.record(Decline(bank, (NOT_GIVEN,)))
                suggest_next(memory)
            elif not reason.strip():
                st.warning("Please type the reason, or tick \"Reason not given\".")
            else:
                record_decline(memory, bank, reason.strip(), False)
                if "pending" in state:
                    st.rerun()

    show_masked(state.get("masked", ()))
    if memory.declines:
        st.caption("Remembered for this case: " + "; ".join(
            f"{d.bank} declined ({', '.join(d.categories)})" for d in memory.declines)
            + ". Use Reset before starting a new client.")
        now = (tuple(memory.endorsed), tuple(memory.declines))
        if "next" not in state or state["next_for"] != now:
            st.warning("The case has changed since the last suggestion.")
            if st.button("Update the next banks"):
                suggest_next(memory)
                st.rerun()
    if "next" in state:
        st.subheader("Next banks")
        show_next(state["next"])


def show_questions(memory: CaseMemory, case: int) -> None:
    """The follow-up box. Bank criteria questions work even before a plan is built."""
    state = st.session_state
    plan = state.get("plan")
    st.caption("Examples: Does BDO need a loan administrator for an OFW abroad? What if the term is 15 years?"
               + ("" if plan else " \"What if\" questions need a plan first."))
    with st.form(f"question-{case}", clear_on_submit=True):
        question = st.text_input("Your question", max_chars=300,
                                 help="Do not include names or contact details.")
        asked = st.form_submit_button("Ask")
    if asked and not question.strip():
        st.warning("Please type a question first.")
    elif asked:
        state.pop("answer", None)
        try:
            with st.spinner("Checking the sources..."):
                result = answer_question(
                    question.strip(), rows, rules, load_index, memory,
                    plan.profile if plan else None,
                    state["inputs"][1] if plan else DEFAULT_INTEREST_RATE)
        except (OpenAIError, ModelAnswerError, StepError):
            st.error("The question could not be answered right now. Nothing was guessed. Please try again.")
        else:
            if result.kind != "blocked":  # blocked text is never kept
                memory.remember_question(result.question, result.text)
            state["answer"] = result

    if "answer" in state:
        result = state["answer"]
        show_masked(result.masked)
        if result.question:
            st.markdown("**Question**")
            st.text(result.question)
        show = {"answered": st.info, "refused": st.error, "blocked": st.error}.get(result.kind, st.warning)
        show(result.text)
        if result.sources:
            with st.expander("Sources"):
                for card in result.sources:
                    st.caption(card.citation)
        show_steps(result)
    if len(memory.questions) > 1:
        with st.expander("Earlier questions remembered for this case"):
            for earlier_question, earlier_answer in memory.questions[:-1]:
                st.text(f"Question: {earlier_question}")
                st.caption(earlier_answer)


def reset_case() -> None:
    """Forget everything about this client and empty the form."""
    case = st.session_state.get("case", 0)
    st.session_state.clear()
    st.session_state["case"] = case + 1


start_tracing()
rows, rules = load_data()

st.title("LoanFit :orange[PH]")
st.caption("Compares a home purchase loan file with published criteria from 6 banks. Decision support "
           "only: banks decide on approval, and the client chooses the bank. Do not enter names or "
           "contact details. Not covered: Chinabank, CTBC Bank and UnionBank.")

case = st.session_state.setdefault("case", 0)
memory = st.session_state.setdefault("memory", CaseMemory())
with st.sidebar:
    st.subheader("Client file")
    values, rate = show_form(sorted({row.bank for row in rows}), rules["documents"], case)
    build_clicked = st.button("Build the endorsement plan", type="primary", width="stretch")
    st.button("Reset for a new client", on_click=reset_case, width="stretch")

plan_tab, decline_tab, question_tab = st.tabs(
    ["1. Endorsement plan", "2. After endorsement", "3. Follow-up questions"])

with plan_tab:
    if build_clicked:
        for old in ("plan", "next", "pending"):  # never leave an old result under a new error
            st.session_state.pop(old, None)
        missing = [FIELD_NAMES[name] for name, value in values.items() if value is None]
        if missing:
            st.warning(f"Please fill in: {', '.join(missing)}.")
        else:
            try:
                profile = BorrowerProfile(**values)
            except ValueError as problem:
                st.warning(str(problem))
            else:
                with st.spinner("Checking the banks and writing the explanation..."):
                    try:
                        plan = build_plan(profile, rows, rules, rate, memory=memory)
                    except StepError as step:
                        st.error(f"The plan stopped at this step: {step}. Nothing was guessed. "
                                 "Please try again, or check the bank pages directly.")
                    else:
                        st.session_state["plan"] = plan
                        st.session_state["inputs"] = (values, rate)
                        if not memory.declines:  # start from our suggestion; the officer can edit it
                            st.session_state[f"endorsed-{case}"] = [
                                plan.first_choice.bank, *(r.bank for r in plan.ranking.picks)]

    if "plan" in st.session_state:
        if st.session_state["inputs"] != (values, rate):
            st.warning("The form has changed. Build the plan again to update these results.")
        show_plan(st.session_state["plan"])
    elif not build_clicked:
        st.info("Fill in the client file on the left, then click \"Build the endorsement plan\". "
                "On a phone, open the form with the arrows at the top left.")

with decline_tab:
    if "plan" in st.session_state:
        show_declines(memory, case)
    else:
        st.info("Build the endorsement plan first. After a bank declines, record it here to get the next banks.")

with question_tab:
    show_questions(memory, case)
