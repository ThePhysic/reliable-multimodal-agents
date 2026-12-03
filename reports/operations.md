# Kubernetes operation and failure recovery

The local kind cluster ran Kubernetes v1.33.1 with a PostgreSQL 17 StatefulSet, the React/FastAPI application, persistent export storage and independently scaled workers. The workers called a GPU-hosted Qwen service over the local Docker network. This deployment demonstrates local Kubernetes operation; GPU scheduling in Kubernetes and managed-cloud operation remain separate validation environments.

| Exercise | Observed result |
| --- | --- |
| Live model and verification | A worker called the pinned Qwen transformer and selected hybrid retrieval. The scientific verifier accepted the resulting research artifact. |
| Queue and scaling | Ten deterministic scientific and embodied workflows completed with one worker and again with two. The first measured run processed 3.27 tasks/s at one worker and 3.49 tasks/s at two. |
| Worker lost after external commit | The probe recorded one delivery in a separately committed ledger. Kubernetes terminated the lease-holding pod before the worker checkpointed the result. A replacement reconciled the receipt and the verifier found one delivery. The measured time from termination request to verified recovery was 17.66 s. |
| Failed model service | An unreachable operator-configured endpoint produced a failed task with an inference error. No verified artifact was published. |
| Invalid rollout | The intentionally missing image produced an ErrImagePull condition. Helm restored a serving revision. |
| Database outage | Stopping the test database caused API readiness to return 503 while liveness remained healthy. After storage reattachment the original research export retained its SHA-256 digest. |
| Resource exhaustion | A disposable container allocated 64 MiB under a 24 MiB memory limit. Kubernetes reported OOMKilled with exit code 137. |

Each queue trial uses the same ten tasks and captures per-worker cgroup memory and CPU counters. One short local run cannot isolate a general scaling factor. The recovery timer includes lease expiry, replacement scheduling, polling and verification. The ledger is an independent transaction in the controlled database; physical hardware has its own observable state and stopping requirements. The operation attempt count includes the replacement's reconciliation. The ledger measures actual deliveries. [Recorded workloads and failure traces](kubernetes-results.json)

For reproducible operation, the chart supplies resource limits, probes, bounded replicas, a service account with API token mounting disabled, scoped Secret references, PVCs and optional autoscaling. The Helm release history and task journal cover different parts of a rollback. Restoring a Kubernetes revision alone leaves external effects and persistent research records intact. The drill therefore reads and verifies the original artifact after service restoration. [Deployment and exercise commands](../docs/operations.md)

A subsequent release candidate ran with an authenticated Prometheus scraper. The release check created a project, submitted a research question and a detour inspection through the deployed HTTP API, reviewed a claim, exported both artifacts and checked both digests. Prometheus reported the application target up and returned its workflow counts. A Chromium test separately exercised the scientific dossier and review screens against the port-forwarded Kubernetes application. [Application and observer receipt](deployment-smoke.json) · [Executable release check](../scripts/deployed-smoke.py)
