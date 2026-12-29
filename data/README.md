# Data

| File | What it holds |
| --- | --- |
| `bank_criteria.csv` | Home purchase loan criteria for 6 partner banks, one row per bank and borrower type (18 rows) |
| `banks_not_covered.csv` | Accredited banks with no published criteria; the app labels them "not covered" and never assesses them |

**Source:** each bank's official public web pages and PDFs, listed in the `Source URL` column, with the retrieval date in `Retrieved on`. Sources for tenure in years, income basis, minimum loan and maximum term are in `Limits source and notes`.
**Exported:** 2026-12-29, from the working criteria sheet.
**Status values:** Verified (checked on the live page), To verify, Not published, Conflict (official sources disagree; the latest dated source is used, or the stricter value if none is dated).

**How to update:** edit the working sheet, download each tab again as CSV, replace the files here, and commit. Do not edit these files in Excel, which can change the encoding and the formats.

**Known limitations:**

- Security Bank's own pages disagree on income: the requirements page says one borrower must earn PHP 50,000, while other pages say joint income. The stricter rule is used.
- RCBC's website and application form disagree on the employed age limit (65 or 70). Neither is dated, so the stricter 65 is used.
- BDO's page shows both 20 and 25 years as the maximum term. The stricter 20 is used.
- PSBank publishes no age, income or tenure limit, so the app reports these as "not published", never as a pass or a fail.
- A signed BIR Form 2316 is accepted as the ITR for locally employed borrowers who qualify for substituted filing. This is general practice; only PSBank names the form, so the app reminds the officer to confirm with the bank.

No borrower or employer data is stored here. Test profiles are synthetic and live in `/eval`.