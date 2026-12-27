# LoanFit PH: design decision log

Each entry records what was chosen, what else was considered, and why. Add a new entry when a decision changes; do not delete old ones.

| No. | Date | Decision | Alternatives | Why | Trade-off |
| --- | --- | --- | --- | --- | --- |
| 1 | 2026-12-20 | Scope: home purchase loans, 3 borrower types, 6 banks with public criteria | All loan types; more banks | Small enough to build and evaluate well; every criterion can be traced to a source | Other banks are shown as "not covered" |
| 2 | 2026-12-20 | Public criteria and synthetic profiles only | Real applications | Protects client privacy and company data | Published criteria may differ from actual practice |
| 3 | 2026-12-20 | Hard limits, arithmetic and ranking run in Python | Let the LLM do everything | Exact, repeatable and testable | More code to write |
| 4 | 2026-12-20 | Streamlit for the interface, hosted on Streamlit Community Cloud | Hugging Face Spaces with Docker | All Python, free, deploys from GitHub | Less control over the server; Spaces is the fallback |
| 5 | 2026-12-20 | Chroma as the vector store | Qdrant | Runs inside the app with no separate server; the criteria set is small | Less suited to large collections |
| 6 | 2026-12-20 | Pydantic Logfire for tracing | LangSmith | LangSmith returns 403 errors on this account | None significant at this size |
| 7 | 2026-12-27 | Model changed from gpt-4o-mini to gpt-6-luna | gpt-4.1-mini | OpenAI removes gpt-4o-mini and gpt-4.1-mini from its API on 2027-01-14, before grading, and names gpt-6-luna as the replacement ([source](https://developers.openai.com/api/docs/deprecations)) | Newer model, so evaluation tools need a small compatibility test first |
| 8 | 2026-12-27 | Reasoning effort set to none at first | Medium (the default) | Faster and cheaper, because reasoning is billed as output | May be raised if evaluation shows weak answers |
| 9 | 2026-12-27 | Plain Python with the OpenAI SDK, no agent framework | LangGraph | The main flow is a fixed sequence, so each step is one function that can be read, logged and tested. Planning, tools and memory are still provided | Would need rework if the flow gained many branches |
| 10 | 2026-12-27 | When undated official sources conflict, use the stricter limit and show a warning | Use the more generous limit; hide the conflict | A wrong generous limit can cause another decline; the warning lets the officer check | A few eligible borrowers may be flagged for checking |
| 11 | 2026-12-27 | Banks with unpublished limits rank below confirmed matches | Exclude them; treat them as a match | The app must not claim more than the sources say | Known limitation: a suitable bank may appear lower only because its limits are not public. The label tells the officer to confirm with the bank |
| 12 | 2026-12-27 | "Reason not given" is an accepted input | Require a reason | Two of the covered banks state in their application forms that they need not disclose the reason | Suggestions are less targeted |
| 13 | 2026-12-27 | For credit findings, still list banks that fit the other criteria, with a warning | Hold back all suggestions | No covered bank publishes a credit rule in the sources used; the officer still gets useful information | The officer must clarify the finding before applying again |
