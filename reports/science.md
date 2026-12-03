# Scientific research workspace

A researcher can submit a question, compare study characteristics, trace a claim to a source passage, correct a study field and export a versioned dossier. The dossier can include a hypothetical trial simulation with its assumptions, synthetic rows and independently checked numerical results. A project groups related analyses. Researchers can attach expiring notes to completed tasks and opt into their use in later planning.

![Actual browser capture of a source passage under human review](../frontend/evidence/workspace.png)

## Execution and evidence

```mermaid
flowchart LR
    Q[Research question] --> P[Choose retrieval method]
    S[Registered source adapters] --> C[Pin source snapshot]
    P --> R[Rank documents]
    C --> R
    R --> E[Extract study evidence]
    E --> A[Compare endpoints and eligibility]
    T[Explicit simulation assumptions] --> G[Generate synthetic cohort]
    G --> N[Statistical analysis]
    A --> D[Assemble dossier]
    N --> D
    D --> V[Verify sources and recompute statistics]
    V --> H[Human annotations and export]
```

Deterministic execution uses a specified retrieval strategy. A single agent can choose keyword, biomedical-concept or hybrid search through the model gateway. In multi-agent mode a methodologist receives the retrieved study descriptions and selects the comparison dimension presented first. All paths retain required limitations and invoke the same verifier. The statistical workflow uses the selected diagnostic to quantify Monte Carlo precision or observed attrition. Neither decision changes the researcher's effect assumptions.

Three collection choices are available in the research form.

| Collection | Contents and provenance |
|---|---|
| SPRINT and ACCORD | Three PubMed-indexed reports and two ClinicalTrials.gov registrations, with versioned curated PICO characteristics, short results passages, publication notices and section references. The original SPRINT record includes an erratum link. |
| Exercise and hypertension | A second snapshot from a live search, containing three trial registrations and three articles with explicit open licenses. Ingestion uses source fields and abstract parsing. New records require no per-study numeric code. |
| Public discovery | Select exercise and hypertension, exercise and insomnia, or exercise and falls. Additional explicit public keywords go to the two allowlisted upstream APIs. The worker retains query URLs, retrieval time, source availability, record identifiers, source field or abstract hashes, short passages and applicable rights. Replaying this task uses its captured records. |

The live adapter retrieves at most three trial registrations and a first page of four publications, and filters publication rights and retraction or concern notices before importing. A partial upstream outage is labeled in the artifact. The additional real registry record NCT03957746 and previously unlisted publications exercise the same extraction and verification code used by live discovery. The packaged snapshot covers a single point in time. ClinicalTrials.gov third-party material can have separate rights. [European Bioinformatics Institute publication API](https://www.ebi.ac.uk/europepmc/webservices/rest/) · [ClinicalTrials.gov data API](https://clinicaltrials.gov/data-api/api) · [Registry usage terms](https://clinicaltrials.gov/terms-conditions)

The original benchmark's quantitative passage parser extracts reported hazard ratios and confidence intervals. Discovery extracts explicit named estimates when possible, keeps narrative passages when a quantitative field cannot be recognized, and treats registry endpoints as planned measurements. The verifier binds document, section, exact passage, structured quantity, population, outcome and supported statement against the pinned source. It reconstructs document selection, table fields and applicability notes. These checks cover a constrained representation. They do not establish the entailment of arbitrary prose or the completeness of the literature.

Review preserves the extracted record, reviewer identity, note, revision and source-claim checksum. A field correction also records the prior and replacement values. The comparison table can show the human-revised data alongside an audit trail. The API checks the current revision before accepting a review. Credentials remain in browser memory. Project notes are scoped to their workspace and linked source task.

The final verification step checks the submitted question, record limit, selected methods and requested simulation assumptions against the resulting dossier. A dossier missing its requested simulation fails verification. A researcher reading a reviewed export can replay its edits against the original study rows and check the source-claim checksums. These consistency checks establish what changed. Reviewer identity comes from the authenticated API transaction.

Historical rechecks use the recorded schema and statistical protocol. Schema 1 handled leading decimals and grouped numbers differently and indexed missing fields as the word “None.” Protocol 1 could recommend one evaluable participant per arm for a sufficiently large effect, even though the analysis requires two. New runs use schema 2 and protocol 2. Frozen regression dossiers from release commit `4a775c9` exercise these differences. A successful archival check establishes that the old calculation or extraction can be reproduced under its original rules.

New plans pin their evidence schema at retrieval, extraction and synthesis, and pin the statistical protocol before analysis. Workers interpret unversioned operations from the 0.1.1 release using that release's rules. The recovery regression resumes from an actual 0.1.1 registry-extraction checkpoint and verifies the resulting dossier. Numerical rechecks require the recorded NumPy and SciPy versions.

Discovery retains qualifying language in abstract passages, including wording that describes assumptions. It parses common grouped decimals, scientific notation and percentages, and leaves ambiguous numeric ranges as text. Live registry records preserve the reported enrollment type and full primary outcome. The older activity snapshot predates capture of the enrollment type. Unavailable sources, malformed upstream records and unmatched question terms appear in the evidence limits or coverage notes. A partial-evidence label identifies an incomplete search or lexical coverage gaps. Lexical coverage alone cannot establish that an endpoint was studied.

## Frozen retrieval and citation experiments

The ground truth fixes document-level relevance before running rankings. Eight answerable queries cover effects, specific identifiers, registered enrollment, subgroup eligibility and multi-study comparison. Three additional queries test abstention. The collection contains five records. The cutoff is three. Precision uses three as its denominator even when a method returns fewer records. Reciprocal rank, recall and nDCG are macro-averaged over the eight answerable questions.

| Method | Precision@3 | Recall@3 | MRR@3 | nDCG@3 | Correct empty retrievals |
|---|---:|---:|---:|---:|---:|
| BM25 | 0.4167 | 0.9375 | 0.7292 | 0.7764 | 2 / 3 |
| Biomedical concept overlap | 0.4167 | 0.9375 | 0.8750 | 0.8672 | 3 / 3 |
| Reciprocal-rank fusion | 0.4167 | 0.9375 | 0.7500 | 0.7928 | 2 / 3 |

A question about dementia in SPRINT retrieved related trial records despite the absence of supporting dementia outcomes. The workspace separately flags unmatched question terms, including dementia, for inspection. An elderly-subgroup question also ranked the parent trial too highly under hybrid retrieval. The concept method's lead on this small, topic-specific set warrants testing against a broader independent corpus. It uses a controlled term vocabulary. [Frozen judgments](../benchmarks/science/judgments.json) · [Per-question results and latencies](../benchmarks/science/results.json)

For each of five source records, the citation benchmark checks the original claim plus five mutations affecting quantity, document identity, assertion text, passage or population. The verifier accepted the five originals and rejected all 25 mutations. The benchmark measures deliberate corruption of supported structured claims. Independent adjudication on a wider set of human-authored scientific summaries remains open. [Citation cases](../benchmarks/science/results.json)

## Statistical analysis

The synthetic generator accepts explicit allocation size, two-sided significance level, seed, per-participant dropout probability and replicate count. A continuous design also requires the baseline mean, assumed mean difference, known common standard deviation and target power. Binary designs specify arm probabilities. Survival designs specify exponential hazards and an administrative censoring horizon. Outcomes can remain missing. A separate pseudorandom stream drives repeated trials.

| Design | Analyses |
|---|---|
| Continuous | Group means, standardized and raw mean difference, known-variance normal interval and test, analytical power, normal-approximation sample size, effect-size sensitivity and an independent least-squares contrast |
| Binary | Event counts, risk difference, Newcombe interval, two-sided Fisher exact test and empirical power |
| Time to event | Event indicators, administrative censoring, Kaplan–Meier survival at the horizon, two-sided log-rank test and empirical power |

With seed 17, 40 participants per arm, a hypothesized difference of 0.6, known SD of 1, baseline mean of 0 and dropout probability 0.1, the reference data had 35 observed outcomes in each arm. The observed difference was 1.005 with a 95% interval of 0.536–1.473. At alpha 0.05, 68 of 100 independent replicates rejected the null, giving estimated power 0.68 and a Wilson 95% Monte Carlo interval of 0.583–0.763. The normal approximation gave 49 enrolled participants per arm for 80% target power after dropout inflation. The dataset SHA-256 starts with `65ea089f39ac`. NumPy 2.5.5 and SciPy 1.18.1 produced these results. These synthetic assumptions support software validation and hypothetical design exploration.

A pinned Qwen2.5-0.5B-Instruct service and the numerical tools answered six predeclared arithmetic questions. Each model request offered four permuted values and allowed one constrained next-token selection, with no calculator. The model answered one correctly; the tools answered all six. The model selected a risk ratio of 2 where the question requested a risk difference of 0.2. This result describes the tested model, prompt, options and quantities. The per-case file records inputs, options, reference calculations, timings and token counts. [Arithmetic questions and measured results](../benchmarks/science/arithmetic-results.json)

## Reproduction

From the project root, activate its Python environment. Run the following checks.

```sh
python -m pytest -q tests/science
python -m benchmarks.science.evaluate --output /tmp/p8-retrieval.json
python -m benchmarks.science.arithmetic --endpoint http://127.0.0.1:18680 --output /tmp/p8-arithmetic.json
```

To capture new sources, run either command below with a new output path. Preserve prior snapshots used by benchmark judgments. A new source version requires review of those judgments.

```sh
python -m p8.science.sources --output /tmp/p8-pressure-sources.json
python -m p8.science.discovery --topic exercise_hypertension --output /tmp/p8-activity-sources.json
```

Build and run the frontend checks in `frontend` with `npm ci`, `npm run build` and `npm test`. Install the bundled Chromium using `npx playwright install chromium` or set `P8_BROWSER_CHANNEL=chrome` to use installed Chrome. Browser cases exercise review/export, reopening a completed analysis, mobile forms and project-memory selection against API fixtures. A separate live test uses a real application API and PostgreSQL worker. Supply `P8_BASE_URL` and the workspace token in `P8_BROWSER_TOKEN` to run it against a deployment. Alternatively, set `P8_TEST_DSN` to a loopback test database, then run `python -m tests.science.live_browser` from the project root. The local harness creates and removes a unique schema, uses an ephemeral credential, and checks project creation, dossier generation, annotation and note persistence. [Browser test](../frontend/workspace.spec.ts) · [Isolated database harness](../tests/science/live_browser.py)

In the workspace, select **Evidence synthesis**, enter a question and choose a collection. **Include a hypothetical trial analysis** opens the assumptions before submission. Follow a completed task into the comparison table, select a claim and inspect its passage. The **Correction target** selector distinguishes claim wording from a structured study field. **Export artifact** includes original evidence, reviewed fields, analysis assumptions, numerical results and revision history. Study counts in the original papers and the broader registry can differ. The interface preserves those distinctions.
