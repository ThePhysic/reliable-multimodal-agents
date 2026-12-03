"""Exercise only the disposable kind-p8 cluster. Write sanitized, reproducible operational evidence."""

import argparse
import contextlib
import json
import os
import socket
import subprocess
import shutil
import time
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
KUBECONFIG = ROOT / ".work/kubeconfig"
NS = "p8"
HELM = ROOT / ".work/bin" / ("helm.exe" if os.name == "nt" else "helm")
if not HELM.exists():
    HELM = shutil.which("helm") or "helm"
BASE = ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", NS]
CASES = json.loads((ROOT / "benchmarks/platform/tasks.json").read_bytes())


def cmd(*args, timeout=180, check=True):
    result = subprocess.run(list(map(str, args)), capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} failed: " + (result.stderr or result.stdout)[-1500:])
    return result.stdout.strip()


def kube(*args, **kwargs):
    return cmd(*BASE, *args, **kwargs)


def upgrade(*values):
    args = []
    for kv in values:
        args.extend(["--set-string", kv])
    cmd(
        HELM,
        "upgrade",
        "p8",
        ROOT / "deployment/helm/p8",
        "--kubeconfig",
        KUBECONFIG,
        "-n",
        NS,
        "--reuse-values",
        *args,
    )
    for component in ("api", "worker"):
        kube("rollout", "status", "deployment/p8-" + component, "--timeout=150s")


def eventually(function, timeout=90, interval=0.5):
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        result = function()
        if result:
            return result
        time.sleep(interval)
    raise TimeoutError(getattr(function, "__name__", "condition"))


@contextlib.contextmanager
def client():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    forward = subprocess.Popen(
        [*BASE, "port-forward", "svc/p8-api", f"{port}:8080"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            timeout=10,
            trust_env=False,
            headers={"Authorization": "Bearer " + (ROOT / ".work/token").read_text().strip()},
        ) as http:

            def ready():
                if forward.poll() is not None:
                    raise RuntimeError("port forward exited")
                try:
                    return http.get("/ready").status_code == 200
                except httpx.TransportError:
                    return False

            eventually(ready, 30)
            yield http
    finally:
        forward.terminate()
        forward.wait(timeout=15)


def submit(http, case, mode):
    body = {k: case[k] for k in ("kind", "parameters", "objective")}
    response = http.post("/api/tasks", json={**body, "mode": mode})
    response.raise_for_status()
    return response.json()["task_id"]


def completed(http, tid):
    response = http.get("/api/tasks/" + tid)
    response.raise_for_status()
    row = response.json()
    return row if row["status"] not in {"running", "pending"} else None


def probes():
    return json.loads(kube("get", "pods", "-l", "app=p8-worker", "-o", "json"))["items"]


def resources():
    out = []
    for pod in probes():
        if pod.get("metadata", {}).get("deletionTimestamp"):
            continue
        name = pod["metadata"]["name"]
        raw = kube(
            "exec",
            name,
            "--",
            "python",
            "-c",
            "from pathlib import Path; import json; p=Path('/sys/fs/cgroup'); print(json.dumps({k:(p/k).read_text().strip() for k in ('memory.current','cpu.stat') if (p/k).is_file()}))",
        )
        out.append({"pod": name, "cgroups": json.loads(raw)})
    return out


def workload(http, n):
    started = time.perf_counter()
    ids = [submit(http, CASES[i % len(CASES)], "deterministic") for i in range(n)]
    pending = set(ids)
    results = {}
    while pending and time.perf_counter() - started < 150:
        for tid in list(pending):
            row = completed(http, tid)
            if row:
                pending.remove(tid)
                results[tid] = row["status"]
        time.sleep(0.15)
    if pending or any(v != "completed" for v in results.values()):
        raise RuntimeError(f"Workload failed: {results}, pending={len(pending)}")
    duration = time.perf_counter() - started
    return {
        "tasks": n,
        "elapsed_seconds": duration,
        "throughput_per_second": n / duration,
        "statuses": results,
        "worker_resources": resources(),
    }


def crash_probe():
    def probe(*args):
        return kube("exec", "deploy/p8-api", "--", "python", "-m", "p8.service.probe", *args)

    tid = probe("submit")

    def status():
        return json.loads(probe("status", tid))

    def committed():
        row = status()
        return row if row["deliveries"] == [1] and row["status"] == "running" else None

    before = eventually(committed, 60, 0.1)
    pod = before["owner"][:-37]
    if pod not in {p["metadata"]["name"] for p in probes()}:
        raise ValueError("Unexpected lease owner")
    kube("delete", "pod", pod, "--grace-period=1", "--wait=false")
    start = time.perf_counter()

    def reconciled():
        row = status()
        return row if row["status"] not in {"pending", "running"} else None

    after = eventually(reconciled, 100)
    if after["status"] != "completed" or after["deliveries"] != [1]:
        raise RuntimeError("Failed external receipt check")
    kube("rollout", "status", "deployment/p8-worker")
    return {
        "task_id": tid,
        "interrupted_pod": pod,
        "before": before,
        "after": after,
        "seconds_until_verified": time.perf_counter() - start,
    }


def oom_probe():
    name = "p8-limit-" + uuid4().hex[:12]
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name},
        "spec": {
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "containers": [
                {
                    "name": "bounded",
                    "image": json.loads(kube("get", "deployment/p8-worker", "-o", "json"))["spec"][
                        "template"
                    ]["spec"]["containers"][0]["image"],
                    "imagePullPolicy": "Never",
                    "command": ["python", "-c", "a=bytearray(64*1024*1024)"],
                    "resources": {
                        "requests": {"memory": "24Mi"},
                        "limits": {"memory": "24Mi", "cpu": "100m"},
                    },
                }
            ],
        },
    }
    result = subprocess.run(
        [*BASE, "create", "-f", "-"], input=json.dumps(pod), text=True, capture_output=True
    )
    result.check_returncode()

    def done():
        doc = json.loads(kube("get", "pod", name, "-o", "json"))
        for container in doc.get("status", {}).get("containerStatuses", []):
            if "terminated" in container["state"]:
                return container["state"]["terminated"]

    try:
        outcome = eventually(done)
        if outcome.get("reason") != "OOMKilled":
            raise RuntimeError("Expected a bounded cgroup OOM")
        return {"pod": name, "limit": "24Mi", "reason": outcome["reason"], "exit_code": outcome["exitCode"]}
    finally:
        kube("delete", "pod", name, "--ignore-not-found")


def run(output):
    if cmd("kubectl", "--kubeconfig", KUBECONFIG, "config", "current-context") != "kind-p8":
        raise SystemExit("Expected kind-p8")
    if kube("get", "hpa", "p8-worker", "--ignore-not-found", "-o", "name"):
        raise SystemExit("Disable the worker HPA before the fixed-replica comparison")
    original = kube("get", "deploy/p8-worker", "-o", "jsonpath={.spec.replicas}")
    try:
        exercise(output)
    finally:
        kube("scale", "deployment/p8-worker", f"--replicas={int(original)}")
        kube("rollout", "status", "deployment/p8-worker", "--timeout=150s")


def exercise(output):
    report = {"cluster": json.loads(kube("version", "-o", "json"))["serverVersion"]["gitVersion"]}
    report["worker_image_id"] = probes()[0]["status"]["containerStatuses"][0]["imageID"]

    def save():
        output.write_text(json.dumps(report, indent=2) + "\n")

    with client() as http:
        tid = submit(http, CASES[0], "single")
        row = eventually(lambda: completed(http, tid))
        if row["status"] != "completed":
            raise ValueError([(op["tool"], op["error"]) for op in row["operations"]])
        response = http.get("/api/tasks/" + tid + "/export")
        response.raise_for_status()
        etag = response.headers["etag"]
        report["live_model"] = {
            "task_id": tid,
            "status": row["status"],
            "etag": etag,
            "calls": [op["output"] for op in row["operations"] if op["tool"] == "model.choose"],
        }
        save()
        report["scaling"] = []
        for count in [1, 2]:
            kube("scale", "deployment/p8-worker", f"--replicas={count}")
            kube("rollout", "status", "deployment/p8-worker")
            eventually(lambda: len(probes()) == count)
            report["scaling"].append({"replicas": count, **workload(http, 10)})
            save()
    report["worker_interruption"] = crash_probe()
    report["memory_limit"] = oom_probe()
    save()
    history = json.loads(cmd(HELM, "history", "p8", "--kubeconfig", KUBECONFIG, "-n", NS, "-o", "json"))
    revision = str(history[-1]["revision"])
    try:
        upgrade("model.backend=transformers", "model.url=http://p8-api:1")
        with client() as http:
            task = submit(http, CASES[0], "single")
            failure = eventually(lambda: completed(http, task))
            if failure["status"] == "completed" or failure["artifact"] is not None:
                raise RuntimeError("Outage produced an unexpected success artifact")
            report["model_outage"] = {
                "task": task,
                "status": failure["status"],
                "errors": [op["error"] for op in failure["operations"] if op["error"]],
            }
        # Break a fresh API revision while the previous replica continues to serve.
        kube("set", "image", "deployment/p8-api", "api=p8-missing-local-image:unavailable")

        def failed():
            for pod in json.loads(kube("get", "pods", "-l", "app=p8-api", "-o", "json"))["items"]:
                for c in pod["status"].get("containerStatuses", []):
                    why = c["state"].get("waiting", {}).get("reason")
                    if why in {"ImagePullBackOff", "ErrImagePull", "ErrImageNeverPull"}:
                        return why

        report["failed_rollout"] = eventually(failed)
        save()
    finally:
        cmd(
            HELM,
            "rollback",
            "p8",
            revision,
            "--kubeconfig",
            KUBECONFIG,
            "-n",
            NS,
            "--wait",
            "--timeout",
            "3m",
        )
    with client() as http:
        try:
            kube("scale", "statefulset/p8-db", "--replicas=0")
            kube("wait", "--for=delete", "pod/p8-db-0", "--timeout=90s")

            def unready():
                try:
                    code = http.get("/ready", timeout=12).status_code
                    return code if code == 503 else None
                except httpx.TimeoutException:
                    return None

            report["database_outage_readiness"] = eventually(unready, 60)
            eventually(lambda: kube("get", "deploy/p8-worker", "-o", "jsonpath={.status.readyReplicas}") in {"", "0"})
            report["workers_unready_during_database_outage"] = True
            if http.get("/live").status_code != 200:
                raise RuntimeError("Unexpected liveness failure")
        finally:
            kube("scale", "statefulset/p8-db", "--replicas=1")
            kube("rollout", "status", "statefulset/p8-db", "--timeout=150s")
        eventually(lambda: http.get("/ready").status_code == 200)
        kube("rollout", "status", "deployment/p8-worker", "--timeout=150s")
        result = http.get("/api/tasks/" + tid + "/export")
        result.raise_for_status()
        if result.headers["etag"] != etag:
            raise RuntimeError("Recovered artifact differs")
        report["rollback_and_storage_recovery"] = {
            "revision_restored": revision,
            "original_task": tid,
            "export_digest_preserved": True,
        }
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
