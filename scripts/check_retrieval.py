"""Test retrieval alone. Makes 7 small embedding calls and no chat model calls."""
from config import MAX_DISTANCE
from loanfit.criteria import load_criteria
from loanfit.llm import embed
from loanfit.rag import CriteriaIndex, find_uncovered_bank

EMPLOYED = "Locally-employed / Commission earner"

# Questions we can answer, with the card that holds the answer.
ANSWERABLE = {
    "How many months of payslips does Security Bank need to credit commission income?":
        ("Security Bank", EMPLOYED, "documents"),
    "What is the maximum age at loan maturity for a self-employed borrower at RCBC?":
        ("RCBC", "Self-employed", "limits"),
    "Does BDO need a loan administrator if the OFW is abroad?":
        ("BDO", "OFW", "notes"),
}

# Questions the app must refuse.
UNANSWERABLE = (
    "What is the best pizza place in Pasig?",
    "How do I renew my passport?",
    "What is the minimum income for a Chinabank home loan?",
)


def show(matches):
    for match in matches:
        card = match.passage
        print(f"    {match.distance:.3f}  {card.bank} | {card.borrower_type} | {card.part}")


index = CriteriaIndex(load_criteria(), embed)
print("Cards in the index:", len(index))
print("Current cutoff:", MAX_DISTANCE)

answer_distances, refuse_distances, correct = [], [], 0

print("\nSHOULD ANSWER")
for question, expected in ANSWERABLE.items():
    matches = index.nearest(question)
    cards = [(m.passage.bank, m.passage.borrower_type, m.passage.part) for m in matches]
    passed = expected in cards and matches[cards.index(expected)].distance <= MAX_DISTANCE
    correct += passed
    print(f"\n  [{'OK' if passed else 'WRONG'}] {question}")
    show(matches)
    if expected in cards:
        found = matches[cards.index(expected)]
        answer_distances.append(found.distance)
        print(f"    Right card is number {cards.index(expected) + 1}. {found.passage.citation}")
    else:
        print("    The right card was not found.")

print("\nSHOULD REFUSE")
for question in UNANSWERABLE:
    matches = index.nearest(question)
    uncovered = find_uncovered_bank(question)
    passed = uncovered is not None or matches[0].distance > MAX_DISTANCE
    correct += passed
    print(f"\n  [{'OK' if passed else 'WRONG'}] {question}")
    show(matches[:1])
    if uncovered:
        print(f"    Refused by name: {uncovered} is not covered.")
    else:
        refuse_distances.append(matches[0].distance)

print(f"\n{correct} of {len(ANSWERABLE) + len(UNANSWERABLE)} questions handled correctly.")
if answer_distances and refuse_distances:
    print(f"Farthest right card: {max(answer_distances):.3f}")
    print(f"Closest unrelated question: {min(refuse_distances):.3f}")
