"""Record two fresh demo tasks through the loopback API and export selected public fields."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "frontend/explorer/records"


def select(record, *fields):
    return {field: record[field] for field in fields}


def publish_research(artifact):
    documents = []
    for doc in artifact["documents"]:
        origin = urlsplit(doc["url"])
        if origin.scheme != "https" or origin.hostname not in {"pubmed.ncbi.nlm.nih.gov", "clinicaltrials.gov"}:
            raise ValueError("Unexpected source URL in the frozen demonstration corpus")
        documents.append(select(doc, "id", "title", "url", "section", "rights", "date", "kind"))
    claims = [{**select(c, "id", "document_id", "section", "quantities"),
               "passage_sha256": hashlib.sha256(c["passage"].encode()).hexdigest()}
              for c in artifact["claims"]]
    return {
        **select(artifact, "corpus_version", "source_retrieved_at", "question", "finding"),
        "sources": documents,
        "claims": claims,
        "reviews": [select(r, "revision", "claim_id", "decision", "reviewer", "note", "at")
                    for r in artifact["reviews"]],
        "simulation": artifact["simulation"],
    }


def run(client, kind, objective, parameters):
    created = client.post("/api/tasks", json={
        "kind": kind, "mode": "deterministic", "objective": objective, "parameters": parameters,
    }).raise_for_status().json()
    path = "/api/tasks/" + created["task_id"]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        task = client.get(path).raise_for_status().json()
        if task["status"] == "completed":
            break
        if task["status"] not in {"pending", "running"}:
            raise RuntimeError("Demonstration task " + task["status"])
        time.sleep(0.3)
    else:
        raise TimeoutError(kind)
    source = next(op for op in task["operations"] if op["operation_id"] == task["source_operation_id"])
    verdict = select(source["output"], "verified", "errors") if kind == "research" else {"verified": source["output"]["verified"]}
    if verdict["verified"] is not True:
        raise ValueError("Expected verified evidence")
    snapshots = []
    for note in (
        [None, "Checked the structured fields against the source record.",
         "Reviewed the endpoint and population fields for this demonstration."]
        if kind == "research" else [None]
    ):
        if note:
            task = client.post(path + "/reviews", json={
                "claim_id": task["artifact"]["claims"][0]["id"], "decision": "accept",
                "note": note, "revision": task["revision"],
            }).raise_for_status().json()
        file = client.get(path + "/export").raise_for_status()
        etag = file.headers["ETag"].strip('"')
        artifact = file.json()
        if hashlib.sha256(file.content).hexdigest() != etag or artifact != task["artifact"]:
            raise ValueError("Artifact export does not match the durable revision")
        if kind == "research":
            public = publish_research(artifact)
        else:
            public = artifact
            for leg in public["inspections"]:
                photo = leg["observation"]
                raw = base64.b64decode(photo["png_base64"], validate=True)
                if hashlib.sha256(raw).hexdigest() != photo["sha256"]:
                    raise ValueError("Frame digest mismatch")
        snapshots.append({"revision": task["revision"], "original_export_sha256": etag, "artifact": public})
    return {**select(task, "task_id", "objective", "status", "source_operation_id"),
            "verification": verdict, "snapshots": snapshots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    identity = json.loads((ROOT / ".work/compose-identity.json").read_bytes())
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=15,
                      headers={"Authorization": "Bearer " + identity["token"]}) as client:
        research = run(client, "research", "Compare SPRINT and ACCORD blood pressure outcomes and populations.", {
            "simulation": {"outcome": "continuous", "seed": 17, "n_per_arm": 40, "alpha": 0.05,
                           "dropout": 0.1, "replicates": 100, "baseline_mean": 0.0,
                           "difference": 0.6, "standard_deviation": 1.0, "desired_power": 0.8},
        })
        inspection = run(client, "inspection", "Inspect the gallery and library for the red crate.", {"scenario": "detour"})
    args.output.mkdir(parents=True, exist_ok=True)
    for name, result in (("research", research), ("inspection", inspection)):
        (args.output / f"{name}.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("Verified two public receipts, three scientific revisions and original export digests.")


if __name__ == "__main__":
    main()
