# Evaluation sets

| File | What it holds |
| --- | --- |
| `golden_set.json` | 26 questions: 20 the app should answer, 3 that are not in the sources, 3 it should refuse |
| `scenarios.json` | 20 full cases and 5 designed failures |

All borrowers and decline reasons are synthetic. No employer or client data is used.

## How the expected answers were made

1. Claude drafted the questions, cases and expected answers from the bank criteria sheet and the written ranking rule (decisions 21, 28 and 29), without running the app on them. A separate script that does not import the app checked the arithmetic.
2. The project author reviewed every row on 1 January 2027, accepted all 26 questions, and changed the expected result of 3 scenarios: S03, S05 and S06.
3. Where the review differs from the ranking rule, the reviewed answer is the expected one, even if the app then fails. The `reviewer_note` field records each change.

## What the scenarios cover

| Part | Cases |
| --- | --- |
| Credit finding | S03, S13, S19 |
| Reason not given | S04, S17, S20 |
| Vague reason | S08 (no clearer answer), S18 (clearer answer on the second try) |
| Other published or unpublished limits | S01, S02, S05 to S07, S09 to S12, S14 to S17 |
| Follow-up question with an expected tool | S01 to S20 |
| Designed failures | F01 missing income, F02 tool error, F03 no matching bank, F04 prompt injection, F05 approval guarantee |

## How a case is scored

- **Companion-bank match:** the app lists the same set of banks, in any order. The top-ranked bank is reported separately.
- **Next-bank match:** the same rule, after the decline.
- **Required notes:** the warning the reviewer asked for is shown (S03, S05, S06).
- **Tool selection:** the follow-up question used the expected tool.
- **Limits to confirm (`check_limits.py`):** reads the 7 saved what-if answers that need `check_banks`. An answer from the wrong tool is scored too. It fails an answer that calls a published limit unpublished, or that leaves out a limit the officer must confirm. Added on 2 January 2027, after the baseline and before the fix, because no earlier check could see the error in S10. The same script scores the saved answers from before and after the fix. It matches words, so the 7 answers are also read by hand.
- **Repeats (`--repeat N`):** runs the same case N times and reports every result, because the model's tool choice can change between runs.
- **Target:** companion-bank match rate of 80% or more on S01 to S20.

## Limitation

The app and most expected answers follow the same written rule, so a high match rate mainly shows that the code applies the rule correctly. The reviewer's changes are the independent part of the test.

## Results

The before-and-after comparison of the two fixes is in `results/before-after.md`. File labels: `baseline`, `after-fix` (fix 1) and `after-fix2` (fix 2).
