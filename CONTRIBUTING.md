# Development and verification

Changes to tool outputs, side effects or reconciliation semantics require a tool version change and a replay or recovery regression test. Preserve the verifier's independence from the component that produces the candidate result. Include the affected public workflow, measured outcome and limitations in a pull request. Report issues with the version, environment, expected outcome and a sanitized task trace.

Use the [local demo](README.md#quick-start) or the [Kubernetes guide](docs/operations.md). For tests, set `P8_TEST_DSN` to a disposable PostgreSQL database. The full workflow runs Python tests, reports coverage, checks JavaScript formatting, audits package dependencies and tests both browser experiences.

```sh
python -m pip install -r deployment/requirements.txt pytest pytest-cov ruff
ruff check --select E9,F63,F7,F82 p8 scripts benchmarks tests
python -m pytest --cov=p8
python scripts/build-evidence.py
npm --prefix frontend ci
npm --prefix frontend run format:check
npm --prefix frontend run build:explorer
npm --prefix frontend run test:explorer
```

Install the declared Chromium build with Playwright before browser tests. Keep credentials, model weights, third-party corpora and unsanitized recordings outside source control. Preserve original measurements and identify any new run separately. Check source rights before adding a field to the [public evidence projection](docs/evidence.md).
