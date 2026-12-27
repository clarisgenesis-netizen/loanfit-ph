# LoanFit PH

A next-bank advisor for account officers at a Philippine home-loan brokerage.
When a client's first-choice bank declines a home loan application, the app
suggests up to 3 banks to try next, with cited and dated criteria.

It is decision support only. It does not approve or decline loans.

**Status:** in development (AIM PGC in Generative AI and Agentic AI capstone).

## Setup

1. Install [uv](https://docs.astral.sh/uv/).
2. Run `uv sync` to install Python 3.13 and the pinned packages.
3. Copy `.env.example` to `.env` and add your own keys.

## Data

Public bank criteria and synthetic borrower profiles only. No client data.