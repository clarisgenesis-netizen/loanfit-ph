"""Score saved golden-set answers with RAGAS. Run eval.run_eval first.

    uv run python -m eval.ragas_score baseline --limit 1

Only answered questions are scored: a refusal has no retrieved context to judge.
Each question needs roughly 10 to 15 model calls.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
from statistics import mean

from dotenv import load_dotenv
from openai import AsyncOpenAI

os.environ["RAGAS_DO_NOT_TRACK"] = "true"  # RAGAS sends usage statistics by default; switched off before import

from ragas.embeddings.base import embedding_factory  # noqa: E402
from ragas.llms import llm_factory  # noqa: E402
from ragas.metrics.collections import (  # noqa: E402
    AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness,
)

from config import EMBEDDING_MODEL, MODEL_NAME  # noqa: E402

FOLDER = Path(__file__).parent / "results"


async def score(row: dict, metrics: dict) -> dict:
    """Run the four metrics one at a time. A failed metric is recorded, not hidden."""
    q, a, c, ref = row["question"], row["answer"], row["contexts"], row["reference_answer"]
    inputs = {
        "faithfulness": dict(user_input=q, response=a, retrieved_contexts=c),
        "answer_relevancy": dict(user_input=q, response=a),
        "context_precision": dict(user_input=q, reference=ref, retrieved_contexts=c),
        "context_recall": dict(user_input=q, retrieved_contexts=c, reference=ref),
    }
    scores = {}
    for name, metric in metrics.items():
        try:
            scores[name] = round(float((await metric.ascore(**inputs[name])).value), 3)
        except Exception as error:
            scores[name] = None
            print(f"  {row['id']} {name}: {type(error).__name__}: {str(error)[:300]}")
    return {"id": row["id"], **scores}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    load_dotenv()

    saved = json.loads((FOLDER / f"{args.label}-golden.json").read_text(encoding="utf-8"))
    ready = [r for r in saved if r.get("kind") == "answered" and r["contexts"]][:args.limit]
    client = AsyncOpenAI()
    judge = llm_factory(MODEL_NAME, client=client, max_tokens=4096)
    embeddings = embedding_factory("openai", model=EMBEDDING_MODEL, client=client)
    metrics = {
        "faithfulness": Faithfulness(llm=judge),
        "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=embeddings),
        "context_precision": ContextPrecision(llm=judge),
        "context_recall": ContextRecall(llm=judge),
    }
    results = []
    for row in ready:
        results.append(await score(row, metrics))
        print(results[-1])

    lines = ["| Metric | Average | Scored |", "| --- | --- | --- |"]
    for name in metrics:
        values = [r[name] for r in results if r[name] is not None]
        lines.append(f"| {name.replace('_', ' ')} | {f'{mean(values):.3f}' if values else 'none'} | {len(values)} of {len(results)} |")
    table = "\n".join(lines)
    (FOLDER / f"{args.label}-ragas.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (FOLDER / f"{args.label}-ragas.md").write_text(f"# {args.label}: RAGAS\n\n{table}\n", encoding="utf-8")
    print(f"\n{table}")


if __name__ == "__main__":
    asyncio.run(main())
