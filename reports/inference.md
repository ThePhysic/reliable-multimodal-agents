# Model admission, latency and verified decisions

The local Qwen2.5-0.5B-Instruct deployment served 54 measured planning requests with a single inference slot on an RTX 4060 Laptop GPU. Client concurrency of two yielded the highest throughput in this workload. Increasing concurrency to four exhausted the admission retry budget for three requests and reduced the number of correct decisions returned.

| Concurrent clients | Correct / submitted | HTTP attempts / 429 responses | Model calls | Gateway p50 / p95 | Server p50 / p95 | Submitted requests/s |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 12/18 | 18 / 0 | 18 | 518.6 / 570.6 ms | 84.7 / 100.2 ms | 1.901 |
| 2 | 12/18 | 21 / 3 | 18 | 599.7 / 971.1 ms | 87.1 / 138.6 ms | 2.760 |
| 4 | 9/18 | 39 / 24 | 15 | 821.0 / 2867.2 ms | 89.8 / 127.4 ms | 2.110 |

The workload used six frozen two-option decisions covering observation freshness, reconciliation, evidence, retrieval, statistics and artifact selection. Each option menu was shuffled once with seed 182407. Each concurrency group received the same cases and menus in matched order. The harness randomized concurrency-group order across three repetitions and discarded two initial warmup calls. The same model revision, tokenization, constrained first-token decision rule, server and retry policy served every configuration. No tools were dispatched by these decisions. [Workload, reference choices and measurement code](../benchmarks/inference/admission.py) · [Raw requests, server timing and GPU samples](../benchmarks/inference/local-qwen.json)

## Timing boundaries and resource use

Server time covers chat-template construction, tokenization, transfer to the GPU, a single causal-model forward pass, constrained label selection and scalar retrieval. Kernel-only timing was outside this experiment. Gateway time also includes creation of the HTTP client, serialization, network, admission backoff, receiving the response and validating the choice. Gateway percentiles include exhausted requests. Server percentiles use successful model executions. Throughput divides submitted requests, including failures, by total batch wall time. PostgreSQL task execution, durable checkpoints and downstream tools add work beyond this decision path. The runtime study measures a complete verified workflow using controlled read-tool latencies. [Whole-workflow orchestration measurements](runtime.md)

The pinned revision was `7ae557604adf67be50417f59c2c2f167def9a775`. A half-second GPU sampler captured 51 device-wide observations, including warmup. Reported memory use ranged from 1,542 to 1,550 MiB. GPU utilization ranged from 3% to 79%, with median 9%. These figures include other device activity and the driver's sampling interval. The Windows client used loopback HTTP to the GPU-backed Linux container `p8-qwen-local` on Docker Desktop.

| Concurrent clients | Accounted input + output tokens | Model calls per verified correct decision | Tokens per verified correct decision |
|---:|---:|---:|---:|
| 1 | 1641 | 1.500 | 136.750 |
| 2 | 1641 | 1.500 | 136.750 |
| 4 | 1361 | 1.667 | 151.222 |

Token totals count the tokenized prompt and one scored label per accepted request. Admission rejections consume HTTP attempts and waiting time. The experiment records no measured electricity use or provider invoice. At concurrency four, three requests received four consecutive rate limits. The gateway returned unavailability and supplied no substitute decision. At all concurrency levels, accepted answers incorrectly selected movement using expired observations and redispatch after a missing acknowledgment. These two errors illustrate why the controller enforces observation freshness and operation reconciliation independently of model choice. Six distinct cases cannot establish general model quality.

## Reproduction and failure checks

Start the pinned P8 model service and point the benchmark at its base URL. From the P8 root, with the project installed or `PYTHONPATH=.` set, run:

```sh
python benchmarks/inference/admission.py --endpoint http://127.0.0.1:18680 --gpu --output local-qwen.json
```

The optional GPU sampler requires `nvidia-smi`. The benchmark records transport timings by instrumenting the real HTTP client's POST method inside the benchmark process. It performs fresh inference for every accepted request. The live HTTP regression test independently exercises transient admission and provider errors, terminal invalid requests, per-request retry limits and concurrent progress of unrelated work. [Admission regression test](../tests/runtime/test_gateway_admission.py)
