import asyncio
import hashlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from p8.runtime.contracts import Conflict, InvalidPlan, encoded
from .artifacts import Artifacts
from .auth import authenticator, load_principals
from .bootstrap import initialize, runtime
from . import projects
from .metrics import metrics as observer_metrics


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["research", "simulation", "inspection"]
    mode: Literal["single", "multi", "deterministic", "hybrid"] = "single"
    objective: str = Field(min_length=1, max_length=2048)
    parameters: dict = Field(default_factory=dict)
    request_id: str | None = Field(default=None, min_length=1, max_length=128)
    project_id: UUID | None = None
    use_project_memory: bool = False


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: str = Field(min_length=1, max_length=256)
    revision: int = Field(ge=0)
    decision: Literal["accept", "correct", "reject"]
    note: str = Field(min_length=1, max_length=2048)
    replacement: str | None = Field(default=None, max_length=4096)
    field: Literal["population", "sample", "outcome", "intervention", "comparator", "follow_up", "design"] | None = None


def kind_of(verifier):
    if verifier.startswith("embodied."):
        return "inspection"
    return "simulation" if "simul" in verifier else "research"


def api(engine=None, principals=None, storage=None):
    from p8 import science, embodied

    engine = engine or runtime()
    auth = authenticator(load_principals() if principals is None else principals)
    storage = storage or Artifacts(os.getenv("P8_ARTIFACTS", ".work/artifacts"))

    @asynccontextmanager
    async def lifespan(app):
        initialize(engine)
        try:
            yield
        finally:
            engine.close()

    app = FastAPI(title="P8 research and embodied workflows", version="0.1.2", lifespan=lifespan)
    app.include_router(projects.router(engine, auth))

    @app.exception_handler(psycopg.OperationalError)
    async def db_down(request, exc):
        return JSONResponse({"detail": "Persistence unavailable"}, status_code=503)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": "Resource unavailable"}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/live")
    def live():
        return {"alive": True}

    @app.get("/ready")
    def ready():
        with engine.connect() as db:
            db.execute("SELECT 1 FROM p8_task LIMIT 1")
        return {"ready": True}

    def previous_submission(workspace, request_id, digest):
        with engine.connect() as db:
            previous = db.execute(
                "SELECT task_id,application_context,application_context->>'submission_sha256' AS digest,permissions "
                "FROM p8_task WHERE workspace=%s AND request_id=%s", (workspace, request_id),
            ).fetchone()
        if previous and previous["digest"] is not None and previous["digest"] != digest:
            raise Conflict("request id reused for a different task")
        return previous

    @app.post("/api/tasks", status_code=202)
    def submit(body: Submission, user=Depends(auth)):
        if body.kind not in user.capabilities:
            raise HTTPException(403, "Capability is outside this member's scope")
        module = embodied if body.kind == "inspection" else science
        if len(json.dumps(body.parameters)) > 32768:
            raise HTTPException(422, "Task parameters exceed budget")
        digest = None
        previous = None
        if body.request_id is not None:
            # Identify the authenticated request independently of mutable project memory.
            payload = body.model_dump(mode="json", exclude={"request_id"})
            try:
                digest = hashlib.sha256(encoded(payload).encode()).hexdigest()
            except ValueError:
                raise HTTPException(422, "Task parameters must be finite JSON values") from None
            previous = previous_submission(user.workspace, body.request_id, digest)
            if previous and previous["digest"] is not None:
                return {"task_id": previous["task_id"]}
        try:
            plan = module.build_plan(body.kind, body.objective, body.parameters, body.mode)
            context = {}
            if body.use_project_memory and (
                body.project_id is None or body.kind != "research" or body.mode == "deterministic"
            ):
                raise HTTPException(
                    422, "Project memory requires a model-directed research task in a project"
                )
            if body.project_id:
                with engine.connect() as db:
                    projects.project(db, user.workspace, body.project_id)
                    context["project_id"] = str(body.project_id)
                    if body.use_project_memory:
                        if previous and "note_ids" in previous["application_context"]:
                            original = db.execute(
                                "SELECT data->'plan' AS plan FROM p8_event WHERE task_id=%s "
                                "AND kind='plan_accepted' ORDER BY id LIMIT 1", (previous["task_id"],),
                            ).fetchone()
                            if not original:
                                raise Conflict("Original submission record unavailable")
                            snapshot = next((s["arguments"].get("context", "") for s in original["plan"]["steps"]
                                             if s["id"] == "route" and s["tool"] == "model.choose"), "")
                            plan = projects.with_research_context(plan, snapshot)
                            context["note_ids"] = previous["application_context"]["note_ids"]
                        else:
                            notes = projects.notes(db, body.project_id, 3)
                            plan = projects.apply_memory(plan, notes)
                            context["note_ids"] = [str(n["id"]) for n in notes]
            permissions = {engine.registry.tools[step.tool].permission for step in plan.steps}
            if previous:
                # Pre-receipt tasks retain their original execution fingerprint and scope.
                permissions = previous["permissions"]
            elif digest is not None:
                context["submission_sha256"] = digest
            task_id = engine.submit(
                user.workspace,
                body.objective,
                plan,
                permissions,
                request_id=body.request_id,
                max_steps=64,
                application_context=context,
            )
        except Conflict:
            # Concurrent submissions may have captured different notes before either commit.
            if digest is not None:
                winner = previous_submission(user.workspace, body.request_id, digest)
                if winner and winner["digest"] is not None:
                    return {"task_id": winner["task_id"]}
            raise
        except (InvalidPlan, ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from None
        return {"task_id": task_id}

    @app.get("/api/tasks")
    def list_tasks(
        user=Depends(auth),
        limit: int = Query(50, ge=1, le=200),
        before: UUID | None = None,
        project_id: UUID | None = None,
    ):
        with engine.connect() as db:
            where = "workspace=%s"
            params = [user.workspace]
            if project_id:
                projects.project(db, user.workspace, project_id)
                where += " AND application_context->>'project_id'=%s"
                params.append(str(project_id))
            if before:
                cursor = db.execute(
                    "SELECT created_at,task_id FROM p8_task WHERE " + where + " AND task_id=%s",
                    [*params, str(before)],
                ).fetchone()
                if cursor is None:
                    raise HTTPException(404, "Cursor unavailable")
                where += " AND (created_at,task_id)<(%s,%s)"
                params.extend((cursor["created_at"], cursor["task_id"]))
            rows = db.execute(
                "SELECT task_id,objective,status,created_at,plan->>'verifier' AS verifier "
                "FROM p8_task WHERE " + where + " ORDER BY created_at DESC,task_id DESC LIMIT %s",
                [*params, limit],
            ).fetchall()
        for row in rows:
            row["kind"] = kind_of(row.pop("verifier"))
        return {"tasks": rows}

    def view(workspace, task_id):
        row = engine.get(workspace, str(task_id))
        status = row["status"]
        verifier = row["plan"]["verifier"]
        artifact = diagnostic = rev = None
        if status in {"completed", "failed"}:
            final_id = row["plan"]["steps"][-1]["id"]
            final = next(op for op in row["operations"] if op["step_id"] == final_id)
            output = final["output"]
            if final["tool"] == verifier and final["status"] == "completed" and output:
                if status == "completed" and output.get("verified") is True:
                    artifact = output.get("artifact")
                elif status == "failed" and output.get("verified") is False:
                    diagnostic = output.get("artifact")
            if artifact is not None:
                with engine.connect() as db:
                    rev = db.execute(
                        "SELECT revision,artifact FROM p8_review WHERE task_id=%s "
                        "ORDER BY revision DESC LIMIT 1",
                        (str(task_id),),
                    ).fetchone()
        return {
            "task_id": str(task_id),
            "status": status,
            "kind": kind_of(verifier),
            "objective": row["objective"],
            "revision": rev["revision"] if rev else 0,
            "artifact": rev["artifact"] if rev else artifact,
            "diagnostic_artifact": diagnostic,
            "operations": row["operations"],
            "events": row["events"],
            "plan": row["plan"],
            "project_id": row["application_context"].get("project_id"),
        }

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: UUID, user=Depends(auth)):
        return view(user.workspace, task_id)

    @app.get("/api/tasks/{task_id}/replay")
    def replay(task_id: UUID, user=Depends(auth)):
        return engine.replay(user.workspace, str(task_id))

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel(task_id: UUID, user=Depends(auth)):
        row = engine.get(user.workspace, str(task_id))
        if kind_of(row["plan"]["verifier"]) not in user.capabilities:
            raise HTTPException(403, "Cancellation unavailable to this member")
        return {"status": engine.cancel(user.workspace, str(task_id))}

    @app.get("/api/tasks/{task_id}/events")
    async def events(
        task_id: UUID, request: Request, after: int = Query(0, ge=0, le=2**63-1),
        last_event_id: int = Header(0, ge=0, le=2**63-1), user=Depends(auth),
    ):
        def poll(cursor):
            with engine.connect() as db:
                row = db.execute(
                    "SELECT status FROM p8_task WHERE workspace=%s AND task_id=%s",
                    (user.workspace, str(task_id)),
                ).fetchone()
                if row is None:
                    raise KeyError(task_id)
                items = db.execute(
                    "SELECT id,kind,data,created_at FROM p8_event WHERE task_id=%s AND id>%s "
                    "ORDER BY id LIMIT 100",
                    (str(task_id), cursor),
                ).fetchall()
                return items, row["status"] not in {"pending", "running"}

        cursor = max(after, last_event_id)
        initial = await asyncio.to_thread(poll, cursor)

        async def stream():
            batch, terminal = initial
            cursor = max(after, last_event_id)
            while not await request.is_disconnected():
                for item in batch:
                    cursor = item["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(jsonable_encoder(item))}\n\n"
                if terminal and len(batch) < 100:
                    break
                yield ": heartbeat\n\n"
                await asyncio.sleep(0.6)
                batch, terminal = await asyncio.to_thread(poll, cursor)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/api/tasks/{task_id}/reviews")
    def review(task_id: UUID, body: Review, user=Depends(auth)):
        if "review" not in user.capabilities:
            raise HTTPException(403, "Reviewer capability required")
        current = view(user.workspace, task_id)
        if current["kind"] != "research" or current["artifact"] is None:
            raise HTTPException(409, "Research artifact unavailable")
        if body.revision != current["revision"]:
            raise HTTPException(409, "Research artifact has a newer revision")
        try:
            updated = science.review(
                current["artifact"],
                body.claim_id,
                body.note,
                body.decision,
                user.subject,
                body.replacement,
                **({"field": body.field} if body.field is not None else {}),
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from None
        with engine.connect() as db:
            inserted = db.execute(
                "INSERT INTO p8_review (task_id,revision,subject,artifact) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT DO NOTHING RETURNING revision",
                (str(task_id), body.revision + 1, user.subject, Jsonb(updated)),
            ).fetchone()
            if inserted is None:
                raise HTTPException(409, "Research artifact has a newer revision")
        return view(user.workspace, task_id)

    @app.get("/api/tasks/{task_id}/export")
    def export(task_id: UUID, user=Depends(auth)):
        current = view(user.workspace, task_id)
        if current["artifact"] is None:
            raise HTTPException(409, "Artifact unavailable")
        path, digest, size = storage.export(user.workspace, current["artifact"])
        revision = current["revision"]
        with engine.connect() as db:
            db.execute(
                "INSERT INTO p8_export(task_id,revision,sha256,size_bytes) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT DO NOTHING",
                (str(task_id), revision, digest, size),
            )
        return FileResponse(
            path,
            media_type="application/json",
            filename=f"{task_id}-r{revision}.json",
            headers={"ETag": '"' + digest + '"'},
        )

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics(request: Request):
        return observer_metrics(engine, request)

    static = Path(os.getenv("P8_STATIC", "frontend/dist"))
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True), name="workspace")
    return app
