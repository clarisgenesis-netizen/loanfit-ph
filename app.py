"""LoanFit PH: the account officer's screen. All decisions are made in loanfit/."""
import logging

import streamlit as st

from config import DEFAULT_INTEREST_RATE
from loanfit.criteria import load_criteria
from loanfit.documents import load_rules
from loanfit.planner import EndorsementPlan, StepError, build_plan
from loanfit.profile import BORROWER_TYPES, OFW_TYPES, PROPERTY_TYPES, BorrowerProfile
from loanfit.ranking import BankReview

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)

st.set_page_config(page_title="LoanFit PH", layout="wide")


@st.cache_data
def load_data():
    """Read the data files once, not on every click."""
    return load_criteria(), load_rules()


def show_form(banks: list[str], documents: dict[str, str]) -> tuple[dict, float]:
    """Draw the inputs. An empty box returns None, so we can tell it apart from zero."""
    values = {}
    left, right = st.columns(2)
    with left:
        st.subheader("Loan")
        values["first_choice_bank"] = st.selectbox(
            "Client's first-choice bank", banks, index=None, placeholder="Choose a bank")
        values["property_type"] = st.selectbox(
            "Property type", PROPERTY_TYPES, index=None, placeholder="Choose a type")
        values["loan_amount"] = st.number_input(
            "Loan amount (PHP)", min_value=0, value=None, step=100_000)
        values["term_years"] = st.number_input(
            "Loan term (years)", min_value=1, max_value=30, value=None)
    with right:
        st.subheader("Borrower")
        values["borrower_type"] = st.selectbox(
            "Borrower type", BORROWER_TYPES, index=None, placeholder="Choose a type")
        values["age"] = st.number_input("Age (whole years)", min_value=18, max_value=100, value=None)
        values["tenure_years"] = st.number_input(
            "Years of work or business", min_value=0.0, value=None, step=0.5, format="%.1f",
            help="With the present employer, in the business, or working abroad.")
        values["monthly_income"] = st.number_input(
            "Gross monthly income (PHP)", min_value=0, value=None, step=5_000)
        # These appear only when they matter for the borrower type.
        if values["borrower_type"] == "OFW":
            values["ofw_type"] = st.selectbox(
                "OFW type", OFW_TYPES, index=None, placeholder="Choose a type")
        if values["borrower_type"] == "Locally employed":
            values["earns_commission"] = st.checkbox("Earns commission")
        if values["borrower_type"] in ("Locally employed", "Self-employed"):
            values["licensed_broker"] = st.checkbox("Licensed real estate or insurance broker")

    with st.expander("Optional details"):
        values["co_borrower_income"] = st.number_input(
            "Co-borrower gross monthly income (PHP)", min_value=0, value=0, step=5_000)
        values["monthly_debts"] = st.number_input(
            "Existing monthly debt payments (PHP)", min_value=0, value=0, step=1_000)
        values["documents_on_hand"] = tuple(st.multiselect(
            "Documents on hand", list(documents), format_func=documents.get))
        rate = st.number_input(
            "Interest rate (% per year)", min_value=0.0, max_value=30.0,
            value=DEFAULT_INTEREST_RATE, step=0.25, help="An assumption, not a bank's offer.")
    return values, rate


FIELD_NAMES = {
    "first_choice_bank": "first-choice bank", "property_type": "property type",
    "loan_amount": "loan amount", "term_years": "loan term", "borrower_type": "borrower type",
    "age": "age", "tenure_years": "years of work or business",
    "monthly_income": "gross monthly income", "ofw_type": "OFW type",
}


def show_bank(title: str, review: BankReview, plan: EndorsementPlan) -> None:
    """One bank: result, explanation, points to act on, and sources."""
    with st.container(border=True):
        st.markdown(f"**{title}: {review.bank}**")
        show_status = st.error if review.eligibility.failed else (
            st.warning if review.eligibility.to_confirm else st.success)
        show_status(review.eligibility.status)
        explanation = plan.explanations.get(review.bank)
        if explanation:
            st.write(explanation.text)
        elif plan.overview is not None:
            st.caption("Explanation withheld: its sources could not be verified.")
        for check in review.eligibility.checks:
            if check.result == "fail" or check.confirm:
                st.markdown(f"- **{check.name}:** {check.detail}")
        for reminder in review.documents.reminders:
            st.markdown(f"- **Reminder:** {reminder}")
        st.caption(f"Documents still needed: {review.documents.missing_count}")
        with st.expander("Sources"):
            for card in explanation.sources if explanation else plan.cards[review.bank]:
                st.caption(card.citation)


def show_plan(plan: EndorsementPlan) -> None:
    if plan.overview is None:
        st.warning("The written explanation is unavailable right now. "
                   "The checks below do not depend on it and are complete.")
    else:
        st.info(plan.overview)

    st.subheader("First-choice bank")
    show_bank("Pre-check", plan.first_choice, plan)

    st.subheader("Recommended companion banks")
    picks = plan.ranking.picks
    if not picks:
        st.warning("No other covered bank fits the published limits. "
                   "Please review the file with a senior officer.")
    elif len(picks) < 3:
        st.caption(f"Only {len(picks)} other covered bank(s) fit the published limits.")
    if picks:
        for place, (column, review) in enumerate(zip(st.columns(len(picks)), picks), start=1):
            with column:
                show_bank(f"{place}", review, plan)

    for review in plan.ranking.worth_asking:
        st.warning(f"Not recommended, worth asking the bank: **{review.bank}**. "
                   f"{review.eligibility.failed[0].detail}")
    others = [f"{r.bank}: {' '.join(c.detail for c in r.eligibility.failed)}"
              for r in plan.ranking.not_fitting]
    others += [f"{r.bank}: fits, but ranked lower." for r in plan.ranking.also_fit]
    if others:
        with st.expander("Other banks checked"):
            for line in others:
                st.markdown(f"- {line}")

    st.subheader("Combined document checklist")
    if plan.checklist:
        st.table([{"Still needed": item, "For": ", ".join(banks)} for item, banks in plan.checklist])
    else:
        st.success("The documents on hand cover the published lists for these banks.")

    st.subheader("Affordability")
    (st.success if plan.affordability.within_limit else st.warning)(plan.affordability.detail)

    with st.expander("Steps taken"):
        st.table([
            {"Step": f"{n}. {s.name}", "Result": s.result, "Status": s.status, "Time (ms)": s.latency_ms}
            for n, s in enumerate(plan.steps, start=1)
        ])


rows, rules = load_data()

st.title("LoanFit PH")
st.caption("Compares a home purchase loan file with published criteria from 6 banks. Decision support "
           "only: banks decide on approval, and the client chooses the bank. Do not enter names or "
           "contact details. Not covered: Chinabank, CTBC Bank and UnionBank.")

values, rate = show_form(sorted({row.bank for row in rows}), rules["documents"])

if st.button("Build the endorsement plan", type="primary"):
    st.session_state.pop("plan", None)  # never leave an old result under a new error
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
                    st.session_state["plan"] = build_plan(profile, rows, rules, rate)
                    st.session_state["inputs"] = (values, rate)
                except StepError as step:
                    st.error(f"The plan stopped at this step: {step}. Nothing was guessed. "
                             "Please try again, or check the bank pages directly.")

if "plan" in st.session_state:
    st.divider()
    if st.session_state["inputs"] != (values, rate):
        st.warning("The form has changed. Build the plan again to update these results.")
    show_plan(st.session_state["plan"])
