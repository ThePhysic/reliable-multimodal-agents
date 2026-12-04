# Reliable Multimodal Agents

[![Platform checks](https://github.com/ThePhysic/reliable-multimodal-agents/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/ThePhysic/reliable-multimodal-agents/actions/workflows/checks.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-315f86)
![PostgreSQL](https://img.shields.io/badge/journal-PostgreSQL-315f86)
![Kubernetes](https://img.shields.io/badge/deployment-Kubernetes-315f86)
![License MIT](https://img.shields.io/badge/license-MIT-315f86)

Reliable Multimodal Agents is a Python and PostgreSQL runtime for bounded, independently verified work. It validates typed plans before dispatch, records who may execute each operation, and reconciles uncertain external effects. The same runtime powers a scientific research workspace and a visual indoor inspection workspace.

**[Explore recorded evidence](https://thephysic.github.io/reliable-multimodal-agents/)** · [Run locally](#quick-start) · [Architecture](reports/architecture.md) · [Releases](https://github.com/ThePhysic/reliable-multimodal-agents/releases)

## The worker died after committing the delivery

The Kubernetes drill interrupts a worker after an external ledger commits a delivery and before the worker checkpoints the result. The journal already contains a stable operation ID and a dispatch intent. After the lease expires, a replacement queries the ledger using that ID. The independent verifier confirms exactly **one delivery**, and the workflow completes **15.44 seconds** after the termination request in the recorded run.

A separate subprocess experiment includes a controller without a receipt lookup. The workflow records `requires_intervention` and preserves the unresolved outcome. [Interactive recovery trace](https://thephysic.github.io/reliable-multimodal-agents/#recovery) · [Kubernetes procedure and receipt](reports/operations.md) · [Runtime crash cases](reports/runtime.md)

## Two workspaces on one runtime

| Scientific research | Indoor inspection |
| --- | --- |
| Compare study populations and endpoints, inspect claim provenance, record human corrections and run seeded hypothetical trial simulations. | Inspect named locations, reroute around a simulated barrier, associate RGB evidence with its location and verify completion. |
| ![Scientific workspace showing a completed study comparison](docs/media/science-workspace.png) | ![Indoor inspection workspace showing the completed route and camera evidence](docs/media/inspection-workspace.png) |
| [Research explorer](https://thephysic.github.io/reliable-multimodal-agents/#research) · [Methods and evidence](reports/science.md) | [Inspection explorer](https://thephysic.github.io/reliable-multimodal-agents/#inspection) · [ROS 2 and simulation](reports/embodied.md) |

Both applications submit plans to the same journal and use domain-specific tools and verifiers. The architecture diagram shows the path from plan validation and the model gateway to the journal and final verification. [Architecture diagram and execution contracts](reports/architecture.md)

<details>
<summary>Runtime architecture</summary>

```mermaid
flowchart LR
  Browser[Research and inspection workspace] --> API[Authenticated FastAPI API]
  API --> Plan[Domain plan compiler]
  Plan --> Validate[Tool registry and permissions]
  Validate --> DB[(PostgreSQL journal)]
  DB --> Workers[Leased workers]
  Workers --> Gate[Model gateway]
  Workers --> S[Scientific tools]
  Workers --> R[Bounded simulator or ROS 2 adapter]
  Gate --> Q[Open-weight model service]
  S --> V[Domain verifier]
  R --> V
  V --> DB
  DB --> Review[Revision-tracked review]
  Review --> Export[Content-addressed artifact]
```

</details>

## Measured results

![Six recorded comparisons covering dispatch lookup, parallel tools, worker scaling, Qwen and deterministic completion, citation checks and simulator coverage](docs/media/benchmarks.svg)

| Experiment | Observed outcome and measurement boundary |
| --- | --- |
| Dispatch lookup | **19.380 → 0.078 ms** median over seven measured queries per index configuration on 60,000 synthetic task headers. Both plans selected the same task. [SQL and query plans](reports/runtime.md#dispatch-query-experiment) |
| Parallel reads | **4.767 → 2.684 s** median end to end with four independent fixed-delay reads. Both configurations verified 5/5 tasks, including database and worker overhead. [Timing samples](reports/runtime.md#bounded-parallel-orchestration) |
| Worker scaling | **3.91 → 7.39 tasks/s** with one and two workers running ten deterministic workflows each on local kind. [Kubernetes report](reports/operations.md) |
| Agent architecture | The deterministic baseline and both Qwen modes each completed **10/10** attempts across five distinct cases. Multi-agent Qwen used **22 decision calls and 2,680 input tokens**. Single-agent Qwen used **12 calls and 1,292 tokens**. Local multi-agent TF-IDF completed **6/10**. [All configurations](reports/evaluation.md) |
| Citation validation | The verifier accepted **5/5** original structured claims and rejected **25/25** deliberate mutations. In six arithmetic questions, Qwen answered **1/6** and validated tools answered **6/6**. [Scientific evaluations](reports/science.md) |
| Embodied coverage | Bounded rerouting verified **14/19** requested locations across ten cases. The fixed-route policy verified **9/19**. Both tested Qwen architectures verified **14/19**. [Inspection results](reports/embodied.md) |

These experiments use small, defined workloads. The citation benchmark measures source and structured-claim consistency. The robotics results cover simulation and a ROS 2 transport probe. The Kubernetes recovery evidence comes from local kind. Physical robots, managed-cloud Kubernetes and clinical certification remain outside the evaluated scope.

## Model-proposed plans

The planner accepts a small operation vocabulary, ordered stages, named waypoints and a fixed verifier. These recorded cases exercised different compiler outcomes.

```mermaid
flowchart LR
    M["SmolLM2 proposes operation stages"] --> A["Gallery only"]
    M --> R["Gallery and library"]
    A --> X["Navigate → recover → observe → perceive"]
    X --> V["Compiled and executed · independent verification passed"]
    R --> D["Repeated operations across two attempts"]
    D --> S["Validation rejected the plans · no task submitted"]
```

[Inspect both proposals and compiled dependencies](https://thephysic.github.io/reliable-multimodal-agents/#plans) · [Planner evaluation and bounds](reports/planning.md)

## Quick start

With Docker Compose v2, Linux containers and Python 3.12+, run from the repository root.

```sh
python scripts/local.py up
python scripts/local.py token
```

Open **http://127.0.0.1:8088**, enter the local token, and run either example in **Deterministic** mode. The bundled corpus, numerical tools and RGB simulator run locally. One API, one worker and PostgreSQL used about **260 MiB** of combined container memory when idle after the demonstration. First-time builds pull dependencies and require additional headroom.

| Workspace | Try | Look for |
| --- | --- | --- |
| Evidence synthesis | “Compare SPRINT and ACCORD blood pressure outcomes and populations.” | A completed task, study comparison and evidence linked to source documents. |
| Indoor inspection | “Inspect the gallery and library for the red crate.” Select the detour scenario. | Verified locations, an alternate route, timestamped RGB frames and frame digests. |

Use `python scripts/local.py logs` for readiness and worker diagnostics. If port 8088 is occupied, run `python scripts/local.py up --port 8089`. `python scripts/local.py down` stops the demo and preserves its database volume. [Kubernetes, open-weight inference and recovery reproduction](docs/operations.md)

## Technical navigation

| Area | Start here |
| --- | --- |
| Durable scheduler and typed tools | [Runtime source](p8/runtime/) · [Contracts, leases and reconciliation](reports/runtime.md) |
| Scientific and embodied tools | [Research](p8/science/) · [Robot and perception](p8/embodied/) · [Generated plans](p8/planning/) |
| Model serving and evaluation | [Model gateway](p8/model/) · [Admission under load](reports/inference.md) · [SmolLM2 deployment](reports/chat.md) |
| Security and provenance | [Trust boundaries](reports/security.md) · [Public evidence and reproduction](docs/evidence.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) |
| Engineering lineage | [Original and reused work](docs/reuse.md) · [Independent app deployments](reports/portfolio.md) · [Contributing](CONTRIBUTING.md) |

Original software is available under the MIT license. Upstream material retains its respective terms. [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
