# Reliable Multimodal Agent Engineering Platform

P8 runs scientific research and indoor robot-inspection workflows on the same durable Python runtime. Each task has an inspectable plan, scoped tools, leased workers, evidence and a domain verifier. A researcher can inspect the passage behind a claim, revise the evidence table and reproduce a hypothetical trial. An embodied agent can inspect a location, encounter a blocked route, collect a timestamped camera image and verify which objectives it completed.

![Research workspace showing a selected claim and its supporting evidence](frontend/evidence/workspace.png)

### Run the applications

Use the [local Kubernetes guide](docs/operations.md) to build the React application and API, initialize an isolated PostgreSQL database, and deploy the workers and artifact storage. Open the port-forwarded workspace at `http://localhost:8080` and enter the generated workspace token. The default configuration works offline after installation. The guide also shows how to serve the pinned Qwen model, connect it to the workers and reproduce the recovery drill.

| Demonstration | What to try | What to inspect |
| --- | --- | --- |
| Scientific evidence | Ask “Compare SPRINT and ACCORD blood pressure outcomes and populations.” Select a study or claim. Add a hypothetical two-arm simulation. | Population and endpoint differences, source passages, numerical checks, seeded data, review revision and exported dossier. [Scientific report](reports/science.md) |
| Embodied inspection | Ask “Inspect the gallery and library for the red crate.” Select the detour scenario. | Bounded route decisions, RGB observations, frame and location, intervention or partial completion, independent verification. [Robotics report](reports/embodied.md) |
| Durable recovery | Run the operator's Kubernetes exercise in the disposable cluster. | The pod disappears between an external commit and workflow acknowledgment. The replacement worker reconciles the existing receipt. The ledger and final artifact are checked independently. [Operations report](reports/operations.md) |

### Engineering results

| Experiment | Observed outcome |
| --- | --- |
| Single- versus multi-agent Qwen | Both configurations verified 10/10 submitted tasks across five distinct cases and two attempts. Coordination used 22 model calls and 2,680 input tokens; the single-agent configuration used 12 calls and 1,292 tokens. [Matched architecture study](reports/evaluation.md) |
| Query and scheduling performance | On 60,000 synthetic task headers the ready-work index reduced median dispatch lookup from 19.380 ms to 0.078 ms. Running independent tools concurrently preserved the reference outcome on all five timed trials. [Execution and query plans](reports/runtime.md) |
| Embodied generalization | The Qwen single- and multi-agent configurations agreed on all 19 inspection outcomes across ten frozen cases. Fourteen inspections yielded independently verified evidence; the remaining objectives lacked usable observations or reachable destinations. [Scenario evidence](benchmarks/embodied/qwen-results.json) |
| Open-weight inference under load | On the six-case local benchmark, increasing concurrency from two to four exhausted the bounded retry budget on three decisions. The server, gateway and complete workflow timings have distinct measurement boundaries. [Inference study](reports/inference.md) |

### Repository guide

- Start with the [architecture and execution contracts](reports/architecture.md) and [reuse decisions](docs/reuse.md). The runtime extends the execution and replay concepts of the Computer-Use Automation project.
- Run the [model-generated planning experiment](reports/planning.md) to inspect a real SmolLM2 proposal, its compiled dependency graph, the PostgreSQL execution record and the independently verified inspection. A rejected proposal is preserved alongside the successful run.
- Inspect the [durable runtime](p8/runtime/), [scientific tools](p8/science/), [robot and perception tools](p8/embodied/) and [model gateway](p8/model/). The [typed API](p8/service/) and [React workspace](frontend/) provide normal product entry points.
- Reproduce the [scientific benchmarks](benchmarks/science/), [embodied benchmarks](benchmarks/embodied/) and [paired architecture runs](benchmarks/platform/). Inspect [security boundaries](reports/security.md), [independent AI deployments](reports/portfolio.md) and the [role evidence index](docs/role-evidence.md).

### Development

From the checkout, create a Python 3.12 virtual environment. Supply `P8_TEST_DSN` pointing to a dedicated local PostgreSQL database to exercise the integration tests. Use Node 24 for the frontend.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
npm --prefix frontend ci
npm --prefix frontend run build
helm lint deployment/helm/p8
```

The reference deployment runs on a local kind cluster. The GPU inference measurements use a local Docker service. The physical robot, managed-cloud cluster and GPU scheduling inside Kubernetes have no validation evidence for this release. Scientific examples use public evidence and synthetic populations for research use. The benchmark reports describe their sample sizes, failure cases, source licenses and validation limits.

Original software is distributed under the MIT license. Model weights, upstream fixtures and scientific records retain their respective licenses and terms. [License](LICENSE) · [Contributing](CONTRIBUTING.md)
