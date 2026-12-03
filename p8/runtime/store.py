"""PostgreSQL journal. Every state change and its corresponding event commit together."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from uuid import NAMESPACE_URL, uuid4, uuid5

import psycopg
from psycopg.rows import dict_row
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .contracts import Conflict, InvalidPlan, Plan, Registry, encoded
from .migrations import migrate


DDL = """
CREATE TABLE IF NOT EXISTS p8_task (
    task_id text PRIMARY KEY, workspace text NOT NULL, objective text NOT NULL,
    request_id text, fingerprint text NOT NULL,
    status text NOT NULL CHECK(status IN ('pending','running','completed','failed',
        'canceled','timed_out','requires_intervention')),
    plan jsonb NOT NULL, permissions jsonb NOT NULL, max_steps integer NOT NULL,
    revisions integer NOT NULL DEFAULT 1, owner text, fence bigint NOT NULL DEFAULT 0,
    lease_until timestamptz, deadline timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(workspace, request_id)
);
CREATE INDEX IF NOT EXISTS p8_ready ON p8_task(updated_at,task_id)
    WHERE status IN ('running','pending');
CREATE INDEX IF NOT EXISTS p8_workspace_tasks ON p8_task(workspace,created_at DESC,task_id DESC);
CREATE TABLE IF NOT EXISTS p8_operation (
    operation_id text PRIMARY KEY, task_id text NOT NULL REFERENCES p8_task(task_id),
    step_id text NOT NULL, tool text NOT NULL, version text NOT NULL, actor text NOT NULL,
    effect text NOT NULL, position integer NOT NULL, status text NOT NULL CHECK(status IN
        ('pending','started','completed','failed','uncertain','retired')), attempts integer NOT NULL DEFAULT 0,
    arguments jsonb, output jsonb, error text, UNIQUE(task_id,step_id)
);
CREATE TABLE IF NOT EXISTS p8_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, task_id text NOT NULL REFERENCES p8_task(task_id),
    kind text NOT NULL, data jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS p8_task_events ON p8_event(task_id,id);
CREATE TABLE IF NOT EXISTS p8_memory (
    workspace text NOT NULL, key text NOT NULL, revision integer NOT NULL,
    source_operation text REFERENCES p8_operation(operation_id), expires_at timestamptz,
    PRIMARY KEY (workspace,key)
);
"""


CONTEXT_MIGRATION = "ALTER TABLE p8_task ADD COLUMN IF NOT EXISTS application_context jsonb NOT NULL DEFAULT '{}'"


def event(db, task_id, kind, **data):
    db.execute("INSERT INTO p8_event(task_id,kind,data) VALUES (%s,%s,%s)",
               (task_id, kind, Jsonb(data)))


def task_row(db, workspace, task_id, *, lock=False):
    query = "SELECT * FROM p8_task WHERE workspace=%s AND task_id=%s"
    row = db.execute(query + (" FOR UPDATE" if lock else ""), (workspace, task_id)).fetchone()
    if row is None:
        raise KeyError(task_id)
    return row


def operation_rows(db, task_id):
    return db.execute("SELECT * FROM p8_operation WHERE task_id=%s ORDER BY position,step_id",
                      (task_id,)).fetchall()


class TaskStore:
    def __init__(self, dsn: str, registry: Registry, *, lease_seconds=15, parallelism=4, pool_size=0):
        if not 1 <= lease_seconds <= 300 or type(parallelism) is not int or not 1 <= parallelism <= 16:
            raise ValueError("invalid worker limits")
        if type(pool_size) is not int or not 0 <= pool_size <= 64:
            raise ValueError("invalid database pool size")
        self.dsn = dsn
        self.registry = registry
        self.lease_seconds = lease_seconds
        self.parallelism = parallelism
        settings = conninfo_to_dict(dsn).get("options", "")
        self._connection_options = dict(row_factory=dict_row, connect_timeout=5,
                                        options=(settings + " -c statement_timeout=10000 -c lock_timeout=5000").strip())
        self._pool = None
        if pool_size:
            self._pool = ConnectionPool(dsn, kwargs=self._connection_options, min_size=0,
                                        max_size=pool_size, max_waiting=64, timeout=5, open=True)

    def connect(self):
        if self._pool:
            return self._pool.connection()
        return psycopg.connect(self.dsn, **self._connection_options)

    def close(self):
        if self._pool:
            self._pool.close()

    def initialize(self):
        with self.connect() as db:
            migrate(db, "runtime", 703871244016, (DDL, CONTEXT_MIGRATION))

    def _insert_operation(self, db, task_id, step, position):
        tool = self.registry.tools[step.tool]
        operation_id = str(uuid5(NAMESPACE_URL, f"p8:{task_id}:{step.id}"))
        db.execute("""INSERT INTO p8_operation
            (operation_id,task_id,step_id,tool,version,actor,effect,position,status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'pending')""",
            (operation_id, task_id, step.id, tool.name, tool.version, step.actor, tool.effect, position))

    def submit(self, workspace, objective, plan: Plan, permissions, *, request_id=None,
               max_steps=32, timeout_seconds=300, application_context=None):
        if not isinstance(workspace, str) or not 1 <= len(workspace) <= 256:
            raise ValueError("invalid workspace")
        if not isinstance(objective, str) or not 1 <= len(objective.strip()) <= 16384:
            raise ValueError("invalid objective")
        if request_id is not None and (not isinstance(request_id, str) or not 1 <= len(request_id) <= 256):
            raise ValueError("invalid request id")
        encoded([workspace, request_id])
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 86400:
            raise ValueError("invalid timeout")
        permissions = sorted(set(permissions))
        if type(max_steps) is not int or not 1 <= len(plan.steps) <= max_steps <= 256:
            raise InvalidPlan("invalid operation budget")
        raw = plan.to_dict()
        if len(encoded(raw).encode()) > 524288:
            raise InvalidPlan("plan exceeds budget")
        plan = Plan.from_dict(raw)
        application_context = {} if application_context is None else application_context
        context_json = encoded(application_context)
        if not isinstance(application_context, dict) or len(context_json.encode()) > 8192:
            raise ValueError("invalid application context")
        application_context = json.loads(context_json)
        identity = [objective, raw, permissions, max_steps, timeout_seconds]
        if application_context:
            identity.append(application_context)
        fingerprint = hashlib.sha256(encoded(identity).encode()).hexdigest()
        task_id = str(uuid4())
        with self.connect() as db:
            row = db.execute("""INSERT INTO p8_task
                (task_id,workspace,objective,status,plan,permissions,request_id,fingerprint,max_steps,deadline,application_context)
                VALUES (%s,%s,%s,'pending',%s,%s,%s,%s,%s,clock_timestamp()+make_interval(secs=>%s),%s)
                ON CONFLICT (workspace,request_id) DO NOTHING RETURNING task_id""",
                (task_id, workspace, objective, Jsonb(raw), Jsonb(permissions), request_id, fingerprint,
                 max_steps, timeout_seconds, Jsonb(application_context))).fetchone()
            if row is None:
                prior = db.execute("SELECT task_id,fingerprint FROM p8_task WHERE workspace=%s AND request_id=%s",
                                   (workspace, request_id)).fetchone()
                if prior["fingerprint"] != fingerprint:
                    raise Conflict("request id reused for a different task")
                return prior["task_id"]
            self.registry.validate(plan, permissions, max_steps)
            for index, step in enumerate(plan.steps):
                self._insert_operation(db, task_id, step, index)
            event(db, task_id, "plan_accepted", revision=1, plan=raw)
            return task_id

    def get(self, workspace, task_id):
        with self.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = task_row(db, workspace, task_id)
            row["operations"] = operation_rows(db, task_id)
            row["events"] = db.execute("SELECT id,kind,data,created_at FROM p8_event WHERE task_id=%s ORDER BY id",
                                       (task_id,)).fetchall()
            return row

    def list_tasks(self, workspace, limit=50, before=None):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("invalid page size")
        with self.connect() as db:
            params = [workspace]
            clause = ""
            if before:
                cursor = task_row(db, workspace, before)
                clause = " AND (created_at,task_id) < (%s,%s)"
                params.extend((cursor["created_at"], before))
            return db.execute("SELECT task_id,workspace,objective,status,created_at,updated_at FROM p8_task "
                              "WHERE workspace=%s" + clause + " ORDER BY created_at DESC,task_id DESC LIMIT %s",
                              [*params, limit]).fetchall()

    def replay(self, workspace, task_id):
        """Read a consistent historical snapshot. No tool/model lookup or execution."""
        row = self.get(workspace, task_id)
        return {key: row[key] for key in ("task_id","workspace","objective","status","plan","operations","events")}

    def remember(self, workspace, key, task_id, step_id, *, expected_revision=0, ttl_seconds=86400):
        """Publish a workspace-scoped, expiring reference to a completed task's output."""
        if not isinstance(key, str) or not 1 <= len(key) <= 128 or not 1 <= ttl_seconds <= 31536000:
            raise ValueError("invalid memory key or lifetime")
        with self.connect() as db:
            row = task_row(db, workspace, task_id)
            if row["status"] != "completed":
                raise Conflict("only completed tasks can publish memory")
            source = db.execute("""SELECT operation_id FROM p8_operation WHERE task_id=%s AND step_id=%s
                                    AND status='completed'""", (task_id, step_id)).fetchone()
            if source is None:
                raise KeyError(step_id)
            params = (source["operation_id"], ttl_seconds, workspace, key)
            if expected_revision == 0:
                changed = db.execute("""INSERT INTO p8_memory(source_operation,expires_at,workspace,key,revision)
                    VALUES (%s,clock_timestamp()+make_interval(secs=>%s),%s,%s,1)
                    ON CONFLICT DO NOTHING RETURNING revision""", params).fetchone()
            else:
                changed = db.execute("""UPDATE p8_memory SET source_operation=%s,
                    expires_at=clock_timestamp()+make_interval(secs=>%s),revision=revision+1
                    WHERE workspace=%s AND key=%s AND revision=%s RETURNING revision""",
                    (*params, expected_revision)).fetchone()
            if not changed:
                raise Conflict("memory revision changed")
            return changed["revision"]

    def recall(self, workspace, key):
        with self.connect() as db:
            return db.execute("""SELECT m.key,m.revision,m.expires_at,o.task_id,o.step_id,o.version,o.output
                FROM p8_memory m JOIN p8_operation o ON o.operation_id=m.source_operation
                JOIN p8_task t ON t.task_id=o.task_id AND t.workspace=m.workspace
                WHERE m.workspace=%s AND m.key=%s AND m.expires_at>clock_timestamp()""",
                (workspace, key)).fetchone()

    def forget(self, workspace, key, *, expected_revision):
        with self.connect() as db:
            row = db.execute("""UPDATE p8_memory SET source_operation=NULL,expires_at=NULL,revision=revision+1
                WHERE workspace=%s AND key=%s AND revision=%s AND source_operation IS NOT NULL
                RETURNING revision""", (workspace,key,expected_revision)).fetchone()
            if row is None:
                raise Conflict("memory revision changed or reference was removed")
            return row["revision"]

    @staticmethod
    def _stop(db, row, target):
        db.execute("""UPDATE p8_operation SET status='uncertain',error=%s
            WHERE task_id=%s AND status='started' AND effect IN ('physical','external','idempotent')""",
            (target, row["task_id"]))
        # The worker may have journaled an ambiguous outcome just before cancellation
        # or expiry, without having finalized the task's batch yet.
        ambiguous = db.execute("""SELECT step_id FROM p8_operation WHERE task_id=%s
                                  AND status='uncertain' ORDER BY position""",
                               (row["task_id"],)).fetchall()
        final = "requires_intervention" if ambiguous else target
        db.execute("""UPDATE p8_task SET status=%s,owner=NULL,lease_until=NULL,fence=fence+1,
                      updated_at=clock_timestamp() WHERE task_id=%s""", (final, row["task_id"]))
        event(db, row["task_id"], target, status=final, uncertain=[op["step_id"] for op in ambiguous])
        return final

    def cancel(self, workspace, task_id):
        with self.connect() as db:
            row = task_row(db, workspace, task_id, lock=True)
            if row["status"] in {"pending", "running"}:
                return self._stop(db, row, "canceled")
            return row["status"]

    def replan(self, workspace, task_id, new_plan, *, expected_revision=None):
        """Replace unstarted work between batches. Preserve all attempted operation identities."""
        raw = new_plan.to_dict()
        new_plan = Plan.from_dict(raw)
        with self.connect() as db:
            row = task_row(db, workspace, task_id, lock=True)
            if expected_revision is not None and expected_revision != row["revisions"]:
                raise Conflict("plan revision changed")
            if row["status"] not in {"pending","failed"} or row["revisions"] >= 4:
                raise Conflict("task state or revision budget prevents replanning")
            old = Plan.from_dict(row["plan"])
            if old.verifier != new_plan.verifier:
                raise InvalidPlan("changing verification policy is forbidden")
            self.registry.validate(new_plan, row["permissions"], row["max_steps"])
            current = {op["step_id"]: op for op in operation_rows(db, task_id)}
            if current[old.steps[-1].id]["version"] != self.registry.tools[new_plan.verifier].version:
                raise Conflict("verifier version changed since submission")
            proposed = {step["id"]: step for step in raw["steps"]}
            previous = {step["id"]: step for step in old.to_dict()["steps"]}
            for step_id, op in current.items():
                if op["status"] in {"started","uncertain"}:
                    raise Conflict("unresolved operation prevents replanning")
                if op["status"] == "completed" and proposed.get(step_id) != previous.get(step_id):
                    raise Conflict("cannot change a completed operation")
                if step_id in proposed and op["status"] in {"retired","failed"}:
                    raise Conflict("use a new id for a replacement operation")
                if step_id in proposed and proposed[step_id] != previous[step_id]:
                    raise Conflict("use a new id for a changed operation")
            additions = [step for step in new_plan.steps if step.id not in current]
            if len(current) + len(additions) > row["max_steps"]:
                raise Conflict("cumulative operation budget exhausted")
            counts = Counter(op["actor"] for op in current.values())
            counts.update(step.actor for step in additions)
            for step in additions:
                if not self.registry.permits(self.registry.tools[step.tool], step.actor,
                                             row["permissions"], counts[step.actor]):
                    raise Conflict("cumulative specialist operation budget exhausted")
            for position, step in enumerate(new_plan.steps):
                if step.id in current:
                    db.execute("UPDATE p8_operation SET position=%s WHERE task_id=%s AND step_id=%s",
                               (position, task_id, step.id))
                else:
                    self._insert_operation(db, task_id, step, position)
            for removed in current.keys() - proposed.keys():
                db.execute("UPDATE p8_operation SET status='retired' WHERE task_id=%s AND step_id=%s",
                           (task_id, removed))
            db.execute("""UPDATE p8_task SET plan=%s,revisions=revisions+1,status='pending',updated_at=clock_timestamp()
                       WHERE task_id=%s""", (Jsonb(raw), task_id))
            event(db, task_id, "plan_accepted", revision=row["revisions"]+1, plan=raw)
