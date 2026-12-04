import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { InspectionResult, SimulationResult } from "../src/results";
import type { Inspection, Simulation } from "../src/types";
import data from "./generated/evidence.json";
import "../src/style.css";
import "./explorer.css";

const repo = "https://github.com/ThePhysic/reliable-multimodal-agents";
const sections = [
  ["recovery", "Worker recovery"],
  ["research", "Research"],
  ["inspection", "Robot inspection"],
  ["plans", "Generated plans"],
  ["measurements", "Measurements"],
] as const;
type Section = (typeof sections)[number][0];
const section = () =>
  sections.find(([id]) => location.hash === "#" + id)?.[0] ?? "recovery";
const label = (key: string) => key.replaceAll("_", " ");
const rounded = (value: number) => Number(value.toFixed(3));

function Identity({
  id,
  hash,
  verifier,
}: {
  id: string;
  hash?: string;
  verifier?: string;
}) {
  return (
    <dl className="identity">
      <div>
        <dt>Recorded task</dt>
        <dd>
          <code>{id}</code>
        </dd>
      </div>
      {verifier && (
        <div>
          <dt>Verifier operation</dt>
          <dd>
            <code>{verifier}</code>
          </dd>
        </div>
      )}
      {hash && (
        <div>
          <dt>Original export SHA-256</dt>
          <dd>
            <code>{hash}</code>
          </dd>
        </div>
      )}
    </dl>
  );
}

function Recovery() {
  const { recovery } = data;
  const [done, setDone] = useState(true);
  const snapshot = done ? recovery.after : recovery.before;
  return (
    <>
      <h2>Worker loss after external commit</h2>
      <p>
        A worker committed one delivery in an independent PostgreSQL
        transaction. Kubernetes terminated its pod before it could checkpoint
        the receipt. A replacement took the lease and reconciled that same
        operation.
      </p>
      <div className="metrics">
        <div>
          <strong>{recovery.after.deliveries[0]}</strong>
          <span>External delivery</span>
        </div>
        <div>
          <strong>{recovery.seconds_until_verified.toFixed(2)} s</strong>
          <span>Termination request to verification</span>
        </div>
        <div>
          <strong>{recovery.after.status}</strong>
          <span>Final task state</span>
        </div>
      </div>
      <div className="choices" aria-label="Recorded checkpoint">
        <button aria-pressed={!done} onClick={() => setDone(false)}>
          Before pod termination
        </button>
        <button aria-pressed={done} onClick={() => setDone(true)}>
          After reconciliation
        </button>
      </div>
      <section className="panel">
        <h3>{done ? "Replacement worker" : "Original worker"}</h3>
        <table>
          <thead>
            <tr>
              <th scope="col">Operation</th>
              <th scope="col">Journal state</th>
              <th scope="col">Attempts</th>
            </tr>
          </thead>
          <tbody>
            {snapshot.operations.map((op) => (
              <tr key={op.step_id}>
                <td>{op.step_id}</td>
                <td>{op.status}</td>
                <td>{op.attempts}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {done && (
          <ol className="event-list">
            {recovery.events.map((e, i) => (
              <li key={i}>
                <b>{label(e.kind)}</b> {e.step && <code>{e.step}</code>}{" "}
                {e.fence !== undefined && <span>Fence {e.fence}</span>}{" "}
                {e.reconciled && <span>Reconciled receipt</span>}{" "}
                {e.operation_id && <small>{e.operation_id}</small>}
              </li>
            ))}
          </ol>
        )}
      </section>
      <Identity id={recovery.task_id} />
      <a href={repo + "/blob/main/reports/operations.md"}>
        Kubernetes experiment and reproduction
      </a>
    </>
  );
}

function Research() {
  const run = data.research;
  const [revision, setRevision] = useState(run.snapshots.length - 1);
  const [claimIndex, setClaim] = useState(0);
  const selected = run.snapshots[revision];
  const { artifact } = selected;
  const claim = artifact.claims[claimIndex];
  const source = artifact.sources.find(
    (source) => source.id === claim.document_id,
  )!;
  return (
    <>
      <h2>Scientific evidence and human review</h2>
      <p>{artifact.question}</p>
      <p className="annotation">
        Original verification {run.verification.verified ? "passed" : "failed"}.
        Review revisions retain the original source checks. Open the linked
        record to inspect the source.
      </p>
      <Identity
        id={run.task_id}
        hash={selected.original_export_sha256}
        verifier={run.source_operation_id}
      />
      <section className="panel selectors">
        <label>
          Export revision
          <select
            value={revision}
            onChange={(e) => setRevision(Number(e.target.value))}
          >
            {run.snapshots.map((s, i) => (
              <option key={s.revision} value={i}>
                {s.revision === 0
                  ? "0 · Verified original"
                  : s.revision + " · Human annotation"}
              </option>
            ))}
          </select>
        </label>
        <label>
          Recorded claim
          <select
            value={claimIndex}
            onChange={(e) => setClaim(Number(e.target.value))}
          >
            {artifact.claims.map((c, i) => (
              <option key={c.id} value={i}>
                {c.document_id} · {c.quantities.measure}
              </option>
            ))}
          </select>
        </label>
        <h3>Source and structured check</h3>
        <p>
          <a href={source.url}>{source.title}</a> · {source.id} ·{" "}
          {claim.section}
        </p>
        <dl className="identity">
          <div>
            <dt>Claim identifier</dt>
            <dd>
              <code>{claim.id}</code>
            </dd>
          </div>
          <div>
            <dt>Passage SHA-256</dt>
            <dd>
              <code>{claim.passage_sha256}</code>
            </dd>
          </div>
          <div>
            <dt>Measurement</dt>
            <dd>
              {claim.quantities.measure}{" "}
              {claim.quantities.value ?? " · No numeric estimate"}
            </dd>
          </div>
          <div>
            <dt>Corpus version</dt>
            <dd>
              <code>{artifact.corpus_version}</code>
            </dd>
          </div>
        </dl>
        <h3>Human review history</h3>
        {artifact.reviews.length ? (
          <ol>
            {artifact.reviews.map((r) => (
              <li key={r.revision}>
                Revision {r.revision} · {r.decision} · {r.reviewer}{" "}
                <p>{r.note}</p>
                <small>
                  <time dateTime={r.at}>{r.at.slice(0, 19)} UTC</time> · Claim{" "}
                  <code>{r.claim_id}</code>
                </small>
              </li>
            ))}
          </ol>
        ) : (
          <p>This revision predates human review.</p>
        )}
      </section>
      <SimulationResult data={artifact.simulation as Simulation} />
    </>
  );
}

function Robot() {
  const run = data.inspection;
  const frame = run.snapshots[0];
  return (
    <>
      <h2>Verified indoor inspection</h2>
      <p>
        {run.objective} The recorded simulator detour led to timestamped RGB
        captures at the requested waypoints. The verifier checked navigation,
        capture integrity and the reported observation.
      </p>
      <Identity
        id={run.task_id}
        hash={frame.original_export_sha256}
        verifier={run.source_operation_id}
      />
      <InspectionResult data={frame.artifact as Inspection} />
      <details>
        <summary>Original camera frame identities</summary>
        <ul>
          {frame.artifact.inspections.map(({ location, observation }) => (
            <li key={location}>
              {location} · <code>{observation.sha256}</code>
            </li>
          ))}
        </ul>
      </details>
      <a href={repo + "/blob/main/reports/embodied.md"}>
        Simulator, ROS 2 and benchmark details
      </a>
    </>
  );
}

function Plans() {
  const [accepted, setAccepted] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const record = accepted ? data.accepted : data.rejected;
  const proposal = record.proposals[attempt];
  return (
    <>
      <h2>Generated plans and validation</h2>
      <p>
        SmolLM2 proposed ordered stages over an approved operation vocabulary.
        The compiler checked destination scope, dependency barriers and final
        verification before submission.
      </p>
      <div className="choices">
        <button
          aria-pressed={accepted}
          onClick={() => {
            setAccepted(true);
            setAttempt(0);
          }}
        >
          Accepted plan
        </button>
        <button
          aria-pressed={!accepted}
          onClick={() => {
            setAccepted(false);
            setAttempt(0);
          }}
        >
          Rejected plan
        </button>
      </div>
      <section className="panel">
        <h3>{record.objective}</h3>
        {record.proposals.length > 1 && (
          <label>
            Proposal attempt{" "}
            <select
              value={attempt}
              onChange={(e) => setAttempt(Number(e.target.value))}
            >
              {record.proposals.map((_, index) => (
                <option key={index} value={index}>
                  Attempt {index + 1}
                </option>
              ))}
            </select>
          </label>
        )}
        <ol className="stages" aria-label="Model-proposed stages">
          {proposal.stages.map((stage, index) => (
            <li key={index}>
              <ul>
                {stage.map((op, i) => (
                  <li key={i}>
                    <code>{op}</code>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
        <p className="annotation">
          {proposal.rejection
            ? "Validation rejected this proposal. No workflow was submitted. " +
              proposal.rejection
            : "Validation accepted the proposal and the independent verifier confirmed the inspection."}
        </p>
        <p>
          Proposal SHA-256 <code>{proposal.response_sha256}</code>
        </p>
        {accepted && (
          <>
            <Identity id={data.accepted.task_id} />
            <h3>Compiled operations</h3>
            <ol className="event-list">
              {data.accepted.operations.map((op) => (
                <li key={op.id}>
                  <code>{op.tool}</code>
                  <small>
                    {op.depends_on.length
                      ? "Requires " + op.depends_on.join(", ")
                      : "Entry operation"}
                  </small>
                </li>
              ))}
            </ol>
          </>
        )}
      </section>
      <a href={repo + "/blob/main/reports/planning.md"}>
        Original proposals and execution trace
      </a>
    </>
  );
}

function Measurements() {
  const [category, setCategory] = useState("architecture");
  const rows = data.architecture;
  return (
    <>
      <h2>Measured results</h2>
      <label>
        Experiment{" "}
        <select value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="architecture">Agent architecture</option>
          <option value="citations">Citation validation</option>
          <option value="admission">Model serving</option>
          <option value="embodied">Inspection coverage</option>
        </select>
      </label>
      <section className="panel table-scroll">
        {category === "architecture" && (
          <>
            <h3>Five tasks, two attempts each</h3>
            <p>
              Both Qwen modes verified all ten executions. The multi-agent path
              used 22 decision calls and 2,680 input tokens. The single-agent
              path used 12 calls and 1,292 input tokens.
            </p>
            <table>
              <thead>
                <tr>
                  <th scope="col">Backend</th>
                  <th scope="col">Mode</th>
                  <th scope="col">Verified</th>
                  <th scope="col">Median end to end</th>
                  <th scope="col">Decision calls</th>
                  <th scope="col">Input tokens</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.backend + r.mode}>
                    <td>{r.backend}</td>
                    <td>{r.mode}</td>
                    <td>
                      {r.verified}/{r.tasks}
                    </td>
                    <td>{rounded(r.median_seconds)} s</td>
                    <td>{r.model_calls}</td>
                    <td>{r.input_tokens}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              Timing includes SQL, tools, inference and verification.{" "}
              <a href={repo + "/blob/main/reports/evaluation.md"}>
                Architecture report
              </a>
            </p>
          </>
        )}
        {category === "citations" && (
          <>
            <h3>Structured citation checks</h3>
            <p>
              Five source claims and 25 deliberate changes. In a separate
              six-case arithmetic test, the model answered{" "}
              {data.arithmetic.model}/{data.arithmetic.n} correctly and
              statistical tools answered {data.arithmetic.tools}/
              {data.arithmetic.n}.
            </p>
            <table>
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col">Case</th>
                  <th scope="col">Expected</th>
                  <th scope="col">Observed</th>
                </tr>
              </thead>
              <tbody>
                {data.citations.map((r) => (
                  <tr key={r.document + r.case}>
                    <td>{r.document}</td>
                    <td>{label(r.case)}</td>
                    <td>{r.expected ? "Accepted" : "Rejected"}</td>
                    <td>{r.accepted ? "Accepted" : "Rejected"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              These checks cover structured claims and deliberate corruptions.{" "}
              <a href={repo + "/blob/main/reports/science.md"}>
                Science report
              </a>
            </p>
          </>
        )}
        {category === "admission" && (
          <>
            <h3>Qwen admission on one GPU inference slot</h3>
            <p>
              Six frozen decisions, three repetitions per concurrency setting.
              Gateway p95 includes retries and local HTTP.
            </p>
            <table>
              <thead>
                <tr>
                  <th scope="col">Clients</th>
                  <th scope="col">Correct</th>
                  <th scope="col">HTTP attempts</th>
                  <th scope="col">HTTP 429</th>
                  <th scope="col">Gateway p95</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.admission).map(([clients, r]) => (
                  <tr key={clients}>
                    <td>{clients}</td>
                    <td>
                      {r.verified_correct}/{r.n}
                    </td>
                    <td>{r.http_attempts}</td>
                    <td>{r.rate_limits}</td>
                    <td>{rounded(r.gateway.p95_ms)} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              <a href={repo + "/blob/main/reports/inference.md"}>
                Inference and admission report
              </a>
            </p>
          </>
        )}
        {category === "embodied" && (
          <>
            <h3>Coverage across ten simulated cases</h3>
            <table>
              <thead>
                <tr>
                  <th scope="col">Policy</th>
                  <th scope="col">Verified locations</th>
                  <th scope="col">Correct statuses</th>
                </tr>
              </thead>
              <tbody>
                {data.embodied.map((r) => (
                  <tr key={r.policy}>
                    <td>{label(r.policy)}</td>
                    <td>
                      {r.verified_locations}/{r.total_statuses}
                    </td>
                    <td>
                      {r.correct_statuses}/{r.total_statuses}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p>
              Accurate unresolved outcomes count as correct statuses. Only
              usable, verified observations count toward coverage.
            </p>
          </>
        )}
      </section>
    </>
  );
}

function App() {
  const [active, setActive] = useState<Section>(section);
  useEffect(() => {
    const navigate = () => setActive(section());
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const Content = {
    recovery: Recovery,
    research: Research,
    inspection: Robot,
    plans: Plans,
    measurements: Measurements,
  }[active];
  return (
    <div className="explorer">
      <a
        className="skip-link"
        href="#evidence-content"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("evidence-content")?.focus();
        }}
      >
        Skip to evidence
      </a>
      <header className="hero">
        <div className="hero-inner">
          <a className="repo-link" href={repo}>
            Reliable Multimodal Agents ↗
          </a>
          <h1>Evidence explorer</h1>
          <p>
            Inspect recorded results from bounded agent workflows, independent
            checks and an interrupted Kubernetes worker.
          </p>
          <span className="replay-badge">
            Recorded replay · no live execution
          </span>
        </div>
      </header>
      <div className="evidence-layout">
        <nav aria-label="Evidence sections">
          {sections.map(([id, title]) => (
            <a
              href={"#" + id}
              key={id}
              aria-current={active === id ? "page" : undefined}
            >
              {title}
            </a>
          ))}
        </nav>
        <main id="evidence-content" tabIndex={-1}>
          <Content />
        </main>
      </div>
      <footer>
        Public projections retain the original task, verification and export
        identities.{" "}
        <a href={repo + "/blob/main/THIRD_PARTY_NOTICES.md"}>
          Sources and rights
        </a>
      </footer>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
