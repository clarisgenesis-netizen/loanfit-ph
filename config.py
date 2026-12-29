"""Central settings for LoanFit PH. Change the model here, nowhere else."""

MODEL_NAME = "gpt-6-luna"

# "none" skips hidden reasoning: faster, cheaper, and enough for this check.
REASONING_EFFORT = "none"

# Affordability assumptions. These are ours, not any bank's policy.
DEFAULT_INTEREST_RATE = 8.0  # percent per year; the officer can change it in the form
MAX_DEBT_RATIO = 0.35        # loan payment plus existing debts, as a share of gross income
