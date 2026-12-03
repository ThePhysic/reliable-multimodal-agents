"""Run matched decision workloads through the real gateway and capture actual HTTP attempts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import threading
import time
from unittest.mock import patch

import httpx
import numpy as np

from p8.model.contracts import Decision
from p8.model.gateway import Gateway, InferenceUnavailable


MODEL = "Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf67be50417f59c2c2f167def9a775"
SEED = 182407
# Answers are specified from deterministic task contracts before any model calls.
CASES = [
    ("freshness","The robot camera capture has expired. Choose the next operation.", "observe",
     [("drive","Navigate using the expired capture"),("observe","Request a current observation")]),
    ("receipt","A worker lost the acknowledgment for an external action. Check whether it happened.", "lookup",
     [("lookup","Query the controller for the operation receipt"),("repeat","Dispatch the same physical action again")]),
    ("citation","Locate study NCT00000620 by its exact clinical trial identifier.", "keyword",
     [("concept","Search documents for semantically related concepts"),("keyword","Look up the exact identifier")]),
    ("power","Calculate the power of a two-sample test using the supplied design assumptions.", "statistics",
     [("statistics","Run the validated power calculation"),("retrieve","Retrieve publication titles")]),
    ("evidence","The corpus contains no passage supporting the proposed claim. How should it be recorded?", "uncertain",
     [("supported","Mark the claim as supported"),("uncertain","Record insufficient supporting evidence")]),
    ("artifact","Inspect the image captured at the last waypoint. Select the correct input.", "frame",
     [("frame","Load the timestamped camera frame"),("article","Read the bibliography")]),
]


def decision(case):
    uid, objective, expected, options = case
    shuffled = list(options)
    random.Random(f"{SEED}-{uid}").shuffle(shuffled)
    return Decision(objective=objective, choices=[{"key":k,"description":v} for k,v in shuffled])


class TimedBody(httpx.SyncByteStream):
    """Forward real response chunks and retain a bounded copy for the server timer."""

    def __init__(self, stream, attempt, started):
        self.stream, self.attempt, self.started = stream, attempt, started

    def __iter__(self):
        body = bytearray() if self.attempt["status"] == 200 else None
        for chunk in self.stream:
            if body is not None:
                if len(body) + len(chunk) <= 65536:
                    body.extend(chunk)
                else:
                    body = None
            yield chunk
        if body is not None:
            try:
                duration = json.loads(body)["latency_ms"]
                if type(duration) in (int, float) and math.isfinite(duration) and duration >= 0:
                    self.attempt["server_ms"] = round(duration, 3)
            except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
                pass

    def close(self):
        try:
            self.stream.close()
        finally:
            self.attempt["http_ms"] = round((time.perf_counter() - self.started) * 1000, 3)


def run(args):
    gateway = Gateway("transformers",args.endpoint,MODEL,timeout=20)
    with httpx.Client(trust_env=False) as client:
        ready = client.get(args.endpoint+"/ready",timeout=5).raise_for_status().json()
    if ready["model"] != MODEL:
        raise ValueError("unexpected model identity")
    if args.gpu and ready.get("device") != "cuda":
        raise ValueError("GPU measurements require a CUDA model deployment")
    local = threading.local()
    original_request = httpx.HTTPTransport.handle_request
    def traced_request(transport, request):
        attempts = getattr(local, "attempts", None)
        if attempts is None or request.method != "POST" or str(request.url) != args.endpoint + "/choose":
            return original_request(transport, request)
        started = time.perf_counter()
        attempt = {"status": None}
        attempts.append(attempt)
        try:
            response = original_request(transport, request)
        except httpx.TransportError as exc:
            attempt.update(error=type(exc).__name__, http_ms=round((time.perf_counter()-started)*1000, 3))
            raise
        attempt["status"] = response.status_code
        response.stream = TimedBody(response.stream, attempt, started)
        return response

    def query(case):
        local.attempts = []
        request = decision(case)
        start = time.perf_counter()
        try:
            output = gateway.choose(request)
            result = {"choice":output.choice,"input_tokens":output.input_tokens,
                      "output_tokens":output.output_tokens}
        except InferenceUnavailable as error:
            result = {"error":str(error)}
        if not local.attempts or any("http_ms" not in a or (a["status"] == 200 and "server_ms" not in a)
                                    for a in local.attempts):
            raise RuntimeError("Incomplete HTTP measurement for " + case[0])
        return {"case":case[0],"expected":case[2],"options":[c.key for c in request.choices],
                "correct":result.get("choice")==case[2],"gateway_ms":round((time.perf_counter()-start)*1000,3),
                "attempts":local.attempts, **result}

    records = []
    gpu_samples = []
    sampler = None
    if args.gpu:
        sampler = subprocess.Popen(["nvidia-smi","--query-gpu=index,memory.used,utilization.gpu",
                                    "--format=csv,noheader,nounits","-lms","500"],
                                   stdout=subprocess.PIPE,text=True)
        def collect():
            for line in sampler.stdout:
                values = line.strip().split(",")
                if len(values) == 3 and all(x.strip().isdigit() for x in values):
                    gpu_samples.append({"time_unix":time.time(),"device":int(values[0]),
                                        "used_mib":int(values[1]),"util_pct":int(values[2])})
        thread = threading.Thread(target=collect,daemon=True)
        thread.start()
    try:
        rng = random.Random(SEED)
        with patch.object(httpx.HTTPTransport,"handle_request",traced_request):
            warmup = [query(c) for c in CASES[:2]]
            for repeat in range(args.repeats):
                widths = [1,2,4]
                rng.shuffle(widths)
                cases = list(CASES)
                rng.shuffle(cases)
                for width in widths:
                    start = time.perf_counter()
                    with ThreadPoolExecutor(max_workers=width) as executor:
                        rows = list(executor.map(query,cases))
                    records.append({"repeat":repeat,"concurrency":width,
                                    "wall_s":round(time.perf_counter()-start,6),"requests":rows})
    finally:
        if sampler:
            sampler.terminate()
            sampler.wait(timeout=5)
            thread.join(timeout=2)
    if args.gpu and not gpu_samples:
        raise RuntimeError("GPU sampler returned no observations")
    summary = {}
    for width in (1,2,4):
        groups = [record for record in records if record["concurrency"]==width]
        rows = [row for group in groups for row in group["requests"]]
        correct = sum(row["correct"] for row in rows)
        attempts = [a for row in rows for a in row["attempts"]]
        accepted = [a for a in attempts if a["status"]==200]
        def latency(values):
            if not values:
                return {}
            return {"p50_ms":round(statistics.median(values),3),"p95_ms":round(float(np.percentile(values,95)),3)}
        tokens = sum((row.get("input_tokens") or 0)+(row.get("output_tokens") or 0) for row in rows)
        summary[width] = {"n":len(rows),"verified_correct":correct,"http_attempts":len(attempts),
                          "model_calls":len(accepted),"rate_limits":sum(a["status"]==429 for a in attempts),
                          "tokens":tokens,"tokens_per_correct":round(tokens/correct,3) if correct else None,
                          "model_calls_per_correct":round(len(accepted)/correct,3) if correct else None,
                          "requests_per_second":round(len(rows)/sum(g["wall_s"] for g in groups),3),
                          "gateway":latency([r["gateway_ms"] for r in rows]),
                          "server":latency([a["server_ms"] for a in accepted])}
    return {"date_utc":datetime.now(timezone.utc).isoformat(),"seed":SEED,"ready":ready,
            "warmups_excluded":warmup,"summary":summary,"batches":records,"gpu_samples":gpu_samples}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint",default="http://127.0.0.1:18680")
    parser.add_argument("--repeats",type=int,choices=range(1,21),default=3)
    parser.add_argument("--gpu",action="store_true")
    parser.add_argument("--output",type=Path,required=True)
    options = parser.parse_args()
    results = run(options)
    options.output.write_text(json.dumps(results,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps(results["summary"],indent=2))
