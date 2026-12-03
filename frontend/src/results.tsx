import { useState } from "react";
import {
  api,
  ApiError,
  type Task,
  type Research,
  type Simulation,
  type Inspection,
} from "./types";

const num = (v: number | undefined) =>
  v === undefined ? "—" : Number(v.toPrecision(4)).toString();
const pc = (v: number) => Math.round(v * 1000) / 10 + "%";

export function ResearchResult({
  data,
  task,
  token,
  onUpdate,
}: {
  data: Research;
  task: Task;
  token: string;
  onUpdate: (t: Task) => void;
}) {
  const [selected, setSelected] = useState(data.claims[0]?.id ?? "");
  const [note, setNote] = useState(""),
    [decision, setDecision] = useState("accept"),
    [replacement, setReplacement] = useState("");
  const [field, setField] = useState("");
  const [saving, setSaving] = useState(false),
    [error, setError] = useState("");
  const claim = data.claims.find((c) => c.id === selected),
    doc = data.documents.find((d) => d.id === claim?.document_id);
  const history = data.reviews.filter((a) => a.claim_id === selected);
  const authority = history.at(-1);
  const claimReviews = data.reviews.filter((a) => !a.field);
  const wording = new Map(
    claimReviews
      .filter((a) => a.decision === "correct")
      .map((a) => [a.claim_id, a.replacement]),
  );
  const decisions = new Map(claimReviews.map((a) => [a.claim_id, a.decision]));
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!claim) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api<Task>(
        token,
        "tasks/" + task.task_id + "/reviews",
        {
          method: "POST",
          body: JSON.stringify({
            claim_id: claim.id,
            note,
            decision,
            revision: task.revision,
            ...(decision === "correct"
              ? { replacement, ...(field ? { field } : {}) }
              : {}),
          }),
        },
      );
      onUpdate(updated);
      setNote("");
      setReplacement("");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        try {
          onUpdate(await api<Task>(token, "tasks/" + task.task_id));
        } catch {
          /* preserve the original conflict message */
        }
      }
      setError(String(e));
    } finally {
      setSaving(false);
    }
  }
  return (
    <>
      <section className="panel">
        <header className="panel-head">
          <h3>Study comparison</h3>
          <span className="count">{data.studies.length} records</span>
        </header>
        {data.finding === "partial_evidence" && (
          <p className="annotation">
            This collection only partially covers the question. Inspect the
            coverage notes and evidence limits.
          </p>
        )}
        {!!data.uncovered_question_terms?.length && (
          <p className="annotation">
            The retrieved evidence does not establish coverage for these
            question terms: {data.uncovered_question_terms.join(", ")}.
          </p>
        )}
        {data.finding === "insufficient_evidence" ? (
          <p>No supporting evidence was retrieved from this collection.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Report</th>
                  <th>Population &amp; design</th>
                  <th>Intervention / comparator</th>
                  <th>Endpoint</th>
                  <th>Enrollment</th>
                </tr>
              </thead>
              <tbody>
                {(data.reviewed_studies ?? data.studies).map((s) => (
                  <tr key={s.id}>
                    <td>
                      <strong>{s.study}</strong>
                      <small>{s.id}</small>
                      {data.reviews.some(
                        (r) =>
                          r.field &&
                          data.claims.some(
                            (c) =>
                              c.id === r.claim_id && c.document_id === s.id,
                          ),
                      ) && <small>Human correction recorded</small>}
                    </td>
                    <td>
                      {s.population ??
                        (s.kind === "registration"
                          ? "Full registration"
                          : "Not extracted")}
                      <small>
                        {s.design ??
                          (s.kind === "registration"
                            ? "Registry record"
                            : "Design unavailable")}
                        {s.follow_up ? " · " + s.follow_up : ""}
                      </small>
                    </td>
                    <td>
                      {s.intervention ?? "Not extracted"}
                      <small>{s.comparator ?? "Comparator unavailable"}</small>
                    </td>
                    <td>{s.outcome ?? "Not extracted"}</td>
                    <td className="numeric">
                      {s.sample?.toLocaleString() ?? "Not reported"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <ul className="notes">
          {data.comparison.map((n) => (
            <li key={n.text}>{n.text}</li>
          ))}
        </ul>
      </section>
      {claim && doc && (
        <section className="panel">
          <header className="panel-head">
            <h3>Evidence review</h3>
            <span className="count">{data.claims.length} claims</span>
          </header>
          <div className="evidence">
            <div className="claim-list" aria-label="Claims">
              {data.claims.map((c) => (
                <button
                  className={selected === c.id ? "claim selected" : "claim"}
                  key={c.id}
                  disabled={saving}
                  aria-pressed={selected === c.id}
                  onClick={() => {
                    setSelected(c.id);
                    setError("");
                    setNote("");
                    setReplacement("");
                    setDecision("accept");
                    setField("");
                  }}
                >
                  <small>{c.document_id}</small>
                  {wording.get(c.id) ?? c.text}
                  {wording.has(c.id) && <small>Human-revised wording</small>}
                  {decisions.get(c.id) === "reject" && (
                    <small>Rejected in human review</small>
                  )}
                </button>
              ))}
            </div>
            <article className="passage">
              <span className="label">Source passage</span>
              <blockquote>{claim.passage}</blockquote>
              {wording.has(claim.id) && (
                <details>
                  <summary>Original extracted wording</summary>
                  <p>{claim.text}</p>
                </details>
              )}
              <a href={doc.url} target="_blank" rel="noreferrer">
                {doc.title} ↗
              </a>
              <small>
                {claim.section} · {doc.date}
              </small>
              {doc.publication_notices?.map((n) => (
                <small key={n.type + n.pmid}>
                  {n.type}{" "}
                  {n.pmid && (
                    <a
                      href={"https://pubmed.ncbi.nlm.nih.gov/" + n.pmid + "/"}
                      rel="noreferrer"
                      target="_blank"
                    >
                      {n.pmid}
                    </a>
                  )}
                </small>
              ))}
              {authority && (
                <p className="annotation">
                  <b>Latest human decision · {authority.decision}</b>
                  <br />
                  {authority.field ? authority.field + " · " : ""}
                  {authority.replacement ?? authority.note}
                </p>
              )}
              <form onSubmit={save}>
                <label>
                  Review decision
                  <select
                    value={decision}
                    disabled={saving}
                    onChange={(e) => setDecision(e.target.value)}
                  >
                    <option value="accept">Accept</option>
                    <option value="correct">Correct</option>
                    <option value="reject">Reject</option>
                  </select>
                </label>
                {decision === "correct" && (
                  <label>
                    Correction target
                    <select
                      value={field}
                      disabled={saving}
                      onChange={(e) => {
                        setField(e.target.value);
                        setReplacement("");
                      }}
                    >
                      <option value="">Claim wording</option>
                      {[
                        "population",
                        "sample",
                        "outcome",
                        "intervention",
                        "comparator",
                        "follow_up",
                        "design",
                      ].map((k) => (
                        <option key={k} value={k}>
                          {k === "sample" ? "Enrollment" : k.replace("_", " ")}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {decision === "correct" && (
                  <label>
                    {field ? "Corrected field value" : "Corrected claim"}
                    <textarea
                      required
                      disabled={saving}
                      maxLength={2000}
                      value={replacement}
                      onChange={(e) => setReplacement(e.target.value)}
                    />
                  </label>
                )}
                <label>
                  Review note
                  <textarea
                    required
                    disabled={saving}
                    maxLength={2000}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                </label>
                {error && (
                  <p role="alert" className="error">
                    {error}
                  </p>
                )}
                <button disabled={saving} className="secondary">
                  Save review
                </button>
              </form>
              {history.length > 0 && (
                <details>
                  <summary>Review history ({history.length})</summary>
                  {history.map((h) => (
                    <p key={h.revision}>
                      <b>
                        Revision {h.revision} · {h.decision}
                      </b>
                      <br />
                      {h.note}
                      {!h.field && h.replacement && (
                        <small>Revised wording · {h.replacement}</small>
                      )}
                      {h.field && (
                        <small>
                          {h.field}: {String(h.previous ?? "Missing")} →{" "}
                          {h.replacement}
                        </small>
                      )}
                      <small>
                        {h.reviewer} · {new Date(h.at).toLocaleString()}
                      </small>
                    </p>
                  ))}
                </details>
              )}
            </article>
          </div>
        </section>
      )}
      {data.simulation && <SimulationResult data={data.simulation} />}
      <section className="panel">
        <h3>Evidence limits</h3>
        <ul className="notes">
          {data.limitations.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
        <small>
          Sources retrieved{" "}
          {new Date(data.source_retrieved_at).toLocaleDateString()} · Corpus{" "}
          {data.corpus_version.slice(0, 12)}
        </small>
      </section>
    </>
  );
}
export function InspectionResult({ data }: { data: Inspection }) {
  return (
    <section className="panel">
      <header className="panel-head">
        <h3>Inspection evidence</h3>
        <span className="count">{data.environment}</span>
      </header>
      <p>
        Target · {data.target} · {data.outcome}
      </p>
      <p>Executed route: {data.path.join(" → ") || "No travel"}</p>
      {data.inspections.map((r) => (
        <article key={r.location} className="camera">
          <div>
            {r.observation.png_base64 && (
              <img
                alt={"Simulated camera capture at " + r.location}
                src={"data:image/png;base64," + r.observation.png_base64}
              />
            )}
          </div>
          <div>
            <h4>{r.location}</h4>
            <b>
              {r.verified ? "Verified" : "Unresolved"} · {r.reading.decision}
            </b>
            <p>{r.reading.reason}</p>
            <small>
              {r.navigation_status} ·{" "}
              {r.observation.capture_ms === null
                ? "Frame unavailable"
                : "Captured at " + r.observation.capture_ms + " simulated ms"}
            </small>
          </div>
        </article>
      ))}
      {data.unresolved.length > 0 && (
        <p>Unresolved locations · {data.unresolved.join(", ")}</p>
      )}
      {data.safe_stop && <p>Controller stopped safely.</p>}
      {data.issues.map((i) => (
        <p key={i}>{i}</p>
      ))}
    </section>
  );
}
export function SimulationResult({ data }: { data: Simulation }) {
  const [page, setPage] = useState(0),
    m = data.monte_carlo,
    a = data.analysis;
  return (
    <>
      <section className="panel">
        <header className="panel-head">
          <h3>Simulated study results</h3>
          <span className="count">{m.replicates} replicates</span>
        </header>
        <div className="metrics">
          <div>
            <small>Estimated power</small>
            <b>{pc(m.estimated_power)}</b>
            <span>95% MC interval {m.mc_interval_95.map(pc).join(" – ")}</span>
            <span>
              {m.rejections} rejections · {m.indeterminate} indeterminate
              replicates
            </span>
          </div>
          <div>
            <small>Evaluable participants</small>
            <b>{data.evaluable.control + data.evaluable.intervention}</b>
            <span>
              {data.evaluable.control} control · {data.evaluable.intervention}{" "}
              intervention
            </span>
          </div>
          <div>
            <small>Dataset seed</small>
            <b>{data.config.seed}</b>
            <span>PCG64 generator</span>
          </div>
        </div>
        <p>{a.method ?? a.reason}</p>
        {a.method && (
          <dl>
            <dt>Two-sided p-value</dt>
            <dd>{num(a.p)}</dd>
            {a.effect !== undefined && (
              <>
                <dt>Estimated difference</dt>
                <dd>
                  {num(a.effect)} ({a.interval?.map(num).join(" to ")})
                </dd>
              </>
            )}
            {a.sample_size_status && (
              <>
                <dt>Approximate required sample per arm</dt>
                <dd>
                  {a.sample_size_per_arm_normal_approximation ??
                    a.sample_size_status}
                </dd>
              </>
            )}
            {a.survival_at_horizon && (
              <>
                <dt>Estimated survival at horizon</dt>
                <dd>
                  {Object.entries(a.survival_at_horizon)
                    .map(([k, v]) => k + " " + pc(v))
                    .join(", ")}
                </dd>
              </>
            )}
          </dl>
        )}
        <p>
          {data.diagnostic.measure} · {num(data.diagnostic.value)}
        </p>
        {data.sensitivity && (
          <div>
            <h4>Effect-size sensitivity</h4>
            {data.sensitivity.map((s, i) => (
              <div className="bar-row" key={i}>
                <span>Δ {num(s.difference)}</span>
                <meter
                  aria-label="Theoretical power"
                  min="0"
                  max="1"
                  value={s.power}
                />
                <span>{pc(s.power)}</span>
              </div>
            ))}
          </div>
        )}
      </section>
      <section className="panel">
        <header className="panel-head">
          <h3>Synthetic dataset</h3>
          <span className="count">{data.rows.length} rows</span>
        </header>
        <table>
          <thead>
            <tr>
              <th>Participant</th>
              <th>Arm</th>
              <th>Outcome</th>
              {data.config.outcome === "survival" && <th>Observed event</th>}
            </tr>
          </thead>
          <tbody>
            {data.rows.slice(page * 10, page * 10 + 10).map((r) => (
              <tr key={r.participant}>
                <td>{r.participant}</td>
                <td>{r.arm}</td>
                <td>{r.value === null ? "Missing" : num(r.value)}</td>
                {data.config.outcome === "survival" && (
                  <td>
                    {r.event === null
                      ? "Missing"
                      : r.event
                        ? "Yes"
                        : "Censored"}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="pager">
          <button
            className="secondary"
            disabled={!page}
            onClick={() => setPage(page - 1)}
          >
            Previous
          </button>
          <span>
            Page {page + 1} of {Math.ceil(data.rows.length / 10)}
          </span>
          <button
            className="secondary"
            disabled={(page + 1) * 10 >= data.rows.length}
            onClick={() => setPage(page + 1)}
          >
            Next
          </button>
        </div>
        <details>
          <summary>Assumptions and dataset identity</summary>
          <pre>{JSON.stringify(data.config, null, 2)}</pre>
          <small>SHA-256 {data.dataset_sha256}</small>
        </details>
        <ul>
          {data.limitations.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </section>
    </>
  );
}
