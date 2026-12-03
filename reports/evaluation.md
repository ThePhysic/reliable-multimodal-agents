# Agent architecture and context evaluation

Five fixed tasks cover evidence synthesis, a continuous-outcome power simulation and two indoor inspection objectives. Each configuration ran the same five tasks twice against PostgreSQL with a fresh task and workspace. Each domain independently checked the resulting artifact. Completion measures the submitted objective, subject to each verifier's documented coverage. These ten observations per configuration contain five distinct tasks.

| Configuration | Verified / attempts | Median task time (s) | Model or ranker calls | Tool calls, including decisions | Transformer input tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Deterministic | 10/10 | 0.260 | 0 | 54 | 0 |
| Single, local TF-IDF | 10/10 | 0.313 | 12 | 66 | 0 |
| Coordinated, local TF-IDF | 6/10 | 0.370 | 22 | 82 | 0 |
| Single, fixed Qwen | 10/10 | 0.821 | 12 | 66 | 1,292 |
| Coordinated, fixed Qwen | 10/10 | 1.367 | 22 | 82 | 2,680 |
| Single, routed | 10/10 | 0.698 | 12 | 66 | 1,092 |
| Coordinated, routed | 10/10 | 1.165 | 22 | 82 | 2,480 |

On these tasks, specialization with fixed Qwen added ten inference decisions without increasing verified completions. The route policy selected local text ranking for a recognizable study identifier in the retrieval menu, saving 200 input tokens in each architecture. The coordinated fixed-Qwen run had the largest median duration. Task success rates and input-token totals matched the previous release across all seven configurations. Timings include database operations, model admission, numerical work and verification. Each backend group ran sequentially on one workstation. The ordering and small task count limit timing comparisons. The deployment incurred local computation; no hosted-model price or power bill was measured. Raw per-task times, token counts, decisions and failed operation identities are available for cost analysis under a stated rate. [Frozen tasks](../benchmarks/platform/tasks.json) · [Raw architecture results](platform-comparison.json)

The call count measures dispatch attempts for the model decision tool. A single dispatch can make several HTTP requests while waiting for model capacity. The inference study counts these requests separately. All decision-tool dispatches in this workload returned receipts. Each transformer receipt included its input-token count. [Admission measurements](inference.md)

### Context ablation

Six independently specified decision labels cover stale pose, unsafe paths, missing evidence, incompatible outcomes, statistical diagnostics and sensor status. The Qwen 0.5B service scored only permitted menu labels. Supplying previous and current observations yielded **2/6** correct decisions from 656 input tokens; selecting current evidence yielded **1/6** from 591; retaining only historical context yielded **1/6** from 574. The small model often selected a plausible but incorrect action. A saved token and a well-formed choice establish neither task success nor factual support. Motion interlocks, numerical tools and source verification therefore operate outside the model. [Frozen context cases](../benchmarks/platform/context.json) · [Raw model decisions](context-results.json)

### Reproduce

Start a dedicated PostgreSQL database, install the project and run the pinned Qwen service. Set `P8_TEST_DSN` for the new database. Run the following commands from the repository root. They write new evidence to the ignored work directory.

```sh
python -m benchmarks.platform.compare --output .work/comparison.json
python -m benchmarks.platform.context --output .work/context.json
```

The domain benchmarks extend these paired cases with retrieval relevance judgments, altered citations, missing observations, route faults and independent vision classifiers. The runtime experiment isolates scheduling overlap and query-plan effects. The admission experiment tracks requests rejected under load, including failed decisions in its quality denominator. [Science](science.md) · [Embodied evaluation](embodied.md) · [Persistence and dispatch](runtime.md) · [Inference and admission](inference.md)
