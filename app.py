"""LoanFit PH: thin version. A question goes to the model and the answer shows."""
import logging

import streamlit as st
from openai import OpenAIError

from loanfit.llm import ask

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)

st.set_page_config(page_title="LoanFit PH")
st.title("LoanFit PH")
st.caption("Thin version: a question goes to the model and the answer shows.")

question = st.text_area("Your question", placeholder="Type a question for the model")

if st.button("Ask"):
    if not question.strip():
        st.warning("Please type a question first.")
    else:
        with st.spinner("Asking the model..."):
            try:
                answer = ask(question.strip())
            except OpenAIError:
                st.error("The model could not be reached. Please try again in a moment.")
            else:
                st.write(answer)