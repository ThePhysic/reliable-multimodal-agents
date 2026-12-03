"""Evaluate the frozen scientific collection. Run from the project root with -m."""

import argparse
import json
from copy import deepcopy
from math import log2
from pathlib import Path
from statistics import mean
from time import perf_counter_ns

from p8.science.evidence import make_claim, retrieve, verify_claim
from p8.science.sources import load_corpus

HERE = Path(__file__).parent


def run():
    labels = json.loads((HERE / "judgments.json").read_text())
    corpus = load_corpus()
    if corpus["version"] != labels["corpus"]:
        raise ValueError("Frozen judgments require the original corpus")
    k = labels["k"]
    methods = {}
    for method in ("keyword", "concept", "hybrid"):
        rows = []
        for question, relevant in labels["queries"]:
            t = perf_counter_ns()
            docs = retrieve(question, method, k)["documents"]
            elapsed = (perf_counter_ns() - t) / 1e6
            retrieved = [d["id"] for d in docs]
            flags = [doc in relevant for doc in retrieved]
            hits = sum(flags)
            ideal = sum(1 / log2(i + 2) for i in range(min(len(relevant), k)))
            rows.append(
                {
                    "question": question,
                    "relevant": relevant,
                    "retrieved": retrieved,
                    "latency_ms": round(elapsed, 3),
                    "precision": hits / k,
                    "recall": hits / len(relevant) if relevant else None,
                    "mrr": 1 / (flags.index(True) + 1) if any(flags) else 0,
                    "ndcg": sum(int(f) / log2(i + 2) for i, f in enumerate(flags)) / ideal
                    if ideal
                    else None,
                }
            )
        positive = [r for r in rows if r["relevant"]]
        negative = [r for r in rows if not r["relevant"]]
        means = {
            metric: round(mean(r[metric] for r in positive), 4)
            for metric in ("precision", "recall", "mrr", "ndcg")
        }
        methods[method] = {
            **means,
            "correct_abstentions": sum(not r["retrieved"] for r in negative),
            "negative_questions": len(negative),
            "rows": rows,
        }
    docs = corpus["documents"]
    citations = []
    for doc in docs:
        good = make_claim(doc)
        for mutation in (
            "original",
            "quantity",
            "wrong_source",
            "unsupported_text",
            "passage",
            "population",
        ):
            claim = deepcopy(good)
            if mutation == "quantity":
                claim["quantities"]["value"] += 0.2
            elif mutation == "wrong_source":
                claim["document_id"] = next(d["id"] for d in docs if d["id"] != doc["id"])
            elif mutation == "unsupported_text":
                claim["text"] += " This proves a benefit in every population."
            elif mutation == "passage":
                claim["passage"] += " extra"
            elif mutation == "population":
                claim["population"] = "Children"
            actual = verify_claim(claim, docs)["verified"]
            citations.append(
                {
                    "document": doc["id"],
                    "case": mutation,
                    "accepted": actual,
                    "expected": mutation == "original",
                }
            )
    return {
        "schema": 1,
        "corpus": corpus["version"],
        "k": k,
        "retrieval": methods,
        "citation_cases": citations,
        "citation_correct": sum(c["accepted"] == c["expected"] for c in citations),
        "citation_total": len(citations),
    }


if __name__ == "__main__":
    cmd = argparse.ArgumentParser()
    cmd.add_argument("--output", type=Path)
    path = cmd.parse_args().output
    result = json.dumps(run(), indent=2) + "\n"
    if path:
        path.write_text(result, encoding="utf8")
    else:
        print(result)
