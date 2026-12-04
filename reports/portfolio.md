# Independent application deployments

Two existing model-serving applications were deployed from a shared Compose configuration and exercised over HTTP on December 3, 2026 UTC. Each retains its own source repository, model release, data pipeline and application interface. This repository contributes deployment configuration, release identity checks, source-fixture checks and fresh request records. The separately documented scientific workspace supplies a third identifiable application when exercised on Kubernetes.

| Project | Interface and input | Fresh result | Deployment resources |
|---|---|---|---|
| Multimodal Video Intelligence | Eight real 64 × 64 RGB frames from the KTH walking recording for person 18, scene 4. CPU ONNX Runtime action classifier. | Returned walking with probability 0.999606. The publisher labels the clip walking. | Linux/amd64 Docker Desktop, 1 CPU, 1,536 MiB ceiling, 96 processes |
| Visual Inspection Deep Learning | 300 × 300 PCB candidate patch from the released training-set smoke fixture. FastAPI serves a fine-tuned SSDLite detector on CPU. | Returned missing copper with 0.879 IoU against the single annotated box. It also reported a spurious-copper defect absent from the annotation. | Linux/amd64 Docker Desktop, 1 CPU, 1,280 MiB ceiling, 96 processes, read-only model bundle |

Both containers passed their model readiness probes. The verifier checked the input digest and model identity on the prediction response. Both services bound only to host loopback with all Linux capabilities dropped and privilege escalation disabled. The JSON records include full probability or detection outputs, timestamps and timing. Each request used one fixture. These runs measure serving integration; quality evaluation across a held-out dataset belongs to each upstream study. [Video result](../deployment/portfolio/video-result.json) · [PCB result](../deployment/portfolio/pcb-result.json)

## Release identities

| Application | Cached Linux image ID | Served model identity |
|---|---|---|
| Video | `sha256:b69cfc8a41312b2f6d46d53a5d685655bac6263ad8d1ce268165cef87e443050` | `d4e5d6775ade8b26380c3777674c432524b3d3182f1e315920902aa3ae5619d0` |
| PCB | `sha256:881786421f21460d07338cdd16a8c8c13245d7a01549dc4094db3fc1d03a8720` | `9037234654bcc190f6f5dd8cda07e70a119ba19b139b2b99118f4d9f27d7e05e` |

The Multimodal Video Intelligence checkout was `a230a7e87325f2df19661039d3498c6892dd4661`. The PCB checkout was `badae041458688f8743ce6d6f433f01a13451d0e`. The PCB service source, Dockerfile, pinned model bundle and fixture trees had no differences from public commit `399a8da7407689a0ffd7dc9bde074600dd8dcbcc`. Image IDs identify the actual local deployments independently of source checkout history. Upstream retains model licenses, original data attribution and study limitations. Hao Yan and Fujian Polytechnic Normal University provide the PCB-IND fixture under CC BY 4.0. [Video project release and reproduction](https://github.com/ThePhysic/multimodal-video-intelligence/blob/a230a7e87325f2df19661039d3498c6892dd4661/docs/reproduce.md) · [PCB release and reproduction](https://github.com/ThePhysic/visual-inspection-dl/blob/399a8da7407689a0ffd7dc9bde074600dd8dcbcc/README.md)

## Reproduction

Check out both upstream projects at the public commits above as siblings of this repository. Follow the upstream video corpus acquisition and build instructions to materialize the original KTH frames under its ignored `work/frames` directory. The PCB fixture and model bundle are present in its checkout. Alternatively set `P3_REPO` and `PCB_REPO` to absolute checkout paths. Set `P3_IMAGE` and `PCB_IMAGE` to reuse trusted, locally built images, or build the upstream Dockerfiles. The upstream video image contains GPU libraries and can require substantial build storage even when serving ONNX on the CPU.

From the repository root, with Docker Compose and the project Python environment available, run:

```sh
docker compose -f deployment/portfolio/compose.yaml up --build --detach --wait
python deployment/portfolio/verify.py video ../multimodal-video-intelligence
python deployment/portfolio/verify.py pcb ../visual-inspection-dl
docker compose -f deployment/portfolio/compose.yaml down
```

For the measured run, Compose used cached images with `--no-build --pull never`. The verifier accepts `--output` for a fresh JSON record and `--port` for an alternate published port. Each service can also be started by its own Compose service name. This repository stores the release identities and observed results. Media and weights remain in their respective projects.
