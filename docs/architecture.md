# LoanFit PH: architecture (v1)

Status: design, 27 December 2026. This describes what will be built. It will be updated to match the app before submission.

## Diagram

```mermaid
flowchart TD
    U["Account officer<br/>borrower form and decline reason"] --> G1["1. Input guardrail<br/>mask personal data, block unsafe requests"]
    G1 --> L1["2. Interpret the decline reason"]
    G1 -->|blocked| R["Refuse and refer to a person"]
    L1 --> T1["3. Eligibility checker<br/>age, income, tenure, minimum loan"]
    L1 -->|vague or incomplete| Q["Ask a follow-up question"]
    T1 --> RAG["4. Retrieve bank criteria<br/>by bank and borrower type"]
    RAG --> T2["5. Affordability and document-gap checks"]
    T2 --> K["6. Rank up to 3 banks"]
    K --> L2["7. Explain each pick with sources"]
    L2 --> G2["8. Output guardrail<br/>citations present, no approval wording"]
    G2 --> UI["Results<br/>bank cards, steps taken, warnings"]
    D[("Criteria file<br/>6 banks, dated sources")] -.-> T1
    D -.-> RAG
    M[("Session memory<br/>cleared by Reset")] -.-> T1

    classDef llm fill:#fde7c8,stroke:#b26a00,color:#3d2500
    classDef code fill:#d9e8fb,stroke:#1f5fa8,color:#0b2a4d
    classDef data fill:#dff2e1,stroke:#2e7d32,color:#12351a
    classDef person fill:#f1f1f1,stroke:#666666,color:#222222
    class L1,L2 llm
    class G1,T1,T2,K,G2 code
    class D,M,RAG data
    class U,R,Q,UI person
```

**Colours:** orange is the LLM, blue is Python code, green is data and retrieval, grey is what the officer sees or does.

Solid lines show the order of steps. Dotted lines show stored data being read. After each result, the declined bank and reason are saved to session memory. Logfire records every step with its latency and errors, without personal data.

## Who does what

| Part | Done by | Why |
| --- | --- | --- |
| Age, income, tenure and minimum loan checks | Python | The answer must be exact and the same every time |
| Loan arithmetic and document comparison | Python | Language models can make arithmetic mistakes |
| Reading a free-text decline reason | LLM | Reasons are short, messy and worded differently each time |
| Finding the relevant criteria | RAG | Answers must come from dated sources, not from the model's memory |
| Ranking | Python | The order can be tested and explained |
| Explaining each pick | LLM | Turns checks and sources into clear language |
| Final decision | Account officer and client | The app is decision support only |

## Two paths

1. **Decline case.** Python runs steps 1 to 8 in a fixed order, so every step can be shown in the UI and in the traces.
2. **Follow-up chat.** For questions such as "what if the term is 15 years?", the LLM chooses which tool to call. Tool-selection accuracy is measured on this path. The same guardrails apply.

## Ranking rules

1. Leave out banks that already have the file or have declined, and banks where a published limit rules the borrower out.
2. After a decline on a published limit, put banks with the same or a stricter limit last, with a label.
3. Then sort by: fewest limits to confirm, fewest documents still needed, most years below the age limit, alphabetical.
4. If a bank fails only because its official sources conflict, do not rank it; list it as worth asking the bank.

## Memory

| Rule | Setting |
| --- | --- |
| Stored | The current form and results, the banks that have the file, each declined bank with the category of its reason, and the last 3 follow-up questions with their answers |
| Kept for | The current browser session only |
| Cleared by | The Reset button, or when the session ends |
| Never stored | Names, contact details, ID numbers, account numbers. The bank's words are kept only while a follow-up question is open |
| Benefit | A later answer leaves out banks already used and ranks banks with the same blocker last |

## When something goes wrong

| Situation | What the app does |
| --- | --- |
| Missing fields | Asks for them |
| Vague reason | Asks one follow-up question |
| Reason not given | Compares the profile with published criteria and says the cause is unknown |
| Credit finding | Lists banks that fit the other criteria, warns that no published rule covers credit findings, and asks the officer to clarify first |
| No source found | Says it does not know |
| Tool or model error | Reports it and does not guess |
| No matching bank | Says so and suggests escalation |
| Approval guarantee, legal or tax advice | Refuses and refers to a person |

## Components

| Layer | Choice |
| --- | --- |
| Interface | Streamlit |
| Model | OpenAI gpt-6-luna, reasoning effort none |
| Embeddings | OpenAI text-embedding-3-small |
| Vector store | Chroma |
| Orchestration | Plain Python with the OpenAI SDK |
| Tracing | Pydantic Logfire |
| Evaluation | RAGAS and scripted scenarios |
| Hosting | Streamlit Community Cloud |

The reasons are in [decisions.md](decisions.md).
