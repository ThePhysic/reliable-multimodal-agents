"""Run actual registered capabilities on a matched frozen workload, excluding DB scheduling."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

from p8 import embodied, model
from p8.runtime import Registry
from p8.runtime.contracts import resolve, validate_model


def evaluate(cases, mode, gateway):
    registry = Registry()
    model.register_tools(registry, gateway)
    embodied.register_tools(registry)
    runs = []
    for case in cases:
        parameters = {k: case[k] for k in ("scenario", "target", "locations")}
        plan = embodied.build_plan("inspection", "Inspect", parameters, mode)
        registry.validate(plan, registry.tools.keys())
        outputs, calls = {}, []
        start = time.perf_counter()
        for step in plan.steps:
            tool = registry.tools[step.tool]
            request = validate_model(tool.input_model, resolve(step.arguments, outputs))
            result = tool.function(SimpleNamespace(check_active=lambda: None), request)
            outputs[step.id] = validate_model(tool.output_model, result).model_dump()
            if step.tool == "model.choose":
                calls.append({"actor": step.actor, **outputs[step.id]})
        outcome = outputs["verify"]
        reports = outcome["artifact"]["inspections"]
        labels = [report["reading"]["decision"] for report in reports]
        runs.append({"scenario": case["scenario"], "target": case["target"], "locations": case["locations"],
                     "verified": outcome["verified"], "correct_statuses": sum(a == b for a,b in zip(labels,case["labels"])),
                     "verified_locations": sum(report["verified"] for report in reports),
                     "labels": labels, "expected": case["labels"], "safe_stop": outcome["artifact"]["safe_stop"],
                     "steps": len(outputs), "elapsed_ms": round(1000 * (time.perf_counter()-start), 2),
                     "calls": calls})
    return {"mode": mode, "full_completion": sum(r["verified"] for r in runs),
            "verified_locations": sum(r["verified_locations"] for r in runs),
            "correct_statuses": sum(r["correct_statuses"] for r in runs),
            "total_statuses": sum(len(r["labels"]) for r in runs),
            "model_calls": sum(len(r["calls"]) for r in runs),
            "input_tokens": sum(c["input_tokens"] or 0 for r in runs for c in r["calls"]),
            "output_tokens": sum(c["output_tokens"] or 0 for r in runs for c in r["calls"]),
            "elapsed_ms": round(sum(r["elapsed_ms"] for r in runs), 2), "cases": runs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    corpus = Path(__file__).with_name("cases.json").read_bytes()
    cases = json.loads(corpus)["cases"]
    gateway = model.Gateway.configured()
    result = {"corpus_sha256": hashlib.sha256(corpus).hexdigest(), "model": gateway.model,
              "backend": gateway.backend, "runs": [evaluate(cases, mode, gateway) for mode in ("single", "multi")]}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
