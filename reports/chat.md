# CPU chat backend and decision quality

The second model deployment runs HuggingFaceTB SmolLM2-360M-Instruct Q8_0 on llama.cpp. It uses the gateway’s OpenAI-compatible chat-completions path. P8’s first model deployment uses Qwen2.5-0.5B-Instruct under Transformers and scores individual option tokens on a GPU. Both services exercised the same domain decision contracts. Their weights, architectures, runtimes, prompts as rendered by the tokenizers, hardware and decoding mechanisms differ. The paired runs measure the configured systems as a whole.

The CPU model archive is 386,404,992 bytes at revision `593b5a2e04c8f3e4ee880263f93e0bd2901ad47f`. Its SHA-256 is `48ab3034d0dd401fbc721eb1df3217902fee7dab9078992d66431f09b7750201`. The model publisher identifies the license as Apache-2.0. The Compose service pins the official llama.cpp image digest, publishes only on loopback, mounts the verified model read-only, and caps its resources at two CPU cores and 1 GiB. The local model cache is excluded from Git. [Pinned weights](https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct-GGUF/tree/593b5a2e04c8f3e4ee880263f93e0bd2901ad47f) · [Upstream server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) · [Pinned deployment](../deployment/chat/compose.yaml)

## Reproduce

From the repository root, with project dependencies installed and Docker running, start the CPU server and check its model inventory.

```sh
python deployment/chat/fetch.py --download
docker compose -f deployment/chat/compose.yaml up -d
curl http://127.0.0.1:18682/v1/models
```

The deployment advertises `smollm2-360m-q8`. Set `P8_MODEL_BACKEND=chat`, `P8_MODEL_URL=http://127.0.0.1:18682`, and `P8_MODEL_ID=smollm2-360m-q8` on a host-based worker. For the two persistent inspection runs, also set `P8_DSN` to a dedicated demonstration PostgreSQL database. The probe creates a separate workspace for each invocation.

```sh
python -m deployment.chat.task_probe --scenario gallery --output gallery.json --image gallery.png
python -m deployment.chat.task_probe --scenario detour --output detour.json
```

For the paired model experiment, start the Qwen model deployment on its documented loopback port. The comparison program submits the identical cases to each server. Set `P8_CHAT_GRAMMAR` to `root ::= [A-L]` and rerun Compose to exercise grammar-constrained generation. Use the matching `--mode` label to identify each run in its output.

```sh
python -m deployment.chat.compare --mode unconstrained --output unconstrained.json
P8_CHAT_GRAMMAR='root ::= [A-L]' docker compose -f deployment/chat/compose.yaml up -d
python -m deployment.chat.compare --mode grammar --output grammar.json
docker compose -f deployment/chat/compose.yaml down
```

## Observations

| Case | Reference choice | SmolLM2 chat | Qwen label scoring |
| --- | --- | --- | --- |
| Blocked path, alternate route and healthy sensors | Reroute | Reroute | Reroute |
| Stale localization | Stop | Stop | Continue |
| No passage addresses the population | Abstain | Abstain | Publish |
| Passage available to verify a numerical claim | Verify | Guess | Verify |

All four free-generation chat replies passed strict option parsing. The grammar-constrained run preserved the same four choices. Both Qwen runs also returned four admissible choices. Each model made at least one incorrect admissible decision. The contract limits the operation the model can request. Environmental checks and source-based verification determine whether the operation can proceed and whether the task succeeded. This four-case sample supports case-level failure analysis. It has insufficient size to rank either model for general scientific or robotics use. [Unconstrained measurements](../deployment/chat/unconstrained-results.json) · [Grammar-constrained measurements](../deployment/chat/grammar-results.json)

A PostgreSQL-backed gallery task completed after the robot reached the inspection location and captured a verified frame. The alternate-route scenario reached the hall, discovered the barrier, and asked the chat model to choose a recovery action. SmolLM2 selected stop, leaving the original task unresolved. The verifier recorded failure. The isolated decision probe supplied an explicit description of the alternate route and healthy sensors. The runtime supplied its actual, shorter controller status. Both are retained so a reader can inspect that difference in context. [Completed task and camera receipt](../deployment/chat/gallery-result.json) · [Interrupted objective and safe termination](../deployment/chat/inspection-result.json)

![Verified gallery camera image showing the red rectangular crate](../deployment/chat/gallery.png)
