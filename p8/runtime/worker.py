"""Lease-fenced worker. Dispatch intentions are committed before calling tool code."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event, Thread

import psycopg
from psycopg.types.json import Jsonb

from .contracts import Context, LeaseLost, Plan, encoded, resolve, validate_model
from .store import TaskStore, event, operation_rows


@dataclass(frozen=True)
class Lease:
    task_id: str
    owner: str
    fence: int

    @property
    def params(self):
        return self.task_id, self.owner, self.fence


FENCE = """task_id=%s AND owner=%s AND fence=%s AND status='running'
           AND lease_until>clock_timestamp() AND deadline>clock_timestamp()"""


class Runtime(TaskStore):
    def _claim(self, owner, workspace):
        clause = "AND workspace=%s" if workspace is not None else ""
        with self.connect() as db:
            row = db.execute("""SELECT *,deadline<=clock_timestamp() AS expired FROM p8_task
                WHERE (status='pending' OR (status='running' AND lease_until<=clock_timestamp()))
                """ + clause + " ORDER BY updated_at,task_id LIMIT 1 FOR UPDATE SKIP LOCKED",
                (workspace,) if workspace is not None else ()).fetchone()
            if row is None:
                return None
            if row["expired"]:
                self._stop(db, row, "timed_out")
                return True
            db.execute("""UPDATE p8_task SET status='running',owner=%s,fence=fence+1,
                lease_until=least(deadline,clock_timestamp()+make_interval(secs=>%s)),
                updated_at=clock_timestamp() WHERE task_id=%s""", (owner, self.lease_seconds, row["task_id"]))
            lease = Lease(row["task_id"], owner, row["fence"]+1)
            event(db, row["task_id"], "lease_acquired", owner=owner, fence=lease.fence,
                  recovered=row["status"] == "running")
            return lease

    def _owned(self, db, lease):
        # Acquire the row before reading the clock. A lock-only transaction can hold
        # this row past expiry without producing a new tuple for PostgreSQL to recheck.
        row = db.execute("""WITH locked AS MATERIALIZED (
            SELECT * FROM p8_task WHERE task_id=%s AND owner=%s AND fence=%s AND status='running'
            FOR UPDATE)
            SELECT * FROM locked WHERE lease_until>clock_timestamp() AND deadline>clock_timestamp()""",
            lease.params).fetchone()
        if row is None:
            raise LeaseLost("lease expired, canceled, or superseded")
        return row

    def _heartbeat(self, lease, stop, lost):
        while not stop.wait(self.lease_seconds / 3):
            try:
                with self.connect() as db:
                    self._owned(db, lease)
                    updated = db.execute("""UPDATE p8_task SET
                        lease_until=least(deadline,clock_timestamp()+make_interval(secs=>%s))
                        WHERE """ + FENCE, (self.lease_seconds, *lease.params)).rowcount
                if updated != 1:
                    lost.set()
                    return
            except (psycopg.Error, LeaseLost):
                lost.set()
                return

    def _check(self, lease, lost):
        if lost.is_set():
            raise LeaseLost("heartbeat unavailable")
        with self.connect() as db:
            self._owned(db, lease)

    @staticmethod
    def _batch(steps, ops, parallelism):
        if any(ops[step.id]["status"] in {"failed","uncertain"} for step in steps):
            return []
        ready = [s for s in steps if ops[s.id]["status"] in {"pending", "started"}
                 and all(ops[dep]["status"] == "completed" for dep in s.depends_on)]
        if not ready:
            return []
        if ops[ready[0].id]["effect"] not in {"pure","read"}:
            return ready[:1]
        return [s for s in ready if ops[s.id]["effect"] in {"pure","read"}][:parallelism]

    @staticmethod
    def _write_result(db, lease, step, status, *, output=None, error=None, reconciled=False):
        db.execute("""UPDATE p8_operation SET status=%s,output=%s,error=%s WHERE task_id=%s AND step_id=%s""",
                   (status, Jsonb(output) if output is not None else None, error, lease.task_id, step.id))
        event(db, lease.task_id, "operation_" + status, step=step.id, actor=step.actor, error=error,
              reconciled=reconciled)

    def _record(self, lease, step, status, **result):
        with self.connect() as db:
            self._owned(db, lease)
            self._write_result(db, lease, step, status, **result)

    def _execute(self, lease, lost, row, step, op, outputs):
        tool = self.registry.tools.get(step.tool)
        unavailable = "uncertain" if op["status"] == "started" and op["effect"] not in {"pure","read"} else "failed"
        role_steps = sum(s["actor"] == step.actor for s in row["plan"]["steps"])
        if (tool is None or tool.version != op["version"] or tool.effect != op["effect"]
                or not self.registry.permits(tool, step.actor, row["permissions"], role_steps)):
            self._record(lease, step, unavailable, error="tool_contract_unavailable")
            return
        try:
            args = validate_model(tool.input_model, resolve(step.arguments, outputs))
            arguments = args.model_dump(mode="json", by_alias=True)
            encoded(arguments)
        except (ValueError, TypeError, KeyError, IndexError):
            self._record(lease, step, unavailable, error="input_validation_failed")
            return
        ctx = Context(row["workspace"], lease.task_id, op["operation_id"], step.actor,
                      lambda: self._check(lease, lost), row["deadline"], lease.fence)
        recovery = op["status"] == "started" and tool.effect in {"external","physical"}
        if op["attempts"] >= 3:
            status = "uncertain" if tool.effect in {"idempotent","external","physical"} else "failed"
            self._record(lease, step, status, error="attempt_budget_exhausted")
            return
        with self.connect() as db:
            self._owned(db, lease)
            if op["status"] == "started":
                # JSONB can normalize decimal exponents when it writes the original
                # request. Use its typed equality, which distinguishes booleans from numbers.
                # Preserve every journaled field. Only restore explicitly declared read-only
                # defaults when the original plan also omitted the field.
                defaults = {}
                if tool.effect in {"pure", "read"}:
                    defaults = {key: value for key, value in tool.legacy_read_defaults if key not in step.arguments}
                matches = db.execute("""SELECT (%s::jsonb || arguments) = %s AS same FROM p8_operation
                    WHERE operation_id=%s""", (Jsonb(defaults), Jsonb(arguments), op["operation_id"])).fetchone()
                if not matches["same"]:
                    self._write_result(db, lease, step, unavailable, error="dispatch_arguments_changed")
                    return
            db.execute("""UPDATE p8_operation SET arguments=CASE WHEN status='started' THEN arguments ELSE %s END,
                status='started',attempts=attempts+1
                WHERE task_id=%s AND step_id=%s""",
                (Jsonb(arguments), lease.task_id, step.id))
            event(db, lease.task_id, "reconciliation_started" if recovery else "dispatch_intent",
                  step=step.id, operation_id=op["operation_id"], fence=lease.fence)
        try:
            ctx.check_active()
            if recovery:
                value = tool.reconcile(ctx, args) if tool.reconcile else None
                if value is None:
                    self._record(lease, step, "uncertain", error="external_outcome_unresolved")
                    return
            else:
                value = tool.function(ctx, args)
            output = validate_model(tool.output_model, value).model_dump(mode="json", by_alias=True)
            if len(encoded(output).encode()) > 2_000_000:
                raise ValueError("return references for large artifacts")
        except LeaseLost:
            raise
        except Exception as exc:
            # A timeout or malformed receipt can follow successful external execution.
            if tool.effect in {"external","physical"}:
                status = "started" if tool.reconcile and not recovery else "uncertain"
            elif isinstance(exc, (ConnectionError, TimeoutError)) and op["attempts"] < 2:
                status = "started"
            else:
                status = "uncertain" if tool.effect == "idempotent" else "failed"
            self._record(lease, step, status, error=type(exc).__name__)
            return
        self._record(lease, step, "completed", output=output, reconciled=recovery)

    def _advance(self, lease):
        with self.connect() as db:
            row = self._owned(db, lease)
            plan = Plan.from_dict(row["plan"])
            ops = {o["step_id"]: o for o in operation_rows(db, lease.task_id)}
            statuses = {ops[s.id]["status"] for s in plan.steps}
            final = ops[plan.steps[-1].id]
            if "uncertain" in statuses:
                status = "requires_intervention"
            elif "failed" in statuses:
                status = "failed"
            elif final["status"] == "completed":
                status = "completed" if final["output"].get("verified") is True else "failed"
                event(db, lease.task_id, "verification", step=final["step_id"], verified=status == "completed")
            else:
                status = "pending"
            db.execute("""UPDATE p8_task SET status=%s,owner=NULL,lease_until=NULL,
                updated_at=clock_timestamp() WHERE task_id=%s""", (status, lease.task_id))
            event(db, lease.task_id, "batch_finished", status=status)

    def work_once(self, worker_id, *, workspace=None):
        """Claim one ready batch. False means no eligible task. Suitable for repeated polling."""
        if not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 128:
            raise ValueError("invalid worker identity")
        lease = self._claim(worker_id, workspace)
        if not isinstance(lease, Lease):
            return bool(lease)
        stop, lost = Event(), Event()
        heartbeat = Thread(target=self._heartbeat, args=(lease, stop, lost), daemon=True)
        heartbeat.start()
        try:
            with self.connect() as db:
                row = self._owned(db, lease)
                plan = Plan.from_dict(row["plan"])
                ops = {op["step_id"]: op for op in operation_rows(db, lease.task_id)}
            # Work only on dependencies joined through the same durable task record.
            outputs = {key: op["output"] for key, op in ops.items() if op["status"] == "completed"}
            batch = self._batch(plan.steps, ops, self.parallelism)
            if len(batch) > 1:
                with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                    jobs = [pool.submit(self._execute, lease, lost, row, step, ops[step.id], outputs)
                            for step in batch]
                    for job in jobs:
                        job.result()
            elif batch:
                step = batch[0]
                self._execute(lease, lost, row, step, ops[step.id], outputs)
            self._advance(lease)
        except LeaseLost:
            pass  # The new owner, timeout sweeper, or cancel transaction controls the task.
        finally:
            stop.set()
            heartbeat.join(6)
        return True
