"""Build the Pages data bundle from an explicit allowlist of published receipts."""

import argparse
import json
from pathlib import Path
import re
from statistics import median


ROOT = Path(__file__).resolve().parents[1]
EXPLORER = ROOT / "frontend/explorer"


def read(path):
    return json.loads((ROOT / path).read_bytes())


def fields(record, names):
    return {name: record[name] for name in names.split()}


def plan(path):
    original = read(path)
    clean = fields(original, "objective scenario status step_budget attempt_budget")
    clean["proposals"] = []
    for proposal in original["proposals"]:
        item = fields(proposal, "model response_sha256 prompt_tokens completion_tokens latency_ms")
        item["rejection"] = proposal.get("rejection")
        item["stages"] = json.loads(proposal["raw"])["stages"]
        if any(not re.fullmatch(r"(navigate|recover|observe|perceive) (gallery|library|studio)", op)
               for stage in item["stages"] for op in stage):
            raise ValueError("Unrecognized action in the public visual planning cases")
        clean["proposals"].append(item)
    if original["status"] == "accepted":
        clean["task_id"] = original["task_id"]
        clean["verified"] = original["execution"]["verification"]["verified"]
        clean["operations"] = [fields(s, "id tool depends_on") for s in original["executable_plan"]["steps"]]
    return clean


def collect():
    original = read("reports/kubernetes-results.json")
    interruption = original["worker_interruption"]
    recovery = fields(interruption, "task_id seconds_until_verified")
    for stage in ("before", "after"):
        recovery[stage] = fields(interruption[stage], "deliveries status operations")
    recovery["events"] = [
        {"kind": e["kind"], **{k: e["data"][k] for k in
         ("step", "fence", "recovered", "reconciled", "verified", "operation_id") if k in e["data"]}}
        for e in interruption["after"]["events"]
    ]
    citations = read("benchmarks/science/results.json")["citation_cases"]
    arithmetic = read("benchmarks/science/arithmetic-results.json")
    return {
        "research": read("frontend/explorer/records/research.json"),
        "inspection": read("frontend/explorer/records/inspection.json"),
        "accepted": plan("reports/planning-inspection.json"),
        "rejected": plan("reports/generated-plan.json"),
        "recovery": recovery,
        "scaling": [fields(s, "replicas tasks throughput_per_second") for s in original["scaling"]],
        "architecture": read("reports/platform-comparison.json")["summary"],
        "citations": citations,
        "arithmetic": {"tools": arithmetic["tool_correct"], "model": arithmetic["model_correct"], "n": len(arithmetic["rows"])},
        "embodied": [fields(s, "policy full_completion correct_statuses total_statuses verified_locations")
                     for s in read("benchmarks/embodied/reference-results.json")["results"]],
        "admission": read("benchmarks/inference/local-qwen.json")["summary"],
    }


def runtime_figures():
    # The original values and the experiment boundaries are retained in reports/runtime.md.
    report = (ROOT / "reports/runtime.md").read_text(encoding="utf-8")
    index = re.search(r"were ([\d., ]+ and [\d.]+)\. Indexed timings were ([\d., ]+ and [\d.]+)\.", report)
    if index is None:
        raise ValueError("Missing recorded dispatch timing samples")
    def parse(values):
        return [float(value.strip()) for value in values.replace(" and ", ", ").split(",")]
    dispatch = [parse(group) for group in index.groups()]
    parallel = [parse(re.search(rf"^\| {n} \| ([\d., ]+) \|", report, re.MULTILINE)[1]) for n in (1, 4)]
    if [len(s) for s in dispatch + parallel] != [7, 7, 5, 5]:
        raise ValueError("Timing sample sizes changed")
    return dispatch, parallel


def figures(data):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    matplotlib.rcParams.update({"svg.hashsalt": "reliable-agents", "svg.fonttype": "path",
                                "font.family": "DejaVu Sans", "font.size": 10})
    dispatch, parallel = runtime_figures()
    architecture = data["architecture"]
    qwen = [x for x in architecture if x["backend"] == "transformers"]
    fixed = [x for x in architecture if x["mode"] == "deterministic"][0]
    stats = [
        ("Dispatch lookup", "Median ms · 7 queries per index, 60,000 rows", ["Sequential scan", "Partial index"],
         list(map(median, dispatch)), [f"{median(s):.3f}" for s in dispatch], False),
        ("Independent read tools", "Median end-to-end seconds · 5 tasks per width", ["Serial", "Parallel (4)"],
         [median(s) / 1000 for s in parallel], [f"{median(s)/1000:.3f}" for s in parallel], False),
        ("Local worker scaling", "Tasks/s · 10 workflows per setting", ["1 worker", "2 workers"],
         [x["throughput_per_second"] for x in data["scaling"]], [f"{x['throughput_per_second']:.2f}" for x in data["scaling"]], False),
        ("Verified completion", "Five distinct tasks, two attempts per case", ["Deterministic", "Qwen single", "Qwen multi"],
         [100 * x["verified"] / x["tasks"] for x in [fixed, qwen[1], qwen[0]]],
         [f"{x['verified']}/{x['tasks']}" for x in [fixed, qwen[1], qwen[0]]], True),
        ("Structured citation checks", "Five originals and 25 deliberate mutations", ["Originals accepted", "Mutations rejected"],
         [100 * sum(x["accepted"] for x in data["citations"] if x["expected"]) / 5,
          100 * sum(not x["accepted"] for x in data["citations"] if not x["expected"]) / 25],
         [f"{sum(x['accepted'] for x in data['citations'] if x['expected'])}/5",
          f"{sum(not x['accepted'] for x in data['citations'] if not x['expected'])}/25"], True),
        ("Simulated inspection coverage", "Verified locations · 19 requested in 10 cases", ["Stop on barrier", "Bounded rerouting"],
         [100 * x["verified_locations"] / x["total_statuses"] for x in data["embodied"]],
         [f"{x['verified_locations']}/{x['total_statuses']}" for x in data["embodied"]], True),
    ]
    fig, axes = plt.subplots(3, 2, figsize=(11, 6.5), layout="constrained", facecolor="#f6f8f6")
    for ax, (title, boundary, labels, values, annotations, percentage) in zip(axes.flat, stats, strict=True):
        ax.set_facecolor("#f6f8f6")
        ax.barh(labels, values, color=["#20756a", "#264969", "#735088"][:len(values)], height=0.52)
        ax.invert_yaxis()
        ax.set_xlim(0, (100 if percentage else max(values)) * 1.23)
        ax.set_xticks([])
        ax.tick_params(axis="y", length=0, pad=7)
        ax.spines[:].set_visible(False)
        ax.set_title(title + "\n" + boundary, loc="left", fontsize=10)
        for row, (value, annotation) in enumerate(zip(values, annotations, strict=True)):
            ax.text(value + max(values) * 0.025, row, annotation, va="center", color="#132932")
    output = ROOT / "docs/media/benchmarks.svg"
    fig.savefig(output, metadata={"Date": None}, bbox_inches="tight")
    output.write_text(re.sub(r"[ \t]+$", "", output.read_text(encoding="utf-8"), flags=re.M),
                      encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--figures", action="store_true")
    args = parser.parse_args()
    data = collect()
    if args.figures:
        figures(data)
    output = EXPLORER / "generated"
    output.mkdir(exist_ok=True)
    (output / "evidence.json").write_text(json.dumps(data, ensure_ascii=True, allow_nan=False), encoding="utf-8")
