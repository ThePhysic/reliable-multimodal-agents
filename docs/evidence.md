# Evidence, provenance and reproduction

The GitHub Pages explorer provides a static view of recorded results. It shows original task and verifier identities, original export digests, and measured results. The public scientific projections carry source metadata, structured quantities and passage digests. Source links lead to publications and registries. The projected JSON retains the original export SHA-256 as a provenance reference.

| Evidence | Input | Reproduce |
| --- | --- | --- |
| Research and review | [Demo projections](../frontend/explorer/records/) | Start the loopback Compose app, then run `python scripts/record-public-demo.py`. This generates fresh task IDs and annotation times. |
| Simulator and generated plans | [Accepted](../reports/planning-inspection.json) and [rejected](../reports/generated-plan.json) receipts | Follow the [model-planning procedure](../reports/planning.md) and [ROS 2 exercise](../reports/embodied.md). |
| Recovery and scaling | [Kubernetes receipt](../reports/kubernetes-results.json) | Run the [recovery drill](operations.md#exercise-recovery) on a disposable cluster. |
| Timing, inspection and citation outcomes | [Runtime samples](../reports/runtime.md), [architecture data](../reports/platform-comparison.json), [scientific benchmarks](../benchmarks/science/) and [simulator benchmarks](../benchmarks/embodied/) | Review sample counts and observed limits in each report. |
| Model admission | [Measured requests](../benchmarks/inference/local-qwen.json) | Run the [GPU benchmark](../reports/inference.md#reproduction-and-failure-checks) against the pinned model. |

From a clean checkout with Python 3.12 and Node 24, generate the evidence, install frontend dependencies, and build the site.

```sh
python scripts/build-evidence.py
cd frontend
npm ci
npm run build:explorer
npx vite preview explorer --host 127.0.0.1
```

The explorer uses relative asset paths. Its build reads an allowlist of recorded JSON and removes deployment identifiers and publication passages from public views. `python scripts/build-evidence.py --figures` also regenerates the README benchmark figure using Matplotlib 3.10.8.
