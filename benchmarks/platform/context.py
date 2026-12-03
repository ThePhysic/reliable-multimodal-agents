"""Compare current evidence, full history and a lossy compression using fixed labels."""

import argparse
import hashlib
import json
import statistics
from pathlib import Path
from p8.model.contracts import Decision
from p8.model.gateway import Gateway

MODEL = "Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf67be50417f59c2c2f167def9a775"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18680")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    corpus = Path(__file__).with_name("context.json")
    cases = json.loads(corpus.read_bytes())
    gateway = Gateway("transformers", args.url, MODEL)
    runs = []
    for case in cases:
        for label, context in (
            ("full", case["history"] + " Current evidence: " + case["current"]),
            ("current", case["current"]),
            ("historical_only", case["history"]),
        ):
            decision = Decision(
                objective=case["goal"],
                context=context,
                choices=[{"key": k, "description": d} for k, d in case["choices"]],
            )
            result = gateway.choose(decision)
            runs.append(
                {
                    "goal": case["goal"],
                    "context_strategy": label,
                    "expected": case["expected"],
                    "correct": result.choice == case["expected"],
                    **result.model_dump(),
                }
            )
    summary = {}
    for s in ("full", "current", "historical_only"):
        subset = [r for r in runs if r["context_strategy"] == s]
        summary[s] = {
            "cases": len(subset),
            "correct": sum(r["correct"] for r in subset),
            "input_tokens": sum(r["input_tokens"] for r in subset),
            "median_latency_ms": statistics.median(r["latency_ms"] for r in subset),
        }
    args.output.write_text(
        json.dumps(
            {
                "benchmark_sha256": hashlib.sha256(corpus.read_bytes()).hexdigest(),
                "model": MODEL,
                "summary": summary,
                "runs": runs,
            },
            indent=2,
        )
        + "\n"
    )
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
