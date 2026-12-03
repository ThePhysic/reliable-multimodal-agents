"""Workspace membership governs retrieval. Expired and deleted notes are excluded at submission."""

from dataclasses import replace
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

DDL = """
CREATE TABLE IF NOT EXISTS p8_project (
    id uuid PRIMARY KEY, workspace text NOT NULL, name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(workspace,name));
CREATE TABLE IF NOT EXISTS p8_note (
    id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES p8_project(id),
    source_task_id text NOT NULL REFERENCES p8_task(task_id), text text NOT NULL, author text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(), expires_at timestamptz NOT NULL);
CREATE INDEX IF NOT EXISTS p8_project_notes ON p8_note(project_id,created_at DESC);
CREATE INDEX IF NOT EXISTS p8_project_history ON p8_task(workspace,(application_context->>'project_id'),created_at DESC);
"""


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=128)


class NewNote(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=500)
    source_task_id: UUID
    ttl_days: int = Field(default=30, ge=1, le=365)


def project(db, workspace, pid):
    row = db.execute(
        "SELECT id AS project_id,name FROM p8_project WHERE id=%s AND workspace=%s", (pid, workspace)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Project unavailable")
    return row


def notes(db, pid, limit, before=None):
    cursor = ""
    params = [pid]
    if before:
        row = db.execute("SELECT created_at,id FROM p8_note WHERE project_id=%s AND id=%s",
                         (pid, before)).fetchone()
        if row is None:
            raise HTTPException(404, "Cursor unavailable")
        cursor = " AND (created_at,id)<(%s,%s)"
        params.extend((row["created_at"], row["id"]))
    return db.execute(
        "SELECT id,text,source_task_id,author,expires_at FROM p8_note WHERE project_id=%s "
        "AND expires_at>clock_timestamp()" + cursor + " ORDER BY created_at DESC,id DESC LIMIT %s",
        [*params, limit],
    ).fetchall()


def apply_memory(plan, notes):
    if not notes:
        return plan
    return with_research_context(plan, json.dumps(
        [{"source_task": n["source_task_id"], "researcher_annotation": n["text"]} for n in notes],
        ensure_ascii=False,
    ))


def with_research_context(plan, context):
    # Only the first research planning decision can receive historical annotations.
    # Downstream extraction and verification still read pinned scientific sources.
    steps = list(plan.steps)
    for i, step in enumerate(steps):
        if step.tool == "model.choose" and not step.arguments.get("context"):
            steps[i] = replace(step, arguments={**step.arguments, "context": context})
            break
    return replace(plan, steps=tuple(steps))


def router(engine, auth):
    routes = APIRouter(prefix="/api/projects")

    @routes.get("")
    def projects(limit: int = Query(200, ge=1, le=200), before: UUID | None = None, user=Depends(auth)):
        with engine.connect() as db:
            cursor = ""
            params = [user.workspace]
            if before:
                row = db.execute("SELECT created_at,id FROM p8_project WHERE workspace=%s AND id=%s",
                                 (user.workspace, before)).fetchone()
                if row is None:
                    raise HTTPException(404, "Cursor unavailable")
                cursor = " AND (created_at,id)<(%s,%s)"
                params.extend((row["created_at"], row["id"]))
            items = db.execute(
                "SELECT id AS project_id,name FROM p8_project WHERE workspace=%s "
                + cursor + " ORDER BY created_at DESC,id DESC LIMIT %s",
                [*params, limit + 1],
            ).fetchall()
        return {"projects": items[:limit], "next_before": items[limit-1]["project_id"] if len(items) > limit else None}

    @routes.post("", status_code=201)
    def create(body: NewProject, user=Depends(auth)):
        if not (user.capabilities & {"research", "simulation", "inspection"}):
            raise HTTPException(403, "Project creation requires execution access")
        with engine.connect() as db:
            row = db.execute(
                "INSERT INTO p8_project(id,workspace,name) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING "
                "RETURNING id AS project_id,name",
                (uuid4(), user.workspace, body.name),
            ).fetchone()
            if row is None:
                raise HTTPException(409, "A project with that name already exists")
        return row

    @routes.get("/{pid}/memory")
    def memory(pid: UUID, limit: int = Query(100, ge=1, le=100), before: UUID | None = None, user=Depends(auth)):
        with engine.connect() as db:
            project(db, user.workspace, pid)
            items = notes(db, pid, limit + 1, before)
            return {"records": items[:limit], "next_before": items[limit-1]["id"] if len(items) > limit else None}

    @routes.post("/{pid}/memory", status_code=201)
    def remember(pid: UUID, body: NewNote, user=Depends(auth)):
        if "review" not in user.capabilities:
            raise HTTPException(403, "Reviewer capability required")
        with engine.connect() as db:
            project(db, user.workspace, pid)
            row = db.execute(
                "SELECT task_id FROM p8_task WHERE task_id=%s AND workspace=%s AND status='completed' "
                "AND application_context->>'project_id'=%s",
                (str(body.source_task_id), user.workspace, str(pid)),
            ).fetchone()
            if row is None:
                raise HTTPException(422, "A completed source task from this project is required")
            return db.execute(
                "INSERT INTO p8_note(id,project_id,source_task_id,text,author,expires_at) "
                "VALUES(%s,%s,%s,%s,%s,clock_timestamp()+make_interval(days=>%s)) "
                "RETURNING id,source_task_id,text,author,expires_at",
                (uuid4(), pid, str(body.source_task_id), body.text, user.subject, body.ttl_days),
            ).fetchone()

    @routes.delete("/{pid}/memory/{note_id}")
    def forget(pid: UUID, note_id: UUID, user=Depends(auth)):
        if "review" not in user.capabilities:
            raise HTTPException(403, "Reviewer capability required")
        with engine.connect() as db:
            project(db, user.workspace, pid)
            if not db.execute(
                "DELETE FROM p8_note WHERE project_id=%s AND id=%s", (pid, note_id)
            ).rowcount:
                raise HTTPException(404, "Note unavailable")
        return {"removed": True}

    return routes
