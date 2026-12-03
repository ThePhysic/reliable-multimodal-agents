import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, sample, type Kind, type Task, type Summary } from "./types";
import { ResearchResult, SimulationResult, InspectionResult } from "./results";
import ProjectPanel from "./projects";
import "./style.css";

const objective =
  "Compare SPRINT and ACCORD blood pressure outcomes and populations.";
function Brand() {
  return (
    <div className="brand">
      <span className="mark" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      Meridian <span className="brand-sub">Research workspace</span>
    </div>
  );
}
function Shell() {
  const [token, setToken] = useState(""),
    [entry, setEntry] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function connect(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const next = entry.trim();
      await api(next, "tasks");
      setToken(next);
      setEntry("");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  if (token)
    return (
      <Workspace
        key={token}
        token={token}
        disconnect={() => {
          setToken("");
          setError("");
        }}
      />
    );
  return (
    <>
      <header className="top">
        <Brand />
      </header>
      <main className="gate">
        <section className="gate-copy">
          <div className="eyebrow">Scientific research</div>
          <h1>Research workspace</h1>
          <p>
            Inspect study evidence, compare outcomes and run reproducible trial
            simulations.
          </p>
        </section>
        <form className="connect panel" onSubmit={connect}>
          <h2>Connect to your workspace</h2>
          <label>
            Workspace access token
            <input
              type="password"
              required
              value={entry}
              autoComplete="off"
              onChange={(e) => setEntry(e.target.value)}
              placeholder="Enter access token"
            />
          </label>
          <small>
            The credential stays in this tab until you disconnect or refresh.
          </small>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <button disabled={busy} className="primary">
            {busy ? "Connecting…" : "Connect"}
          </button>
        </form>
      </main>
    </>
  );
}

function StudyForm({
  submit,
  busy,
  project,
  useMemory,
  setUseMemory,
}: {
  submit: (
    kind: Kind,
    question: string,
    parameters: Record<string, unknown>,
    mode: string,
  ) => void;
  busy: boolean;
  project: string;
  useMemory: boolean;
  setUseMemory: (value: boolean) => void;
}) {
  const [kind, setKind] = useState<Kind>("research"),
    [question, setQuestion] = useState(objective),
    [mode, setMode] = useState("single"),
    [strategy, setStrategy] = useState("hybrid"),
    [limit, setLimit] = useState(5),
    [includeTrial, setIncludeTrial] = useState(false),
    [source, setSource] = useState("frozen"),
    [topic, setTopic] = useState("exercise_hypertension"),
    [keywords, setKeywords] = useState(""),
    [outcome, setOutcome] = useState("continuous");
  const [config, setConfig] = useState<Record<string, number>>({
    ...(Object.fromEntries(
      Object.entries(sample).filter(([, v]) => typeof v === "number"),
    ) as Record<string, number>),
    control_probability: 0.2,
    intervention_probability: 0.35,
    control_hazard: 0.1,
    intervention_hazard: 0.075,
    horizon: 12,
  });
  const [mission, setMission] = useState(
      "Inspect the gallery and library for a red crate.",
    ),
    [scene, setScene] = useState("detour");
  const variables: Record<string, [string, number, number, number | string]> = {
    n_per_arm: ["Participants per arm", 4, 120, 1],
    replicates: ["Replicates", 20, 500, 1],
    seed: ["Random seed", 0, 4294967295, 1],
    alpha: ["Significance level", 0.001, 0.2, "any"],
    dropout: ["Dropout probability", 0, 0.4, "any"],
    baseline_mean: ["Control mean", -10000, 10000, "any"],
    difference: ["Mean difference", -1000, 1000, "any"],
    standard_deviation: ["Common standard deviation", 0.001, 1000, "any"],
    desired_power: ["Target power", 0.51, 0.99, "any"],
    control_probability: ["Control event probability", 0, 1, "any"],
    intervention_probability: ["Intervention event probability", 0, 1, "any"],
    control_hazard: ["Control hazard", 0.001, 10, "any"],
    intervention_hazard: ["Intervention hazard", 0.001, 10, "any"],
    horizon: ["Follow-up horizon", 0.01, 1000, "any"],
  };
  const names = [
    "n_per_arm",
    "replicates",
    "seed",
    "alpha",
    "dropout",
    ...(outcome === "continuous"
      ? ["baseline_mean", "difference", "standard_deviation", "desired_power"]
      : outcome === "binary"
        ? ["control_probability", "intervention_probability"]
        : ["control_hazard", "intervention_hazard", "horizon"]),
  ];
  const discovery =
    source === "frozen"
      ? {}
      : {
          discovery: {
            source,
            topic: source === "activity" ? "exercise_hypertension" : topic,
            keywords: source === "live" ? keywords : "",
          },
        };
  const trial = {
    outcome,
    ...Object.fromEntries(names.map((k) => [k, config[k]])),
  };
  return (
    <section className="panel compose">
      <div className="tabs">
        <button
          aria-pressed={kind === "research"}
          onClick={() => setKind("research")}
        >
          Evidence synthesis
        </button>
        <button
          aria-pressed={kind === "simulation"}
          onClick={() => setKind("simulation")}
        >
          Trial simulation
        </button>
        <button
          aria-pressed={kind === "inspection"}
          onClick={() => setKind("inspection")}
        >
          Indoor inspection
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit(
            kind,
            kind === "inspection"
              ? mission
              : kind === "research"
                ? question
                : "Simulate a two-arm study with a " + outcome + " outcome",
            kind === "inspection"
              ? { scenario: scene }
              : kind === "research"
                ? {
                    strategy,
                    limit,
                    ...discovery,
                    ...(includeTrial ? { simulation: trial } : {}),
                  }
                : trial,
            mode,
          );
        }}
      >
        {kind === "inspection" ? (
          <>
            <label>
              Inspection objective
              <textarea
                required
                maxLength={2000}
                value={mission}
                onChange={(e) => setMission(e.target.value)}
              />
            </label>
            <label>
              Simulated environment
              <select value={scene} onChange={(e) => setScene(e.target.value)}>
                {[
                  "gallery",
                  "detour",
                  "closed",
                  "stale",
                  "camera_loss",
                  "localization",
                  "dim",
                  "blackout",
                  "changed_layout",
                  "pose_outage",
                ].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
          </>
        ) : kind === "research" ? (
          <>
            <label>
              Research question
              <textarea
                required
                maxLength={2000}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
              />
            </label>
            <label>
              Evidence collection
              <select
                value={source}
                onChange={(e) => setSource(e.target.value)}
              >
                <option value="frozen">
                  SPRINT and ACCORD · frozen benchmark
                </option>
                <option value="activity">
                  Exercise and hypertension · open research snapshot
                </option>
                <option value="live">
                  Discover public trials and open publications
                </option>
              </select>
            </label>
            {source === "live" && (
              <>
                <label>
                  Public search topic
                  <select
                    value={topic}
                    onChange={(e) => setTopic(e.target.value)}
                  >
                    <option value="exercise_hypertension">
                      Exercise and hypertension
                    </option>
                    <option value="sleep_activity">
                      Exercise and insomnia
                    </option>
                    <option value="fall_prevention">Exercise and falls</option>
                  </select>
                </label>
                <label>
                  Additional public search terms
                  <input
                    maxLength={80}
                    pattern="[A-Za-z0-9 \-]*"
                    value={keywords}
                    onChange={(e) => setKeywords(e.target.value)}
                  />
                </label>
                <p className="help">
                  These search terms are sent to Europe PMC and
                  ClinicalTrials.gov. The task stores a dated snapshot for
                  verification.
                </p>
              </>
            )}
            <div className="fields">
              <label>
                Record limit
                <input
                  type="number"
                  min="1"
                  max="10"
                  value={limit}
                  required
                  onChange={(e) => setLimit(Number(e.target.value))}
                />
              </label>
              {mode === "deterministic" && (
                <label>
                  Retrieval method
                  <select
                    value={strategy}
                    onChange={(e) => setStrategy(e.target.value)}
                  >
                    <option value="hybrid">Hybrid</option>
                    <option value="keyword">Keyword</option>
                    <option value="concept">Biomedical concepts</option>
                  </select>
                </label>
              )}
            </div>
            <label className="check">
              <input
                type="checkbox"
                checked={includeTrial}
                onChange={(e) => setIncludeTrial(e.target.checked)}
              />
              Include a hypothetical trial analysis
            </label>
          </>
        ) : null}
        {(kind === "simulation" || (kind === "research" && includeTrial)) && (
          <>
            <label>
              Outcome distribution
              <select
                value={outcome}
                onChange={(e) => setOutcome(e.target.value)}
              >
                <option value="continuous">Continuous · Normal</option>
                <option value="binary">Binary · Bernoulli</option>
                <option value="survival">Time to event · Exponential</option>
              </select>
            </label>
            <div className="fields parameters">
              {names.map((k) => {
                const [name, min, max, step] = variables[k];
                return (
                  <label key={k}>
                    {name}
                    <input
                      type="number"
                      min={min}
                      max={max}
                      step={step}
                      required
                      value={Number.isFinite(config[k]) ? config[k] : ""}
                      onChange={(e) =>
                        setConfig({ ...config, [k]: e.target.valueAsNumber })
                      }
                    />
                  </label>
                );
              })}
            </div>
          </>
        )}
        {project && kind === "research" && mode !== "deterministic" && (
          <label className="check">
            <input
              type="checkbox"
              checked={useMemory}
              onChange={(e) => setUseMemory(e.target.checked)}
            />
            Use project notes for planning
          </label>
        )}
        <div className="form-foot">
          <label>
            Execution mode
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="single">Single agent</option>
              <option value="multi">Specialist coordination</option>
              <option value="deterministic">Deterministic baseline</option>
            </select>
          </label>
          <button className="primary" disabled={busy}>
            {busy
              ? "Submitting…"
              : kind === "research"
                ? "Run synthesis"
                : kind === "inspection"
                  ? "Run inspection"
                  : "Run simulation"}
          </button>
        </div>
      </form>
    </section>
  );
}

function Workspace({
  token,
  disconnect,
}: {
  token: string;
  disconnect: () => void;
}) {
  const [summaries, setSummaries] = useState<Summary[]>([]),
    [selected, setSelected] = useState(""),
    [task, setTask] = useState<Task | null>(null),
    [view, setView] = useState("workspace"),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [project, setProject] = useState(""),
    [useMemory, setUseMemory] = useState(false);
  const [older, setOlder] = useState<Summary[]>([]),
    [historyPage, setHistoryPage] = useState<Summary[] | null>(null),
    [endOfHistory, setEndOfHistory] = useState(false),
    [paging, setPaging] = useState(false);
  const historyRows = [
    ...new Map(
      [...(historyPage ?? summaries), ...older].map((s) => [s.task_id, s]),
    ).values(),
  ];
  const projectRef = useRef(project);
  projectRef.current = project;
  async function loadEarlier() {
    const last = historyRows.at(-1);
    if (!last) return;
    setPaging(true);
    setError("");
    try {
      const params = new URLSearchParams({ before: last.task_id });
      if (project) params.set("project_id", project);
      const next = await api<{ tasks: Summary[] }>(token, "tasks?" + params);
      if (projectRef.current === project) {
        setHistoryPage((current) => current ?? summaries);
        setOlder((rows) => [...rows, ...next.tasks]);
        setEndOfHistory(next.tasks.length < 50);
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setPaging(false);
    }
  }
  const activeSelection = useRef("");
  const pendingRequest = useRef<{ key: string; id: string } | null>(null);
  function choose(id: string) {
    if (id !== activeSelection.current) setTask(null);
    activeSelection.current = id;
    setSelected(id);
    setError("");
    setView("workspace");
  }
  useEffect(() => {
    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const list = await api<{ tasks: Summary[] }>(
          token,
          "tasks" +
            (project ? "?project_id=" + encodeURIComponent(project) : ""),
          {
            signal: ctrl.signal,
          },
        );
        if (!ctrl.signal.aborted) setSummaries(list.tasks);
      } catch (e) {
        if (!ctrl.signal.aborted) setError(String(e));
      }
      if (!ctrl.signal.aborted) timer = setTimeout(refresh, 4000);
    }
    void refresh();
    return () => {
      ctrl.abort();
      clearTimeout(timer);
    };
  }, [token, project]);
  useEffect(() => {
    if (!selected) return;
    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const current = await api<Task>(token, "tasks/" + selected, {
          signal: ctrl.signal,
        });
        if (ctrl.signal.aborted) return;
        setTask(current);
        if (
          [
            "completed",
            "failed",
            "canceled",
            "timed_out",
            "requires_intervention",
          ].includes(current.status)
        )
          return;
      } catch (e) {
        if (!ctrl.signal.aborted) setError(String(e));
      }
      if (!ctrl.signal.aborted) timer = setTimeout(poll, 1250);
    }
    void poll();
    return () => {
      ctrl.abort();
      clearTimeout(timer);
    };
  }, [selected, token]);
  async function submit(
    kind: Kind,
    question: string,
    parameters: Record<string, unknown>,
    mode: string,
  ) {
    setError("");
    setBusy(true);
    const includeMemory = Boolean(
      project && useMemory && kind === "research" && mode !== "deterministic",
    );
    try {
      const key = JSON.stringify([
        project,
        includeMemory,
        kind,
        question,
        parameters,
        mode,
      ]);
      if (pendingRequest.current?.key !== key)
        pendingRequest.current = { key, id: crypto.randomUUID() };
      const r = await api<{ task_id: string }>(token, "tasks", {
        method: "POST",
        body: JSON.stringify({
          kind,
          objective: question,
          parameters,
          mode,
          ...(project
            ? { project_id: project, use_project_memory: includeMemory }
            : {}),
          request_id: pendingRequest.current.id,
        }),
      });
      pendingRequest.current = null;
      if (projectRef.current === project) choose(r.task_id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function download() {
    if (!task) return;
    try {
      const a = await api(token, "tasks/" + task.task_id + "/export");
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(a, null, 2)], { type: "application/json" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "research-" + task.task_id + ".json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <>
      <header className="top">
        <Brand />
        <nav aria-label="Main navigation">
          <button
            aria-current={view === "workspace" ? "page" : undefined}
            onClick={() => setView("workspace")}
          >
            Workspace
          </button>
          <button
            aria-current={view === "history" ? "page" : undefined}
            onClick={() => {
              if (view !== "history") {
                setHistoryPage(null);
                setOlder([]);
                setEndOfHistory(false);
              }
              setView("history");
            }}
          >
            History
          </button>
        </nav>
        <button className="disconnect" onClick={disconnect}>
          Disconnect
        </button>
      </header>
      <main className="work">
        <aside>
          <ProjectPanel
            token={token}
            project={project}
            task={task}
            onProject={(id) => {
              setProject(id);
              setUseMemory(false);
              setSummaries([]);
              setHistoryPage(null);
              setOlder([]);
              setEndOfHistory(false);
              choose("");
            }}
          />
          <button className="new" onClick={() => choose("")}>
            ＋ New analysis
          </button>
          <h2>Recent analyses</h2>
          {summaries.length === 0 ? (
            <small>Submitted work will appear here.</small>
          ) : (
            summaries.slice(0, 8).map((s) => (
              <button
                className={"recent " + (selected === s.task_id ? "active" : "")}
                key={s.task_id}
                onClick={() => choose(s.task_id)}
              >
                <small>
                  {s.kind} · {s.status}
                </small>
                {s.objective}
              </button>
            ))
          )}
        </aside>
        <div className="content">
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {view === "history" ? (
            <>
              <div className="eyebrow">Workspace</div>
              <h1>Execution history</h1>
              <div className="panel table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Objective</th>
                      <th>Workflow</th>
                      <th>State</th>
                    </tr>
                  </thead>
                  <tbody>
                    {historyRows.map((s) => (
                      <tr key={s.task_id}>
                        <td>
                          <button
                            className="text-button"
                            onClick={() => choose(s.task_id)}
                          >
                            {s.objective}
                          </button>
                        </td>
                        <td>{s.kind}</td>
                        <td>{s.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!historyRows.length && <p>No analyses yet.</p>}
                {(historyPage ?? summaries).length >= 50 && !endOfHistory && (
                  <button
                    className="secondary"
                    disabled={paging}
                    onClick={loadEarlier}
                  >
                    Load earlier analyses
                  </button>
                )}
              </div>
            </>
          ) : !selected ? (
            <>
              <div className="eyebrow">Research workspace</div>
              <h1>New analysis</h1>
              <StudyForm
                submit={submit}
                busy={busy}
                project={project}
                useMemory={useMemory}
                setUseMemory={setUseMemory}
              />
            </>
          ) : !task ? (
            <p role="status">Loading execution…</p>
          ) : (
            <>
              <div className="eyebrow">
                {task.kind === "simulation"
                  ? "Trial simulation"
                  : task.kind === "inspection"
                    ? "Indoor inspection"
                    : "Evidence synthesis"}
              </div>
              <h1 className="title">{task.objective}</h1>
              <div className="result-tools">
                <span className="status" role="status">
                  {task.status.replaceAll("_", " ")}
                </span>
                {(task.status === "pending" || task.status === "running") && (
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      setError("");
                      try {
                        await api(token, "tasks/" + task.task_id + "/cancel", {
                          method: "POST",
                        });
                      } catch (e) {
                        setError(String(e));
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Cancel execution
                  </button>
                )}
                {task.artifact && (
                  <button className="secondary" onClick={download}>
                    Export artifact ↓
                  </button>
                )}
              </div>
              {task.artifact && "inspections" in task.artifact && (
                <InspectionResult key={task.task_id} data={task.artifact} />
              )}
              {task.diagnostic_artifact &&
                "inspections" in task.diagnostic_artifact && (
                  <>
                    <h2>Incomplete inspection · verification failed</h2>
                    <InspectionResult
                      key={task.task_id}
                      data={task.diagnostic_artifact}
                    />
                  </>
                )}
              {task.artifact?.type === "research" && (
                <ResearchResult
                  key={task.task_id}
                  data={task.artifact}
                  task={task}
                  token={token}
                  onUpdate={(updated) => {
                    if (activeSelection.current === updated.task_id)
                      setTask(updated);
                  }}
                />
              )}
              {task.artifact?.type === "simulation" && (
                <SimulationResult key={task.task_id} data={task.artifact} />
              )}
              <section className="panel">
                <h3>Execution trace</h3>
                <ol className="trace">
                  {task.operations.map((op, i) => (
                    <li key={i}>
                      <b>
                        {String(
                          op.tool ?? op.step_id ?? "Operation " + (i + 1),
                        )}
                      </b>
                      <span>{String(op.status ?? op.state ?? "")}</span>
                    </li>
                  ))}
                </ol>
                <details>
                  <summary>Recorded events ({task.events.length})</summary>
                  <pre>{JSON.stringify(task.events, null, 2)}</pre>
                </details>
              </section>
            </>
          )}
        </div>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Shell />);
