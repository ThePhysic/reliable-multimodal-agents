"""Read the actual deployment through loopback forwards and save a sanitized release receipt."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from uuid import UUID, uuid4
import httpx


def run(args):
    for url in (args.app, args.prometheus):
        if httpx.URL(url).host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Use a local Kubernetes port forward")
    with httpx.Client(base_url=args.app, trust_env=False, timeout=15) as http:
        http.get("/ready").raise_for_status()
        if http.get("/api/tasks").status_code != 401 or http.get("/metrics").status_code != 401:
            raise AssertionError("Missing credential boundary")
        http.headers["Authorization"] = "Bearer " + args.token_file.read_text().strip()
        prior_tasks = []
        if args.prior_receipt:
            for prior in json.loads(args.prior_receipt.read_bytes())["tasks"]:
                task = str(UUID(prior["task_id"]))
                snapshot = http.get("/api/tasks/" + task).raise_for_status().json()
                exported = http.get("/api/tasks/" + task + "/export").raise_for_status()
                digest = hashlib.sha256(exported.content).hexdigest()
                if (snapshot["revision"] != prior["revision"] or digest != prior["artifact_sha256"]
                        or exported.headers["etag"].strip('"') != digest or exported.json() != snapshot["artifact"]):
                    raise ValueError("Historical artifact changed for " + task)
                prior_tasks.append({"task_id": task, "revision": snapshot["revision"], "artifact_sha256": digest})
        res = http.post("/api/projects", json={"name": "Release verification " + str(uuid4())[:12]})
        res.raise_for_status()
        project = res.json()["project_id"]
        output = {"project_id": project, "authenticated": True, "tasks": []}
        if args.prior_receipt:
            output["historical_exports"] = prior_tasks
        for kind, objective, params in [
            ("research", "Compare study populations and endpoints in SPRINT and ACCORD.", {}),
            ("inspection", "Inspect the gallery for the red crate.", {"scenario": "detour"}),
        ]:
            res = http.post(
                "/api/tasks",
                json={
                    "project_id": project,
                    "kind": kind,
                    "objective": objective,
                    "parameters": params,
                    "mode": "single",
                },
            )
            res.raise_for_status()
            tid = res.json()["task_id"]
            url = "/api/tasks/" + tid
            start = time.perf_counter()
            while time.perf_counter() - start < 120:
                response = http.get(url)
                response.raise_for_status()
                data = response.json()
                if data["status"] not in {"pending", "running"}:
                    break
                time.sleep(0.3)
            if data["status"] != "completed" or data["artifact"] is None:
                raise RuntimeError([(o["step_id"], o["error"]) for o in data["operations"]])
            if kind == "research":
                review = http.post(
                    url + "/reviews",
                    json={
                        "claim_id": data["artifact"]["claims"][0]["id"],
                        "note": "Reviewed source and endpoint for the release exercise.",
                        "decision": "accept",
                        "revision": 0,
                    },
                )
                review.raise_for_status()
                data = review.json()
            artifact = http.get(url + "/export")
            artifact.raise_for_status()
            digest = hashlib.sha256(artifact.content).hexdigest()
            if digest != artifact.headers["etag"].strip('"') or artifact.json() != data["artifact"]:
                raise RuntimeError("Artifact digest or payload differs from verified task revision")
            output["tasks"].append(
                {
                    "kind": kind,
                    "task_id": tid,
                    "seconds": round(time.perf_counter() - start, 3),
                    "status": data["status"],
                    "revision": data["revision"],
                    "artifact_sha256": digest,
                    "steps": [{"tool": op["tool"], "status": op["status"]} for op in data["operations"]],
                }
            )
    with httpx.Client(base_url=args.prometheus, trust_env=False, timeout=10) as prom:
        for name, query in [("observer", 'up{job="p8"}'), ("recorded_tasks", "sum(p8_tasks)")]:
            result = prom.get("/api/v1/query", params={"query": query})
            result.raise_for_status()
            samples = result.json()["data"]["result"]
            if not samples or float(samples[0]["value"][1]) < 1:
                raise ValueError("Missing operational telemetry: " + name)
            output[name] = float(samples[0]["value"][1])
    args.output.write_text(json.dumps(output, indent=2) + "\n")
    print("Scientific and embodied exports verified; Prometheus is scraping P8.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", default="http://127.0.0.1:18080")
    parser.add_argument("--prometheus", default="http://127.0.0.1:19090")
    parser.add_argument("--token-file", type=Path, default=Path(".work/token"))
    parser.add_argument("--prior-receipt", type=Path, help="Compare earlier unchanged task revisions after an upgrade")
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args())
