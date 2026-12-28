# Data

| File | What it holds |
| --- | --- |
| `bank_criteria.csv` | Home purchase loan criteria for 6 partner banks, one row per bank and borrower type (18 rows) |
| `banks_not_covered.csv` | Accredited banks with no published criteria; the app labels them "not covered" and never assesses them |

**Source:** each bank's official public web pages and PDFs, listed in the `Source URL` column, with the retrieval date in `Retrieved on`.
**Exported:** 2026-12-28, from the working criteria sheet.
**Status values:** Verified (checked on the live page), To verify, Not published, Conflict (official sources disagree; the latest dated source is used).

**How to update:** edit the working sheet, download each tab again as CSV, replace the files here, and commit. Do not edit these files in Excel, which can change the encoding and the formats.

**Known limitation:** the Security Bank eligibility box was not rechecked on the live page on 27 and 28 Dec 2026 because the site was under maintenance (row 7 stays "To verify").

No borrower or employer data is stored here. Test profiles are synthetic and live in `/eval`.