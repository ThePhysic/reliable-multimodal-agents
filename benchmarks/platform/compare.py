"""Run matched workloads against durable workers and configured inference backends."""

import argparse
import hashlib
import json
import os
import statistics
import time
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from p8 import embodied, science
from p8.model import Gateway, register_tools
from p8.runtime import Registry, Runtime


def run(args):
    path = Path(__file__).with_name("tasks.json")
    tasks = json.loads(path.read_bytes())
    results = []
    for backend, mode in [("lexical", "deterministic")] + [
        (b, m) for b in args.backends for m in ("single", "multi")
    ]:
        gateway = Gateway(backend, args.url, args.model)
        registry = Registry()
        register_tools(registry, gateway)
        science.register_tools(registry)
        embodied.register_tools(registry)
        engine = Runtime(os.environ["P8_TEST_DSN"], registry, pool_size=8)
        engine.initialize()
        for repetition in range(args.repetitions):
            for task in tasks:
                ws = "benchmark-" + uuid4().hex
                domain = embodied if task["kind"] == "inspection" else science
                plan = domain.build_plan(task["kind"], task["objective"], task["parameters"], mode)
                start = time.perf_counter()
                tid = engine.submit(
                    ws, task["objective"], plan, {s.tool for s in plan.steps}, max_steps=64
                )
                for _ in range(64):
                    if not engine.work_once("benchmark", workspace=ws):
                        break
                elapsed = time.perf_counter() - start
                row = engine.get(ws, tid)
                calls = [o for o in row["operations"] if o["tool"] == "model.choose"]
                decisions = [op["output"] for op in calls if op["output"]]
                last = next(op for op in row["operations"] if op["step_id"] == plan.steps[-1].id)
                results.append(
                    {
                        "case": task["id"],
                        "mode": mode,
                        "backend": backend,
                        "attempt": repetition + 1,
                        "task_id": tid,
                        "status": row["status"],
                        "verified": row["status"] == "completed" and (last["output"] or {}).get("verified") is True,
                        "elapsed_seconds": round(elapsed, 4),
                        "model_decisions": decisions,
                        "decision_attempts": sum(op["attempts"] for op in calls),
                        "attempted_tool_calls": sum(o["attempts"] for o in row["operations"]),
                        "failures": [
                            {"step": o["step_id"], "error": o["error"]}
                            for o in row["operations"]
                            if o["error"]
                        ],
                    }
                )
        engine.close()

    def group(backend, mode):
        g = [r for r in results if r["backend"] == backend and r["mode"] == mode]
        decisions = [d for r in g for d in r["model_decisions"]]
        unmetered = sum(d["input_tokens"] is None and d["backend"] != "lexical" for d in decisions)
        attempts = sum(r["decision_attempts"] for r in g)
        known_tokens = sum(d["input_tokens"] or 0 for d in decisions)
        return {
            "mode": mode,
            "backend": backend,
            "tasks": len(g),
            "verified": sum(r["verified"] for r in g),
            "median_seconds": round(statistics.median(r["elapsed_seconds"] for r in g), 4),
            "tool_calls": sum(r["attempted_tool_calls"] for r in g),
            "model_calls": attempts,
            "completed_decisions": len(decisions),
            "input_tokens": known_tokens if unmetered == 0 and attempts == len(decisions) else None,
            "known_input_tokens": known_tokens,
            "unmetered_completed_decisions": unmetered,
        }

    report = {
        "task_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "model_revision": args.model,
        "packages": {p: version(p) for p in ["psycopg", "pydantic", "numpy", "scipy"]},
        "conditions": "Sequential requests against a resident model. Each run creates a fresh durable task and workspace. Backend groups run in configured order. Times include SQL, tools and verification.",
        "summary": [group(b, m) for b, m in sorted({(r["backend"], r["mode"]) for r in results})],
        "runs": results,
    }
    print(json.dumps(report["summary"], indent=2))
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18680")
    parser.add_argument(
        "--model", default="Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf67be50417f59c2c2f167def9a775"
    )
    parser.add_argument("--backends", nargs="+", default=["lexical", "transformers", "routed"])
    parser.add_argument("--repetitions", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args())
