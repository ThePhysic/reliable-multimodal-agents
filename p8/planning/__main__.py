"""Submit a model-authored inspection graph and retain its proposal, operations and verified outcome."""

import argparse
import json
import time
from pathlib import Path
from uuid import uuid4

from p8.model import Gateway
from p8.service.bootstrap import initialize, runtime
from .generate import propose_and_submit
from .inspection import Mission


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("objective", help="Example: Inspect the gallery and library for the red crate")
    parser.add_argument("--scenario", default="gallery")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--step-budget", type=int, default=14)
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    mission = Mission.parse(options.objective, options.scenario)
    gateway, engine = Gateway.configured(), runtime()
    workspace = "planning-" + uuid4().hex
    try:
        initialize(engine)
        evidence = propose_and_submit(engine, workspace, gateway, mission, timeout=options.timeout,
                                      step_budget=options.step_budget, attempts=options.attempts)
        if evidence["status"] == "accepted":
            task_id = evidence["task_id"]
            started = time.monotonic()
            while time.monotonic() - started <= options.timeout + 3:
                state = engine.get(workspace, task_id)
                if state["status"] not in {"pending", "running"}:
                    break
                if not engine.work_once("inspection-plan-worker", workspace=workspace):
                    time.sleep(.05)
            state = engine.get(workspace, task_id)
            evidence["execution"] = {"status": state["status"], "operations": [
                {"step_id": op["step_id"], "operation_id": op["operation_id"], "status": op["status"],
                 "tool": op["tool"], "attempts": op["attempts"]} for op in state["operations"]],
                "verification": next((op["output"] for op in state["operations"]
                                      if op["tool"] == "embodied.verify"), None)}
    finally:
        engine.close()
    options.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(evidence["status"], evidence.get("execution", {}).get("status", ""), options.output)
    return 0 if evidence.get("execution", {}).get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
