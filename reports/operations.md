# Kubernetes operation and failure recovery

The v0.1.2 recovery drill used implementation commit `5b987f2`. The deployed worker reported Pydantic 2.12.5 and FastAPI 0.115.12. All 43 Python, SQL and data files under `p8/` matched the checkout after normalizing line endings. The combined SHA-256 was `98bf96c08320011880f176ad698e1bee77a74b5c50b197b09876f4cb05e81759`, computed over each sorted relative path, a zero byte and the 32-byte file digest. The operational receipt records the image ID reported by Kubernetes.

The local kind cluster ran Kubernetes v1.33.1 with a PostgreSQL 17 StatefulSet, the React/FastAPI application, persistent export storage and independently scaled workers. The workers called a GPU-hosted Qwen service over the local Docker network. This deployment demonstrates local Kubernetes operation; GPU scheduling in Kubernetes and managed-cloud operation remain separate validation environments.

| Exercise | Observed result |
| --- | --- |
| Live model and verification | A worker called the pinned Qwen transformer and selected hybrid retrieval. The scientific verifier accepted the resulting research artifact. |
| Queue and scaling | Ten deterministic scientific and embodied workflows completed with one worker and again with two. The v0.1.2 exercise processed 3.91 tasks/s with one worker and 7.39 tasks/s with two. |
| Worker lost after external commit | The probe recorded one delivery in a separately committed ledger. Kubernetes terminated the lease-holding pod before the worker checkpointed the result. A replacement reconciled the receipt and the verifier found one delivery. The measured time from termination request to verified recovery was 15.44 s. |
| Failed model service | An unreachable operator-configured endpoint produced a failed task with an inference error. No verified artifact was published. |
| Invalid rollout | The intentionally missing image produced an ErrImagePull condition. Helm restored a serving revision. |
| Database outage | Stopping the test database caused API readiness to return 503 and the number of ready workers to fall to zero. API liveness remained healthy. Once the database and workers recovered, the original research export retained its SHA-256 digest. |
| Resource exhaustion | A disposable container allocated 64 MiB under a 24 MiB memory limit. Kubernetes reported OOMKilled with exit code 137. |

Each queue trial uses the same ten tasks and captures per-worker cgroup memory and CPU counters. One short local run cannot isolate a general scaling factor. The recovery timer includes lease expiry, replacement scheduling, polling and verification. The ledger is an independent transaction in the controlled database; physical hardware has its own observable state and stopping requirements. The operation attempt count includes the replacement's reconciliation. The ledger measures actual deliveries. [Recorded workloads and failure traces](kubernetes-results.json)

For reproducible operation, the chart supplies resource limits, probes, bounded replicas, a service account with API token mounting disabled, scoped Secret references, PVCs and optional autoscaling. The Helm release history and task journal cover different parts of a rollback. Restoring a Kubernetes revision alone leaves external effects and persistent research records intact. The drill therefore reads and verifies the original artifact after service restoration. [Deployment and exercise commands](../docs/operations.md)

After the v0.1.2 upgrade and recovery drill, the research export at revision 1 and the inspection export at revision 0 from the v0.1.1 release check retained their original bytes and SHA-256 digests. The same HTTP check then created a project, submitted a new research question and a detour inspection, reviewed a claim and verified both new exports. Prometheus reported the application target up. Chromium also completed the research review and export workflow against this port-forwarded Kubernetes deployment. [Application and observer receipt](deployment-smoke.json) · [Executable release check](../scripts/deployed-smoke.py)
