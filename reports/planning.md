# Model-generated inspection plans

The planning CLI gives the deployed chat model a mission and an operation vocabulary. The model returns a JSON graph of concurrent stages. Its output determines the operation order, the barriers between stages, and which waypoints receive recovery steps. The runtime executes accepted stages through its standard PostgreSQL worker. This entry point uses the existing simulator, typed tools and independent inspection verifier.

## Recorded execution

For “Inspect the gallery for the red crate,” SmolLM2-360M Q8 generated four stages on its first attempt.

```json
{
  "stages": [
    ["navigate gallery"],
    ["recover gallery"],
    ["observe gallery"],
    ["perceive gallery"]
  ],
  "verifier": "embodied.verify"
}
```

The actual controller encountered the blocked hall–gallery edge. The generated recovery step consumed that receipt and reached the gallery through the library and studio. The camera returned a location-tagged image, the perception tool reported the crate, and the verifier checked the reconstructed trajectory, frame and scene label. PostgreSQL recorded six completed operations including intent binding and final verification. The proposal used 214 input tokens, 47 generated tokens and 5.422 seconds of model-request time in this run. The trace contains the response, its digest, the exact executable plan, operation identities and the final evidence. [Completed plan and trace](planning-inspection.json)

For “Inspect the gallery and library for the red crate,” the same model repeated operations and placed dependent work in a concurrent stage. The validator rejected the first proposal. The bounded retry requested a serial schedule. The second proposal still repeated navigation to the library and omitted its required perception step. The planner stopped after two proposals, with no task submission. This failure shows why structural decoding, semantic validation, and outcome verification have separate jobs. These two instances provide execution evidence and a failure example. A representative success rate for generated plans needs a larger held-out benchmark. [Rejected proposals and recorded outcome](generated-plan.json)

## Binding and budgets

A server-authored parser binds target, scene, and destination order to the original request. The model can schedule only simulator operations for those destinations. It can place perception of one captured frame in the same stage as subsequent navigation when neither needs the other’s output. It can also serialize that work. Tests compile both choices and check that the resulting dependency graphs differ.

The compiler rejects malformed or duplicated fields, unsupported tools and destinations, changed verification, repeated or missing operations, invalid prerequisites and terms outside the original mission. It derives actual tool arguments and references from previous typed receipts. An immutable initial robot state starts the first operation. The model never supplies raw controller commands or tool arguments. The registry also checks the compiled graph, tool versions at submission, resource budgets, verifier reachability and scoped permissions. All permitted bindings must be pure simulation tools. A changed side-effect classification fails compilation.

The operator can set a maximum of 14 steps, including intent and verification, one to three proposal attempts, and a shared planning/execution deadline of up to 120 seconds. The model request caps generated tokens and bounds response bytes. A rejected candidate can trigger another model call within the original deadline. On acceptance the database stores the raw proposal, response and request digests, model identity, token counts and prior rejection reasons with the executable plan. Retrying work from a checkpoint consumes the persisted plan. The requested CLI output captures rejected proposals as well as accepted execution traces.

## Reproduce

A repeat run against the local SmolLM2-360M Q8 service generated the single-gallery detour plan in 1.734 seconds. PostgreSQL recorded six completed operations and the verifier confirmed the inspection. Additional regression cases require distinct waypoints, bind the mission before sending a model request, enforce the serial retry schema even when a provider returns a concurrent stage, and reject malformed provider envelopes. The CLI caps displayed proposal text at 2,200 characters and records a digest and truncation flag.

Start the CPU model with the default configuration from the chat deployment guide. Set `P8_MODEL_BACKEND=chat`, `P8_MODEL_ID=smollm2-360m-q8`, `P8_MODEL_URL=http://127.0.0.1:18682`, and `P8_DSN` to a dedicated PostgreSQL demonstration database. The planner supplies its JSON schema with each request. The CLI creates an isolated workspace and writes its JSON receipt even when a proposal is rejected. [CPU model deployment](chat.md)

```sh
python -m p8.planning "Inspect the gallery for the red crate" --scenario detour --timeout 120 --output completed.json
python -m p8.planning "Inspect the gallery and library for the red crate" --scenario detour --timeout 120 --output two-room.json
```

For regression coverage, point `P8_TEST_DSN` at a test PostgreSQL instance and run `python -m pytest -q tests/planning`. The suite verifies compilation, required evidence, original goals, scoped capabilities, deadline exhaustion, changed verifiers, changed tool authority and database-backed execution. The CLI is for a trusted operator or SDK integration. The authenticated web submission API continues to offer its application-specific workflows. [Compiler and contracts](../p8/planning/inspection.py) · [Generation and submission](../p8/planning/generate.py) · [Regression tests](../tests/planning/test_generated.py)
