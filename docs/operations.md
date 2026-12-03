# Reproduce the local deployment

The following commands target a disposable single-node kind cluster. Use Docker with Linux containers, kubectl, Python 3.12, Node 24 and enough memory for PostgreSQL and two scientific workers. Run from the repository root. The development token and cluster configuration are kept in the ignored `.work/` directory. The Helm chart expects a pre-created Secret. Its bootstrap program generates separate database administrator and application passwords and a random researcher login.

```powershell
.\scripts\install-cluster-tools.ps1
.\.work\bin\kind.exe create cluster --name p8 --kubeconfig .work/kubeconfig --wait 180s
kubectl --kubeconfig .work/kubeconfig create namespace p8
py -3.12 scripts/bootstrap-secret.py --kubeconfig .work/kubeconfig
docker build --provenance=false -t p8-platform:0.1.2 .
.\.work\bin\kind.exe load docker-image p8-platform:0.1.2 --name p8
.\.work\bin\helm.exe upgrade --install p8 deployment/helm/p8 --kubeconfig .work/kubeconfig -n p8 --wait --timeout 6m
kubectl --kubeconfig .work/kubeconfig -n p8 port-forward service/p8-api 8080:8080
```

On Linux, use the same kind, kubectl and Helm arguments with the corresponding Linux executables. Open `http://localhost:8080` and enter the token from `.work/token`. Port forwarding limits the demonstration to the local machine. Configure TLS termination, identity provisioning, storage backups, and service monitoring before exposing a deployment to other users.

### Open-weight inference

The default chart selects a local TF-IDF capability ranker. For transformer inference build the model image below. An existing pinned Hugging Face snapshot can be mounted read-only at `/model` with `P8_MODEL_PATH=/model`; the server verifies the file digests. Without a mount, the server downloads the specified Qwen revision into its writable cache. Use the GPU flag where the Docker NVIDIA runtime is installed. The same server runs on CPU with a longer startup time.

```powershell
docker build -f deployment/models/Dockerfile -t p8-qwen:0.1.2 .
docker run -d --name p8-qwen --network kind --gpus all --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp:rw,size=2g -p 127.0.0.1:18680:8000 p8-qwen:0.1.2
curl.exe http://127.0.0.1:18680/ready
$modelAddress = docker inspect --format '{{.NetworkSettings.Networks.kind.IPAddress}}' p8-qwen
.\.work\bin\helm.exe upgrade p8 deployment/helm/p8 --kubeconfig .work/kubeconfig -n p8 --reuse-values --set model.backend=transformers --set-string "model.url=http://${modelAddress}:8000" --set-string model.id=Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf67be50417f59c2c2f167def9a775 --wait
```

A compatible chat service can be configured through `P8_MODEL_BACKEND=chat`, `P8_MODEL_URL`, `P8_MODEL_ID` and the worker-only `P8_MODEL_KEY` environment variable. Only the operator configures endpoints and provider credentials. The reference GPU server is on the local Docker network. The Kubernetes workers call it over HTTP.

The independent CPU deployment uses llama.cpp and SmolLM2. Its model download, digest verification, Docker Compose configuration and completed inspection receipts are documented in the [chat backend report](../reports/chat.md).

### Authenticated monitoring

Create an observer credential and enable the Prometheus deployment. The application serves metrics only when configured with the observer digest. Researcher tokens and the Prometheus observer have separate permissions.

```powershell
py -3.12 scripts/bootstrap-observer.py --kubeconfig .work/kubeconfig
.\.work\bin\helm.exe upgrade p8 deployment/helm/p8 --kubeconfig .work/kubeconfig -n p8 --reuse-values --set monitoring.enabled=true --wait
kubectl --kubeconfig .work/kubeconfig -n p8 port-forward svc/p8-monitor 9090:9090
```

In the local Prometheus query interface, use `p8_tasks` to inspect queue states and `p8_operation_attempts` to inspect dispatch activity. The model metrics count completed decision outputs, reported input tokens and elapsed decision time. `p8_model_unmetered_calls` counts completed non-lexical decisions with missing token counts. Failed attempts may also incur inference cost. Task-level evidence and event payloads remain in the authenticated API.

### Exercise recovery

Enable the operator-only ledger probe on the dedicated `kind-p8` cluster. The exercise intentionally interrupts a worker, tests model and database unavailability, exceeds a disposable pod's memory limit, and rolls back a failed deployment. It also verifies an artifact digest after recovery and compares queue throughput with one and two workers. Use an idle demonstration cluster. Workload generation and scale changes affect the namespace. The probe uses a separate PostgreSQL transaction to model an externally committed effect.

```powershell
.\.work\bin\helm.exe upgrade p8 deployment/helm/p8 --kubeconfig .work/kubeconfig -n p8 --reuse-values --set recoveryProbe=true --wait
.\.venv\Scripts\python.exe scripts/cluster-exercise.py --output .work/cluster-results.json
```

Inspect task events through the authenticated API. The API exposes `/live`, `/ready` and Prometheus-format aggregate workflow counts at `/metrics`. Inspect worker logs and pod events to correlate lease holders with the workload. The database PVC retains application state across pod replacement. Application exports are written atomically to a separate workspace-scoped PVC. The local chart uses single-node ReadWriteOnce storage. For multiple nodes use shared object storage or storage with appropriate access modes. HPA requires a working Kubernetes metrics API. Worker replica limits and model admission control bound concurrency.

For releases, render the chart, run the PostgreSQL and authentication suites, rebuild the frontend, exercise a representative task on each application, and verify the specific image digest. Restore the previous Helm revision on deployment failure and check task state and artifact integrity. Export needed research data before retiring a disposable cluster.

Schema upgrades run under PostgreSQL transaction locks. Runtime and applications have separate ordered histories in `p8_schema_history`. A fresh installation applies all versions. An installation with the original unversioned tables adopts its existing rows and adds the task context column. A worker that sees a schema version newer than its implementation stops during initialization. Check compatibility before choosing a rollback revision.

Version 0.1.2 binds review and export revisions to the final successful verifier operation. On a v0.1.1 installation, drain submissions, reviews and exports while upgrading the API and workers together. Preserve a database backup if you need to roll back across this migration. The migration retains historical rows with uncertain provenance and leaves them outside the current revision history. An export with a damaged file or inconsistent manifest can be reconstructed from the authoritative artifact.
