# Prompt comparison: prompt-variants

| Measure | A: current prompt, 13 rules | B: shorter rules and one example | C: current rules, facts listed first |
| --- | --- | --- | --- |
| every bank explained with valid sources | 5 of 5 | 5 of 5 | 5 of 5 |
| needed confirmations mentioned | 5 of 5 | 5 of 5 | 5 of 5 |
| no needless confirmation | 4 of 5 | 5 of 5 | 5 of 5 |
| missing documents named | 5 of 5 | 5 of 5 | 3 of 5 |
| no internal wording | 5 of 5 | 5 of 5 | 5 of 5 |
| no number outside the facts | 5 of 5 | 5 of 5 | 5 of 5 |
| no broken wording rule | 5 of 5 | 5 of 5 | 5 of 5 |
| passed all checks | 4 of 5 | 5 of 5 | 3 of 5 |
| average words for a bank | 44 | 35 | 38 |
| average seconds | 3.4 | 3.0 | 3.2 |
| reviewer's first choice, labels hidden | 3 of 5 | 2 of 5 | 0 of 5 |

Problems found:

- C, P1, run 1: missing documents named (BPI: Certificate of employment with compensation (COE), BPI: Payslips, BPI: Income tax return (ITR), Security Bank: Any 1 of: Certificate of employment with compensation (COE); Income tax return (ITR), BDO: Payslips, BDO: Certificate of employment with compensation (COE), BDO: Income tax return (ITR), RCBC: Certificate of employment with compensation (COE), RCBC: Payslips, RCBC: Income tax return (ITR))
- C, S03, run 1: missing documents named (BPI: COE stating commissions received and any receivable, BPI: Bank statement showing commissions (period not stated))
- A, S17, run 1: no needless confirmation (RCBC)
