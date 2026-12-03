# Architecture and execution contracts

The API turns an authenticated objective into a versioned, bounded plan. An operation that requires interpretation can call a model. Other operations retrieve documents, run statistical calculations, inspect pixels or ask a controller to navigate. The final verifier evaluates the outputs against the application's completion conditions. Both applications use the same runtime and PostgreSQL journal.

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

## Planning and authority

A plan declares its ordered steps, dependencies, role assignments and verifier. Each registered tool has a version, typed inputs and outputs, required permission, effect classification and an optional reconciliation function. The registry rejects missing dependencies, cycles, invalid references, unavailable operations and ill-formed input. Resolved inputs and actual results are checked again at invocation. A verifier must depend transitively on every step. The API derives domain authority from the authenticated member. Tool definitions and MCP endpoints come from operator configuration.

The deterministic baseline uses a fixed plan. The single-agent configuration uses a model for bounded decisions such as choosing a retrieval strategy. The coordinated configuration can add a methodologist who selects a comparison dimension after extraction or an embodied evidence specialist who can abstain. The model selects among admissible actions. A typed reference passes its actual selection to the next tool. Roles share one runtime and can exchange immutable results without independent deployments.

The embodied controller can expose a blocked route to a planning step. The next step can adapt or stop inside the remaining waypoint budget. At the runtime level, bounded plan replacement preserves previously completed steps and their inputs and pins the verifier. Worker leases fence journal writes. A tool calling an external system must also honor its operation identity and, where needed, its own fencing protocol. [Runtime measurements](runtime.md)

The inspection-planning CLI also accepts a graph authored by the deployed chat model. Its compiler binds the proposed stages to the original mission, permitted rooms, sensor tools and required outcome verifier. The stored task includes proposal provenance. A live one-room run produced and executed four planning stages. A two-room proposal that repeated operations exhausted its bounded retry budget and was rejected before dispatch. [Generated planning experiment](planning.md)

## Context, observations and evidence

Working context consists of the plan plus selected outputs from predecessor steps. PostgreSQL records the actual arguments, model choices, tool versions, timestamps, outputs and final verdicts for investigation and recorded replay. An image carries its capture time, frame, coordinates and digest. The camera benchmark supplies its reference labels only to the verifier. Researchers can attach an expiring annotation to a completed task in their project. Opt-in research plans retrieve up to three current annotations for the first planning decision. Source verification continues to use the run's scientific evidence. Deleting a note prevents future retrieval. Historical task records retain what was actually supplied during execution.

A reviewer can accept, correct or reject a claim. Optimistic revision checks prevent two edits from using the same base version. An export binds the task revision, artifact length and SHA-256 digest to a workspace-scoped file. The original completed operation and its source passage remain available.

## Interfaces and deployment

The API and workers use the same Python package. Workers can execute independent read operations concurrently and release the lease between batches. PostgreSQL provides the transactional state and dispatch queue. Shared volume storage holds exported artifacts in the local deployment. The API serves the compiled React application, paginated history, authenticated event streams and inspectable replay. Domain tools can be exercised independently through Python or the application API. The ROS 2 bridge uses separate controller and client processes for its transport experiment. The chart supports an operator-selected inference service.

The goal of a bounded decision menu is reviewability. The model can choose a poor candidate from that menu. Paired benchmarks and independent outcome checks quantify the resulting quality loss. Trusted tool handlers execute inside a restricted worker container. There is no runtime facility for launching arbitrary model-generated programs. [Security and trust boundaries](security.md)
