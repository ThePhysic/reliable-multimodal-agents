"""Paired, frozen simulation evaluation. Defaults compare fixed-route and recovery policies."""

import argparse
import hashlib
import json
import statistics
import time
from pathlib import Path

from p8.embodied.camera import capture, perceive
from p8.embodied.environment import initial, navigate, recover
from p8.embodied.verification import verify

CORPUS = Path(__file__).with_name("cases.json")


def evaluate(cases, policy, perception=perceive):
    result = []
    for case in cases:
        state, legs = initial(), []
        started = time.perf_counter()
        for location in case["locations"]:
            attempt = navigate(case["scenario"], state, location)
            nav = recover(case["scenario"], attempt, "reroute" if policy == "adaptive" else "stop")
            frame = capture(case["scenario"], nav)
            reading = perception(frame, case["target"])
            legs.append({"navigation": nav, "observation": frame, "reading": reading})
            state = nav["state"]
        verdict = verify(case, legs)
        actual = [leg["reading"]["decision"] for leg in legs]
        result.append({"scenario": case["scenario"], "target": case["target"], "verified": verdict["verified"],
                       "labels": actual, "reference": case["labels"],
                       "correct": sum(a == b for a, b in zip(actual, case["labels"])),
                       "location_count": len(legs), "reached_and_verified": sum(x["verified"] for x in verdict["artifact"]["inspections"]),
                       "moves": len(state["path"]) - 1, "safe_stop": state["halted"],
                       "elapsed_ms": round((time.perf_counter() - started) * 1000, 2)})
    return {"policy": policy, "full_completion": sum(c["verified"] for c in result),
            "correct_statuses": sum(c["correct"] for c in result), "total_statuses": sum(c["location_count"] for c in result),
            "verified_locations": sum(c["reached_and_verified"] for c in result),
            "median_case_ms": round(statistics.median(c["elapsed_ms"] for c in result), 2), "cases": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p3", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(CORPUS.read_bytes())["cases"]
    if args.p3:
        from p8.embodied.p3_adapter import infer
        runs = [evaluate(cases, "adaptive", infer)]
    else:
        runs = [evaluate(cases, "fixed"), evaluate(cases, "adaptive")]
    package = {"corpus_sha256": hashlib.sha256(CORPUS.read_bytes()).hexdigest(),
               "perception": "P3 zero-shot image/text encoder" if args.p3 else "RGB marker geometry",
               "results": runs}
    rendered = json.dumps(package, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
