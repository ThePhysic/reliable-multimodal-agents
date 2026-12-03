"""Exercise a bounded chat-backed inspection on an operator-selected demonstration database."""

import argparse
import base64
import hashlib
import json
import time
from pathlib import Path
from uuid import uuid4

from p8 import embodied
from p8.model import Gateway
from p8.service.bootstrap import initialize, runtime


def run(scenario):
    gateway = Gateway.configured()
    if gateway.backend != "chat":
        raise ValueError("This probe requires a deployed chat backend")
    workspace = "chat-probe-" + uuid4().hex
    engine = runtime()
    try:
        initialize(engine)
        objective = "Inspect the gallery for the red crate"
        plan = embodied.build_plan("inspection", objective, {"scenario":scenario}, "single")
        task = engine.submit(workspace, objective, plan, {step.tool for step in plan.steps}, timeout_seconds=100)
        started = time.monotonic()
        while time.monotonic() - started < 100:
            state = engine.get(workspace,task)
            if state["status"] not in {"running","pending"}:
                break
            engine.work_once("bounded-chat-probe", workspace=workspace)
        row = engine.get(workspace,task)
        operations = row["operations"]
        final = next((op["output"] for op in operations if op["tool"] == "embodied.verify" and op["output"]), {})
        result = {"task_id":task, "objective":objective, "scenario":scenario, "status":row["status"], "verified":final.get("verified"),
                  "elapsed_ms":round(1000*(time.monotonic()-started),2),
                  "model":next((op["output"] for op in operations if op["tool"]=="model.choose"), None),
                  "steps":[{"step":op["step_id"],"tool":op["tool"],"status":op["status"]} for op in operations],
                  "path":final.get("artifact",{}).get("path",[])}
        picture = None
        if final.get("artifact",{}).get("inspections"):
            evidence = final["artifact"]["inspections"][0]
            frame = evidence["observation"]
            result.update(decision=evidence["reading"]["decision"], capture_ms=frame["capture_ms"],sha256=frame["sha256"])
            if frame["png_base64"]:
                picture = base64.b64decode(frame["png_base64"], validate=True)
                if hashlib.sha256(picture).hexdigest() != frame["sha256"]:
                    raise RuntimeError("Persisted image differs from the recorded receipt")
        return result, picture
    finally:
        engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--image",type=Path)
    parser.add_argument("--scenario",choices=("detour","gallery"),default="detour")
    args=parser.parse_args()
    result, picture = run(args.scenario)
    args.output.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    if args.image and picture is not None:
        args.image.write_bytes(picture)
