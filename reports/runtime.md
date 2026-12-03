# Runtime architecture and recovery evidence

An accepted task contains a workspace, objective, versioned plan, authenticated permission set, deadline and cumulative operation budget. The application selects the verification policy. Each operation pins a tool version, named actor and side-effect class. A final verifier must depend transitively on every plan step and produce a typed boolean verdict. The worker marks success only after that verdict is durable. The same scheduler accepts plans compiled by deterministic policies, single agents and specialists.

## Execution and authority

```text
authenticated application -> validate plan + permissions -> p8_task and p8_operation
                                                            |
                  recorded outputs <- fenced checkpoint <- worker lease
                          |                                 |
                  next dependency batch              commit dispatch intent
                          |                                 |
                  final verifier                     approved tool invocation
                          |                                 |
                  completion event                   external receipt or uncertainty
```

The runtime validates plan size, dependency ordering, references, input fields, tool availability and authority. Pydantic validates resolved input and output values at dispatch. Per-role policies can narrow a task's permissions and cap specialist operations. Agent communication takes place through declared dependencies with recorded actor, source step, arguments, outputs and operation identifiers. The supervisor can submit a replacement plan between batches or after a recoverable failure. A replacement preserves completed steps, verifier policy, original authority and deadline. Cumulative operation and revision limits bound replanning.

PostgreSQL enforces unique workspace request keys and logical operation identities. Repeated identical submissions return the same task. Conflicting reuse returns an error. Workers claim ready tasks with row locks and `SKIP LOCKED`. Database time controls heartbeat renewal, deadlines and monotonic fences. Each task has one owner and a bounded batch of independent read-only tools. Consequential tools execute individually. Task cancellation fences workers and marks in-flight external effects uncertain. Workflows yield after a batch so another eligible task can run.

The worker commits intent before invoking an adapter. A replacement can repeat reads and pure computations. Idempotent adapters must implement stable operation keys downstream. For physical and external effects a replacement consults a reconciliation adapter. Missing or inconclusive receipts produce `requires_intervention`. A database fence protects the database. A real controller must also enforce its command validity, idempotency and interlocks at its own execution boundary.

Replay returns a transactionally consistent plan, operation journal and event history. It works with an empty tool registry. A fresh task performs fresh inference and receives new operation identities. Completed operation outputs serve as durable task memory. Workspace memory can retain references with version checks, explicit provenance and expiry. Removing a reference preserves the authoritative execution history. Observation timestamps, modality and provenance support domain-specific freshness checks.

Native tools run as trusted application code with typed arguments. This runtime exposes no general code interpreter or shell tool. The MCP adapter binds an operator-selected endpoint, tool name, effect classification, credentials and local schemas. It negotiates protocol version 2025-06-18, supports JSON and SSE replies, bounds transfer size and waits, and closes assigned sessions. Remote servers require HTTPS. Schema-valid remote or model output remains data until a domain verifier checks it. The local HTTP integration suite exercises both transport reply forms. [MCP transport specification](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)

## Process interruption experiment

Two PostgreSQL integration cases launch a separate worker process. A non-idempotent test controller commits a row through an independent database connection. It permits duplicate writes. Immediately after the commit the worker exits with code 77, before its tool call can return. The replacement waits for actual lease expiry. The test counts controller rows using the stable operation identity.

| Available recovery evidence | Task outcome | Dispatch intents for the effect | External effects |
|---|---|---:|---:|
| Independent lookup returns an exact receipt | Completed and verified | 1 | 1 |
| Controller provides no lookup | Requires intervention | 1 | 1 |

Additional integration cases exercise concurrent duplicate submissions, conflicting request keys, stale fences, cancellation, timeout, parallel reads, cross-workspace access, memory revisions, immutable checkpoints, failed verification and replay without adapters. Run against a disposable PostgreSQL database with `P8_TEST_DSN` set, then run `python -m pytest -q -p no:cacheprovider tests/runtime` from the repository root.

The follow-up PostgreSQL audit held a task row lock past lease expiry while its worker was waiting to checkpoint. The stale write was rejected after the lock released. Two further cases stopped a workflow between the uncertain-effect checkpoint and the batch commit. Both cancellation and deadline expiry preserved the original receipt error and yielded `requires_intervention`. Recovery compares arguments with the original dispatch using PostgreSQL JSONB equality. A normalized decimal exponent reconciled successfully. A changed boolean-to-number argument required intervention.

PostgreSQL can return `1e20` from a JSONB plan as the integer spelling `100000000000000000000`. The runtime requires Pydantic 2.12 or newer to validate that spelling for a strict float field. The platform deployment pins 2.12.5. An integer-valued field retains full integer precision, and a receipt whose integer differs by one still fails the database equality check. [Numeric contract and recovery tests](../tests/runtime/test_runtime.py)

Six workers running v0.1.1 exited immediately after journaling a scientific dispatch. The upgraded worker reclaimed all six leases, preserved the originally recorded arguments and completed all six workflows. The affected dispatches covered retrieval, extraction, synthesis, statistical analysis and both final verifiers. Each adapter declares the specific read-only defaults that were implicit in its old schema. The regression compares each restored input with its recorded digest and checks that changed parameters, missing preexisting fields and changed protocol pins fail recovery. [Captured inputs and prior outputs](../tests/runtime/v011-dispatch.json) · [PostgreSQL restart tests](../tests/runtime/test_v011_dispatch.py)

The HTTP decision gateway accepts up to 64 KiB of identity-encoded response data and checks the remaining task deadline during admission and receipt processing. The chat adapter requires one completed assistant choice and validates token counts. A live two-option probe asked “Choose the keyword retrieval method for this exact study identifier” and offered “Search exact study identifier” and “Expand synonyms”. The pinned Qwen deployment chose the expected keyword option using 82 input tokens and one output token. The SmolLM2 Q8 deployment chose the incorrect concept option using 86 input tokens and two output tokens. Both receipts passed transport and schema validation. This single case measures receipt compatibility and illustrates why the application still needs an outcome verifier.

## Dispatch query experiment

PostgreSQL 16.10 ran in a local Linux container. A temporary table contained 60,000 task headers, including 50 pending tasks and 100 running tasks with valid leases. The query selects the earliest eligible task using the production predicate and ordering. Each case used one warmup and seven measured `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` calls.

| Configuration | Query plan under Limit / LockRows | Median execution | Local buffer hits | Selected task |
|---|---|---:|---:|---|
| Primary key only | Sort, sequential scan | 19.380 ms | 443 | 59951 |
| Partial index on (updated_at, task_id) for running and pending records | Index scan | 0.078 ms | 3 | 59951 |

The seven baseline timings in milliseconds were 19.380, 16.341, 20.368, 17.461, 20.288, 19.162 and 28.589. Indexed timings were 0.076, 0.078, 0.064, 0.121, 0.080, 0.145 and 0.072. Temporary tables isolate this test from user records. The workload measures lookup under a mostly terminal population. Index write costs and heavily backlogged workloads require separate measurement.

## Bounded parallel orchestration

Four independent read adapters each waited 120 ms and returned an integer. A verifier checked the four values in their prescribed order. Both configurations used the same tool contracts, task and PostgreSQL instance. The experiment alternated configuration order across six repetitions and discarded each configuration's warmup. Timing covers claiming, dispatch, checkpointing, verification and the final empty poll. The test used transaction-scoped connections on a shared Windows development host with Docker Desktop.

| Maximum parallel reads | End-to-end samples in ms | Median | Verified tasks | Calls per task |
|---:|---|---:|---:|---:|
| 1 | 12418.954, 4767.198, 3485.418, 4730.591, 5635.006 | 4767.198 ms | 5/5 | 5 |
| 4 | 2991.280, 1615.621, 2956.190, 2507.202, 2683.723 | 2683.723 ms | 5/5 | 5 |

Polling and connection setup contributed substantial time on this host. Parallel reads also reduce the number of lease claims. These measurements cover fixed-delay reads and durable execution. They provide no measurement of model inference speed or independent worker throughput.

To repeat both experiments, set `P8_TEST_DSN` for an isolated database and `PYTHONPATH=.`, then run `python tests/runtime/measure_runtime.py`. The output includes each sample, query-plan node names, verified task counts and durable trace IDs.

## Operational limits

Workers and the database must share a compatible registry and schema. Process termination during a pure operation can repeat its computation and associated inference cost. Registered native adapters must honor their own timeouts, resource policy and controller contracts. A Python thread cannot preempt a blocked native library call. The database rejects stale checkpoints after lease loss or cancellation. An unresolved external outcome requires inspection of the authoritative external system. The measured kill tests exercise this specific dispatch window in a controlled environment.
