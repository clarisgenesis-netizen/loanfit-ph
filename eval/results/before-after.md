# Before and after: two targeted fixes (2 January 2027)

Two causes were found in the traces of scenario S10 ("What if the term is 15 years?", asked after a question about BDO's loan administrator). Each was fixed and measured on its own.

| | Fix 1, commit `bc4b7d2` | Fix 2, commit `81f8697` |
| --- | --- | --- |
| Problem | The answer named the wrong limit: it said BDO publishes no limit for the term. BDO publishes 15 years for a condo; the limit it does not publish is the loan amount. | After a question about a bank's rules, the model sometimes searched the rules again instead of checking the saved borrower. Most answers also said "limits to confirm" without naming them. |
| Cause | `check_banks` sent "No published limit found" without the name of the limit. | The model was never told that a borrower was saved, or asked to name the limits. |
| Change | Each point now starts with the limit's name. | When a borrower is saved, the prompt says so, says which tools to use for a changed detail, and asks for every bank and every limit. |
| Evidence | `trace-s10-limit-name-missing-before`, `trace-s10-loan-amount-named-after` | `trace-s10-wrong-tool` |

Evidence files are in `/evidence`, and their names end with `-2027-01-02.png`.

## Results

| Measure | Baseline | After fix 1 | After fix 2 |
| --- | --- | --- | --- |
| No wrong limit in what-if answers | 6 of 7 | 7 of 7 | 7 of 7 |
| Every limit to confirm is named | 0 of 7 | 1 of 7 | **7 of 7** |
| S10 repeated 10 times: right tool | not run | 7 of 10 | **10 of 10** |
| S10 repeated 10 times: every limit named | not run | 0 of 10 | **9 of 10** |
| Tool selection in scenarios | 20 of 20 | 20 of 20 | 19 of 20 (S13) |
| Companion-bank match (target 80%) | 19 of 20 | 19 of 20 | 19 of 20 |
| Next-bank match | 19 of 20 | 19 of 20 | 19 of 20 |
| Required notes | 2 of 3 | 2 of 3 | 2 of 3 |
| Decline reason sorted | 18 of 18 | 18 of 18 | 18 of 18 |
| Designed failures handled | 5 of 5 | 5 of 5 | 5 of 5 |
| Golden set, outcome and tool | 25 of 26 each | 25 of 26 each | not rerun |
| RAGAS faithfulness | 0.923 | 0.913 | not rerun |
| RAGAS answer relevancy | 0.847 | 0.834 | not rerun |
| RAGAS context precision | 0.896 | 0.883 | not rerun |
| RAGAS context recall | 0.958 | 0.958 | not rerun |

## The S10 answer

- **Baseline (wrong):** "it found no published limit for the term, so confirm with BDO."
- **After fix 1 (correct, but only about BDO):** "it found no published loan-amount limit, which should be confirmed with BDO."
- **After fix 2 (correct and complete):** names the loan amount for BDO, tenure for BPI and EastWest, age at maturity, income and tenure for PSBank, and income for RCBC, and says that Security Bank fits its published limits.

- **On the public app, after fix 2:** the same two questions, asked in a private window, gave the right limits for all 6 banks (`deployed-app-what-if-after-fixes-2027-01-02.png`).

## How to read these results

- **The fixes reached what they were aimed at.** The ranking scores did not move, as expected, because Python ranks the banks and neither fix touches that code.
- **The RAGAS changes after fix 1 are normal variation.** The golden questions have no saved borrower, so neither fix changes what the model receives for them. For the same reason, they were not rerun after fix 2.
- **One new miss, S13.** The model used the right tool (`check_documents`) and also ran a search that was not needed. The answer matched the Python result for all 6 banks. It may be a side effect of fix 2 or normal variation; it was not adjusted further.

## Limitations

- Ten repeats of one case is a small sample. 10 of 10 does not prove that the wrong tool can never be chosen. Before the 10 repeats, one single run after fix 1 also used the wrong tool (`s10-trace-after`).
- Fix 2 has two parts, a tool rule and a reporting rule. They were measured together, with a separate measure for each.
- `check_limits.py` matches words and looks only at banks that fit. Reading the answers showed what it cannot see: in S19 the answer says that RCBC does not fit, but leaves out that RCBC's own sources conflict (65 or 70 years), so the officer could still ask. The plan screen flags this conflict for the saved borrower, but this follow-up answer did not.
- The wording still varies. The public app wrote "BDO has no published loan-amount limit to confirm". The limit is right, but the phrase could be misread as "nothing to confirm".
- S05, S06 and G24 still fail, as in the baseline.

## Repeat it

```
uv run python -m eval.run_eval scenarios --ids S10 --repeat 10 --label <label>
uv run python -m eval.run_eval scenarios --label <label>
uv run python -m eval.check_limits <label>
```
