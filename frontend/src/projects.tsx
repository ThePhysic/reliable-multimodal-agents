import { useEffect, useState } from "react";
import { api, type Task } from "./types";

type Project = { project_id: string; name: string };
type Note = {
  id: string;
  text: string;
  source_task_id: string;
  expires_at: string;
};
type Props = {
  token: string;
  project: string;
  onProject: (value: string) => void;
  remember: boolean;
  setRemember: (value: boolean) => void;
  task: Task | null;
};
export default function ProjectPanel({
  token,
  project,
  onProject,
  remember,
  setRemember,
  task,
}: Props) {
  const [projects, setProjects] = useState<Project[]>([]),
    [records, setRecords] = useState<Note[]>([]),
    [name, setName] = useState(""),
    [text, setText] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [reload, setReload] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    api<{ projects: Project[] }>(token, "projects", { signal: ctrl.signal })
      .then((r) => setProjects(r.projects))
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      });
    return () => ctrl.abort();
  }, [token]);
  useEffect(() => {
    setRecords([]);
    setError("");
    setText("");
    if (!project) return;
    const ctrl = new AbortController();
    api<{ records: Note[] }>(token, "projects/" + project + "/memory", {
      signal: ctrl.signal,
    })
      .then((r) => setRecords(r.records))
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      });
    return () => ctrl.abort();
  }, [token, project, reload]);
  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const p = await api<Project>(token, "projects", {
        method: "POST",
        body: JSON.stringify({ name: name.trim() }),
      });
      setProjects((list) => [...list, p]);
      setName("");
      onProject(p.project_id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!task) return;
    setBusy(true);
    setError("");
    try {
      await api(token, "projects/" + project + "/memory", {
        method: "POST",
        body: JSON.stringify({
          text: text.trim(),
          source_task_id: task.task_id,
          ttl_days: 30,
        }),
      });
      setText("");
      setReload((i) => i + 1);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function remove(id: string) {
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/api/projects/" + project + "/memory/" + id, {
        method: "DELETE",
        headers: { Authorization: "Bearer " + token },
        credentials: "omit",
      });
      if (!res.ok) throw new Error("Could not delete project note");
      setReload((i) => i + 1);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="projects">
      <label>
        Project
        <select value={project} onChange={(e) => onProject(e.target.value)}>
          <option value="">All workspace tasks</option>
          {projects.map((p) => (
            <option key={p.project_id} value={p.project_id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <details>
        <summary>Create project</summary>
        <form onSubmit={create}>
          <label>
            Project name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={120}
            />
          </label>
          <button className="secondary" disabled={busy}>
            Create
          </button>
        </form>
      </details>
      {project && (
        <>
          <label className="check">
            <input
              type="checkbox"
              checked={remember}
              onChange={(e) => setRemember(e.target.checked)}
            />
            Use project notes for planning
          </label>
          <details>
            <summary>Project notes ({records.length})</summary>
            {records.map((n) => (
              <div key={n.id} className="project-note">
                <p>{n.text}</p>
                <small>
                  Source {n.source_task_id.slice(0, 8)} · Expires{" "}
                  {new Date(n.expires_at).toLocaleDateString()}
                </small>
                <button
                  className="text-button"
                  disabled={busy}
                  onClick={() => remove(n.id)}
                >
                  Delete note
                </button>
              </div>
            ))}
            {task?.status === "completed" && (
              <form onSubmit={save}>
                <label>
                  Note from this analysis
                  <textarea
                    required
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    maxLength={500}
                  />
                </label>
                <button className="secondary" disabled={busy}>
                  Save for 30 days
                </button>
              </form>
            )}
          </details>
        </>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
