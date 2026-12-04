# Model admission, latency and verified decisions

The local Qwen2.5-0.5B-Instruct deployment served 54 measured planning requests with a single inference slot on an RTX 4060 Laptop GPU. Client concurrency of two yielded the highest throughput. Raising concurrency to four increased admission rejections from 8 to 18 and gateway p95 latency from 867 to 2,644 ms. Every submitted request ultimately received a decision.

| Concurrent clients | Correct / submitted | HTTP attempts / 429 responses | Model calls | Gateway p50 / p95 | Server p50 / p95 | Submitted requests/s |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 12/18 | 18 / 0 | 18 | 428.4 / 473.8 ms | 83.3 / 89.8 ms | 2.308 |
| 2 | 12/18 | 26 / 8 | 18 | 454.9 / 867.5 ms | 64.7 / 89.6 ms | 3.145 |
| 4 | 12/18 | 36 / 18 | 18 | 686.6 / 2643.7 ms | 73.6 / 88.3 ms | 2.252 |

The workload used six frozen two-option decisions covering observation freshness, reconciliation, evidence, retrieval, statistics and artifact selection. Each option menu was shuffled once with seed 182407. Each concurrency group received the same cases and menus in matched order. The harness randomized concurrency-group order across three repetitions and discarded two initial warmup calls. The same model revision, tokenization, constrained first-token decision rule, server and retry policy served every configuration. No tools were dispatched by these decisions. [Workload, reference choices and measurement code](../benchmarks/inference/admission.py) · [Raw requests, server timing and GPU samples](../benchmarks/inference/local-qwen.json)

## Timing boundaries and resource use

Server time covers chat-template construction, tokenization, transfer to the GPU, a single causal-model forward pass, constrained label selection and scalar retrieval. Kernel-only timing was outside this experiment. Gateway time also includes creation of the HTTP client, serialization, network, admission backoff, receiving the response and validating the choice. Gateway percentiles include exhausted requests. Server percentiles use successful model executions. Throughput divides submitted requests, including failures, by total batch wall time. PostgreSQL task execution, durable checkpoints and downstream tools add work beyond this decision path. The runtime study measures a complete verified workflow using controlled read-tool latencies. [Whole-workflow orchestration measurements](runtime.md)

The pinned revision was `7ae557604adf67be50417f59c2c2f167def9a775`. A half-second GPU sampler captured 44 device-wide observations, including warmup. Each reported 1,565 MiB of memory use. GPU utilization ranged from 3% to 80%, with median 12%. These figures include other device activity and the driver's sampling interval. The Windows client used loopback HTTP to the GPU-backed Linux container `p8-qwen-local` on Docker Desktop.

| Concurrent clients | Accounted input + output tokens | Model calls per verified correct decision | Tokens per verified correct decision |
|---:|---:|---:|---:|
| 1 | 1641 | 1.500 | 136.750 |
| 2 | 1641 | 1.500 | 136.750 |
| 4 | 1641 | 1.500 | 136.750 |

Token totals count the tokenized prompt and one scored label per accepted request. Admission rejections consume HTTP attempts and waiting time. Electricity use and provider charges were outside this measurement. At each concurrency level the model incorrectly selected movement using expired observations and redispatch after a missing acknowledgment. These two errors illustrate why the controller enforces observation freshness and operation reconciliation independently of model choice. Six distinct cases cannot establish general model quality.

## Reproduction and failure checks

Start the pinned Qwen model service and point the benchmark at its base URL. From the repository root, with the project installed or `PYTHONPATH=.` set, run:

```sh
python benchmarks/inference/admission.py --endpoint http://127.0.0.1:18680 --gpu --output local-qwen.json
```

The optional GPU sampler requires `nvidia-smi`. The benchmark times each real HTTP transport attempt through response stream closure, and retains at most 64 KiB of the forwarded body to read the server timer. Incomplete measurement records fail the run. A chunked HTTP regression peer independently counts requests and checks that the benchmark observes the initial rejection, retry and successful server timings. A separate test exercises provider errors, per-request retry limits and concurrent progress. [Benchmark regression test](../tests/runtime/test_inference_benchmark.py) · [Gateway admission regression test](../tests/runtime/test_gateway_admission.py)
