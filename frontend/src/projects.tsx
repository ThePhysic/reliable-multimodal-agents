import { useEffect, useRef, useState } from "react";
import { api, type Task } from "./types";

type Project = { project_id: string; name: string };
type ProjectPage = { projects: Project[]; next_before?: string | null };
type Note = {
  id: string;
  text: string;
  source_task_id: string;
  expires_at: string;
};
type NotePage = { records: Note[]; next_before?: string | null };
type Props = {
  token: string;
  project: string;
  onProject: (value: string) => void;
  task: Task | null;
};
export default function ProjectPanel({
  token,
  project,
  onProject,
  task,
}: Props) {
  const [projects, setProjects] = useState<Project[]>([]),
    [projectCursor, setProjectCursor] = useState(""),
    [noteCursor, setNoteCursor] = useState(""),
    [records, setRecords] = useState<Note[]>([]),
    [name, setName] = useState(""),
    [text, setText] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [reload, setReload] = useState(0);
  const currentProject = useRef(project);
  currentProject.current = project;
  useEffect(() => {
    setText("");
  }, [task?.task_id, project]);
  useEffect(() => {
    const ctrl = new AbortController();
    api<ProjectPage>(token, "projects", { signal: ctrl.signal })
      .then((r) => {
        if (ctrl.signal.aborted) return;
        setProjects(r.projects);
        setProjectCursor(r.next_before ?? "");
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      });
    return () => ctrl.abort();
  }, [token]);
  useEffect(() => {
    setRecords([]);
    setNoteCursor("");
    setError("");
    if (!project) return;
    const ctrl = new AbortController();
    api<NotePage>(token, "projects/" + project + "/memory", {
      signal: ctrl.signal,
    })
      .then((r) => {
        if (ctrl.signal.aborted) return;
        setRecords(r.records);
        setNoteCursor(r.next_before ?? "");
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      });
    return () => ctrl.abort();
  }, [token, project, reload]);
  async function loadMore(collection: "projects" | "notes") {
    setBusy(true);
    setError("");
    try {
      if (collection === "projects") {
        const r = await api<ProjectPage>(
          token,
          "projects?before=" + encodeURIComponent(projectCursor),
        );
        setProjects((list) => [...list, ...r.projects]);
        setProjectCursor(r.next_before ?? "");
      } else {
        const r = await api<NotePage>(
          token,
          "projects/" +
            project +
            "/memory?before=" +
            encodeURIComponent(noteCursor),
        );
        if (project !== currentProject.current) return;
        setRecords((list) => [...list, ...r.records]);
        setNoteCursor(r.next_before ?? "");
      }
    } catch (e) {
      if (project === currentProject.current) setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const p = await api<Project>(token, "projects", {
        method: "POST",
        body: JSON.stringify({ name: name.trim() }),
      });
      setProjects((list) => [p, ...list]);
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
        <select
          aria-label="Project"
          value={project}
          onChange={(e) => onProject(e.target.value)}
        >
          <option value="">All workspace tasks</option>
          {projects.map((p) => (
            <option key={p.project_id} value={p.project_id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {projectCursor && (
        <button
          className="text-button"
          disabled={busy}
          onClick={() => loadMore("projects")}
        >
          Load older projects
        </button>
      )}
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
          <details>
            <summary>
              Project notes ({records.length}
              {noteCursor ? "+" : ""})
            </summary>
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
            {noteCursor && (
              <button
                className="text-button"
                disabled={busy}
                onClick={() => loadMore("notes")}
              >
                Load older notes
              </button>
            )}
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
