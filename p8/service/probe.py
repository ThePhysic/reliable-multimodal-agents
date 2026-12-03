"""Operator-only disposable ledger for validating the external-commit crash window."""

import json
import os
import sys
import time
from uuid import uuid4

import psycopg
from pydantic import BaseModel
from p8.runtime import Plan, Step, Tool


class Delay(BaseModel):
    pass


class Receipt(BaseModel):
    operation: str
    deliveries: int


class Check(BaseModel):
    receipt: Receipt


class Verdict(BaseModel):
    verified: bool
    deliveries: int


def connect():
    return psycopg.connect(os.environ["P8_DSN"], connect_timeout=3)


def inspect_receipt(ctx, args):
    with connect() as db:
        row = db.execute(
            "SELECT deliveries FROM p8_probe_ledger WHERE operation=%s AND task=%s",
            (ctx.operation_id, ctx.task_id),
        ).fetchone()
    return Receipt(operation=ctx.operation_id, deliveries=row[0]) if row else None


def deliver(ctx, args):
    ctx.check_active()
    with connect() as db:
        row = db.execute(
            """INSERT INTO p8_probe_ledger(operation,task,deliveries) VALUES (%s,%s,1)
            ON CONFLICT(operation) DO UPDATE SET deliveries=p8_probe_ledger.deliveries+1 RETURNING deliveries""",
            (ctx.operation_id, ctx.task_id),
        ).fetchone()
    # The independent commit is now visible. Terminate the worker in this window.
    time.sleep(30)
    return Receipt(operation=ctx.operation_id, deliveries=row[0])


def verify(ctx, args):
    with connect() as db:
        row = db.execute(
            "SELECT deliveries FROM p8_probe_ledger WHERE operation=%s AND task=%s",
            (args.receipt.operation, ctx.task_id),
        ).fetchone()
    return Verdict(
        verified=bool(row and row[0] == args.receipt.deliveries == 1), deliveries=row[0] if row else 0
    )


def register(registry):
    registry.register(
        Tool(
            "probe.deliver",
            Delay,
            Receipt,
            deliver,
            "probe.deliver",
            effect="external",
            reconcile=inspect_receipt,
        )
    )
    registry.register(Tool("probe.verify", Check, Verdict, verify, "probe.verify", effect="pure"))


def main():
    from .bootstrap import runtime

    engine = runtime()
    if sys.argv[1] == "submit":
        with connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS p8_probe_ledger (operation text PRIMARY KEY,task text NOT NULL,deliveries int NOT NULL)"
            )
        plan = Plan(
            (
                Step("deliver", "probe.deliver"),
                Step("verify", "probe.verify", {"receipt": {"$ref": "deliver"}}, ("deliver",)),
            ),
            "probe.verify",
        )
        print(
            engine.submit(
                "operations-probe",
                "Verify worker replacement across independent commit",
                plan,
                {"probe.deliver", "probe.verify"},
                request_id=str(uuid4()),
            )
        )
    elif sys.argv[1] == "status":
        row = engine.get("operations-probe", sys.argv[2])
        with connect() as db:
            ledger = db.execute(
                "SELECT deliveries FROM p8_probe_ledger WHERE task=%s", (sys.argv[2],)
            ).fetchall()
        print(
            json.dumps(
                {
                    "status": row["status"],
                    "owner": row["owner"],
                    "deliveries": [r[0] for r in ledger],
                    "operations": [
                        {k: o[k] for k in ("step_id", "status", "attempts")} for o in row["operations"]
                    ],
                    "events": [
                        {"kind": e["kind"], "data": e["data"]}
                        for e in row["events"]
                        if e["kind"] != "plan_accepted"
                    ],
                }
            )
        )
    else:
        raise SystemExit("Use submit or status TASK_ID")
    engine.close()


if __name__ == "__main__":
    main()
