"""Measure dispatch lookup and bounded parallel orchestration on a disposable PostgreSQL DB.

Set P8_TEST_DSN and run python -m tests.runtime.measure_runtime, or run this
file from the repository root with PYTHONPATH=. . It emits JSON and leaves task traces
under newly generated workspace IDs. Only temporary tables are used for the index trial.
"""

import json
import os
from statistics import median
import time
from uuid import uuid4

import psycopg
from pydantic import BaseModel, Field

from p8.runtime import Plan, Registry, Runtime, Step, Tool


class Measure(BaseModel):
    value: int = Field(ge=1,le=4)


class Inputs(BaseModel):
    values: list[int]


class Verdict(BaseModel):
    verified: bool


def dispatch_index(db):
    db.execute("""CREATE TEMP TABLE p8_bench_queue (
        task_id text PRIMARY KEY,status text NOT NULL,lease_until timestamptz,updated_at timestamptz NOT NULL)
        ON COMMIT DROP""")
    db.execute("""INSERT INTO p8_bench_queue SELECT i::text,
        CASE WHEN i>59950 THEN 'pending' WHEN i>59850 THEN 'running' ELSE 'completed' END,
        now()+interval '1 hour', now()+i*interval '1 second' FROM generate_series(1,60000) i""")
    db.execute("ANALYZE p8_bench_queue")
    query = """SELECT task_id FROM p8_bench_queue WHERE
        status='pending' OR (status='running' AND lease_until<=clock_timestamp())
        ORDER BY updated_at,task_id LIMIT 1 FOR UPDATE SKIP LOCKED"""
    result = {}
    for phase in ("before","after"):
        if phase == "after":
            db.execute("""CREATE INDEX p8_bench_ready ON p8_bench_queue(updated_at,task_id)
                WHERE status IN ('running','pending')""")
            db.execute("ANALYZE p8_bench_queue")
        times = []
        for _ in range(8):
            explain = db.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + query).fetchone()[0][0]
            times.append(explain["Execution Time"])
        node = explain["Plan"]
        nodes = []
        while node:
            nodes.append(node["Node Type"])
            node = next(iter(node.get("Plans",[])),None)
        result[phase] = {"times_ms":times[1:], "median_ms":median(times[1:]),
                         "nodes":nodes, "local_hits":explain["Plan"]["Local Hit Blocks"],
                         "first_task":db.execute(query).fetchone()[0]}
    return result


def orchestration(dsn):
    def slow_lookup(ctx, args):
        time.sleep(0.12)
        return args

    registry = Registry()
    registry.register(Tool("lookup", Measure, Measure, slow_lookup, "read", effect="read"))
    registry.register(Tool("check", Inputs, Verdict,
                           lambda c,a: Verdict(verified=a.values==[1,2,3,4]), "read", effect="pure"))
    steps = tuple(Step(f"n{i}","lookup",{"value":i}) for i in range(1,5))
    check = Step("v","check",{"values":[{"$ref":s.id+".value"} for s in steps]},tuple(s.id for s in steps))
    plan = Plan((*steps,check),"check")
    values = {1:[],4:[]}
    traces = {1:[],4:[]}
    for repetition in range(6):
        for width in ((1,4) if repetition%2==0 else (4,1)):
            runtime = Runtime(dsn,registry,parallelism=width)
            ws = "bench-"+uuid4().hex
            task = runtime.submit(ws, "check four lookup results",plan,{"read"})
            start = time.perf_counter()
            while runtime.work_once("bench",workspace=ws):
                pass
            elapsed = 1000*(time.perf_counter()-start)
            record = runtime.get(ws,task)
            assert record["status"] == "completed"
            assert sum(o["attempts"] for o in record["operations"]) == 5
            if repetition:
                values[width].append(round(elapsed,3))
                traces[width].append(task)
    return {width:{"median_ms":median(values[width]),"samples_ms":values[width],
                   "verified":len(values[width]),"trace_ids":traces[width]} for width in values}


if __name__ == "__main__":
    dsn = os.getenv("P8_TEST_DSN") or os.environ["P8_TEST_DATABASE_URL"]
    Runtime(dsn, Registry()).initialize()
    with psycopg.connect(dsn) as db:
        server = db.execute("SELECT version()").fetchone()[0]
        queries = dispatch_index(db)
    print(json.dumps({"server":server,"dispatch_index":queries,"orchestration":orchestration(dsn)},indent=2))
