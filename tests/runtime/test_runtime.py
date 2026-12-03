from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4
from threading import Event

import pytest
from pydantic import BaseModel

from p8.runtime import AgentPolicy, Conflict, InvalidPlan, LeaseLost, Observation, Plan, Registry, Runtime, Step, Tool
from crash_worker import Value, Verification, plan as dispatch_plan, registry as dispatch_registry


class Sum(BaseModel):
    left: int
    right: int


def registry():
    reg = Registry()
    reg.register(Tool("number", Value, Value, lambda ctx,a: a, "numbers", effect="pure"))
    reg.register(Tool("check", Sum, Verification, lambda ctx,a: {"verified":a.left+a.right==42},
                      "verify", effect="pure"))
    return reg


def plan():
    return Plan((Step("left", "number", {"value":20}, actor="retriever"),
                 Step("right", "number", {"value":22}, actor="analyst"),
                 Step("check", "check", {"left":{"$ref":"left.value"}, "right":{"$ref":"right.value"}},
                      ("left","right"), "verifier")), "check", "multi")


@pytest.fixture
def db_runtime():
    dsn = os.environ.get("P8_TEST_DSN") or os.environ.get("P8_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("P8_TEST_DSN enables the PostgreSQL integration suite")
    runtime = Runtime(dsn, registry(), lease_seconds=2)
    runtime.initialize()
    return runtime, uuid4().hex


def run(runtime, workspace):
    for _ in range(20):
        if not runtime.work_once("tester", workspace=workspace):
            return
    pytest.fail("workflow never drained")


def test_planning_authority_references_and_bounds():
    reg = registry()
    reg.validate(plan(), {"numbers", "verify"})
    with pytest.raises(InvalidPlan):
        reg.validate(plan(), {"numbers"})
    with pytest.raises(InvalidPlan):
        reg.validate(plan(), {"numbers","verify"}, max_steps=2)
    for change in ("left.missing","unrelated.value"):
        raw = plan().to_dict()
        raw["steps"][-1]["arguments"]["right"] = {"$ref":change}
        with pytest.raises(InvalidPlan):
            reg.validate(Plan.from_dict(raw), {"numbers","verify"})
    raw = plan().to_dict()
    raw["steps"][0]["arguments"]["value"] = "20"
    with pytest.raises(ValueError):
        reg.validate(Plan.from_dict(raw), {"numbers","verify"})
    with pytest.raises(ValueError):
        reg.register(reg.tools["check"])
    limited = Registry([AgentPolicy("retriever", frozenset({"numbers"})),
                        AgentPolicy("analyst", frozenset({"numbers"})),
                        AgentPolicy("verifier", frozenset({"verify"}))])
    for tool in reg.tools.values():
        limited.register(tool)
    limited.validate(plan(), {"numbers","verify"})
    raw = plan().to_dict()
    raw["steps"][-1]["actor"] = "retriever"
    with pytest.raises(InvalidPlan):
        limited.validate(Plan.from_dict(raw), {"numbers","verify"})


def test_observation_future_or_stale():
    now = datetime.now(timezone.utc)
    frame = Observation(id="cam-20", source="robot-camera", artifact="frames/20", modality="image",
                        provenance="observed", captured_at=now)
    assert frame.is_current(5, now + timedelta(seconds=5))
    assert not frame.is_current(5, now - timedelta(seconds=1))
    assert not frame.is_current(5, now + timedelta(seconds=6))


def test_concurrent_submissions_replay_and_memory(db_runtime):
    rt, ws = db_runtime
    def submit(_):
        return rt.submit(ws, "add two values", plan(), {"numbers","verify"}, request_id="stable")
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = list(pool.map(submit, range(6)))
    assert len(set(tasks)) == 1
    task = tasks[0]
    assert Runtime(rt.dsn, Registry()).submit(ws, "add two values", plan(), {"numbers", "verify"},
                                             request_id="stable") == task
    with pytest.raises(Conflict):
        rt.submit(ws, "different", plan(), {"numbers","verify"}, request_id="stable")
    with pytest.raises(KeyError):
        rt.get("unrelated", task)
    run(rt, ws)
    snapshot = rt.get(ws, task)
    assert snapshot["status"] == "completed"
    assert [op["attempts"] for op in snapshot["operations"]] == [1,1,1]
    assert set(op["actor"] for op in snapshot["operations"]) == {"retriever","analyst","verifier"}
    assert rt.list_tasks(ws, 1)[0]["task_id"] == task
    assert rt.list_tasks(ws, 1, before=task) == []
    # A completely empty tool registry can replay a recorded run.
    assert Runtime(rt.dsn, Registry()).replay(ws, task)["operations"] == snapshot["operations"]
    assert rt.remember(ws,"verified-total",task,"check") == 1
    assert rt.recall(ws,"verified-total")["output"] == {"verified": True}
    assert rt.recall("other","verified-total") is None
    with pytest.raises(Conflict):
        rt.remember(ws,"verified-total",task,"left",expected_revision=0)
    assert rt.forget(ws,"verified-total",expected_revision=1) == 2
    assert rt.recall(ws,"verified-total") is None
    assert rt.replay(ws,task)["status"] == "completed"


@pytest.mark.parametrize("can_reconcile,expected", [(True,"completed"),(False,"requires_intervention")])
def test_process_kill_after_external_commit(db_runtime, can_reconcile, expected):
    fixture, ws = db_runtime
    rt = Runtime(fixture.dsn, dispatch_registry(fixture.dsn,reconcile=can_reconcile), lease_seconds=1)
    with rt.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS p8_test_receipt(
                      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,operation_id text,value int)""")
    task = rt.submit(ws,"dispatch once and verify",dispatch_plan(),{"dispatch","verify"})
    env = dict(os.environ, P8_TEST_DSN=rt.dsn, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    child = subprocess.run([sys.executable,str(Path(__file__).with_name("crash_worker.py")),ws],env=env,timeout=20)
    assert child.returncode == 77
    checkpoint = rt.get(ws,task)
    assert checkpoint["status"] == "running" and checkpoint["operations"][0]["status"] == "started"
    limit = time.monotonic()+6
    while rt.get(ws,task)["status"] == "running" and time.monotonic() < limit:
        if not rt.work_once("replacement", workspace=ws):
            time.sleep(.05)
    run(rt,ws)
    snapshot = rt.replay(ws,task)
    assert snapshot["status"] == expected
    with rt.connect() as db:
        receipts = db.execute("SELECT count(*) AS n FROM p8_test_receipt WHERE operation_id=%s",
                              (snapshot["operations"][0]["operation_id"],)).fetchone()
    assert receipts["n"] == 1
    assert sum(e["kind"] == "dispatch_intent" and e["data"]["step"]=="send" for e in snapshot["events"]) == 1
    if can_reconcile:
        assert any(e["data"].get("reconciled") for e in snapshot["events"])


def test_stale_fence_cancellation_and_timeout(db_runtime):
    rt, ws = db_runtime
    task = rt.submit(ws,"test fence",plan(),{"numbers","verify"})
    lease = rt._claim("stale",ws)
    with rt.connect() as db:
        db.execute("UPDATE p8_task SET lease_until=clock_timestamp() WHERE task_id=%s",(task,))
    next_lease = rt._claim("new",ws)
    with pytest.raises(LeaseLost):
        rt._record(lease,plan().steps[0],"completed",output={"value":100})
    assert rt.cancel(ws,task) == "canceled"
    with pytest.raises(LeaseLost):
        rt._advance(next_lease)
    expiring = rt.submit(ws,"timeout",plan(),{"numbers","verify"})
    with rt.connect() as db:
        db.execute("UPDATE p8_task SET deadline=clock_timestamp() WHERE task_id=%s",(expiring,))
    assert rt.work_once("worker",workspace=ws)
    assert rt.get(ws,expiring)["status"] == "timed_out"


def test_partial_checkpoint_replan_and_failed_verification(db_runtime):
    rt, ws = db_runtime
    rt.parallelism = 1
    task = rt.submit(ws,"add",plan(),{"numbers","verify"})
    assert rt.work_once("worker",workspace=ws)
    raw = plan().to_dict()
    raw["steps"][0]["arguments"]["value"] = 1
    with pytest.raises(Conflict):
        rt.replan(ws,task,Plan.from_dict(raw))
    raw = plan().to_dict()
    raw["steps"][1].update(id="replacement",arguments={"value":99})
    raw["steps"][-1].update(id="review",depends_on=["left","replacement"],
                            arguments={"left":{"$ref":"left.value"},"right":{"$ref":"replacement.value"}})
    rt.replan(ws,task,Plan.from_dict(raw))
    run(rt,ws)
    result = rt.get(ws,task)
    assert result["status"] == "failed"
    assert len([e for e in result["events"] if e["kind"]=="plan_accepted"]) == 2
    assert sum(o["attempts"] for o in result["operations"] if o["step_id"]=="left") == 1


@pytest.mark.parametrize("action", ["cancel", "expire"])
def test_stop_preserves_uncertainty_already_recorded_by_worker(db_runtime, monkeypatch, action):
    fixture, workspace = db_runtime
    tools = Registry()
    def ambiguous(ctx, args):
        raise TimeoutError("Receipt unavailable")
    for tool in dispatch_registry(fixture.dsn).tools.values():
        tools.register(replace(tool, function=ambiguous, reconcile=None) if tool.name == "send" else tool)
    rt = Runtime(fixture.dsn, tools)
    task = rt.submit(workspace, "Check an uncertain receipt", dispatch_plan(), {"dispatch", "verify"})
    advance = rt._advance
    def stop_before_batch_commits(lease):
        if action == "cancel":
            rt.cancel(workspace, task)
        else:
            with rt.connect() as db:
                db.execute("""UPDATE p8_task SET lease_until=clock_timestamp(),deadline=clock_timestamp()
                              WHERE task_id=%s""", (task,))
            rt.work_once("expiry-sweep", workspace=workspace)
        advance(lease)
    monkeypatch.setattr(rt, "_advance", stop_before_batch_commits)
    rt.work_once("sender", workspace=workspace)
    row = rt.get(workspace, task)
    assert row["status"] == "requires_intervention"
    assert row["operations"][0]["status"] == "uncertain"
    assert row["operations"][0]["error"] == "TimeoutError"
    assert row["events"][-1]["data"]["uncertain"] == ["send"]


def test_row_lock_wait_cannot_extend_checkpoint_authority(db_runtime):
    rt, workspace = db_runtime
    task = rt.submit(workspace, "Wait for a lock", plan(), {"numbers", "verify"})
    lease = rt._claim("writer", workspace)
    started = Event()
    def write():
        started.set()
        rt._record(lease, plan().steps[0], "completed", output={"value": 20})
    with ThreadPoolExecutor(max_workers=1) as pool:
        with rt.connect() as locker:
            locker.execute("SELECT task_id FROM p8_task WHERE task_id=%s FOR UPDATE", (task,))
            pid = locker.info.backend_pid
            attempt = pool.submit(write)
            assert started.wait(2)
            # Look for the waiting checkpoint in PostgreSQL before letting its lease expire.
            for _ in range(40):
                waiter = locker.execute("""SELECT EXISTS(SELECT FROM pg_locks l
                    WHERE NOT l.granted AND %s = ANY(pg_blocking_pids(l.pid))) AS blocked""",
                    (pid,)).fetchone()
                if waiter["blocked"]:
                    break
                time.sleep(.02)
            assert waiter["blocked"]
            locker.execute("""SELECT pg_sleep(greatest(0, extract(epoch FROM lease_until-clock_timestamp())) + 0.05)
                              FROM p8_task WHERE task_id=%s""", (task,))
        with pytest.raises(LeaseLost):
            attempt.result(timeout=5)
    assert rt.get(workspace, task)["operations"][0]["status"] == "pending"


def test_recovery_cannot_reinterpret_a_dispatched_input(db_runtime):
    from pydantic import Field

    fixture, workspace = db_runtime
    original = dispatch_registry(fixture.dsn)
    rt = Runtime(fixture.dsn, original)
    task = rt.submit(workspace, "Preserve original receipt", dispatch_plan(), {"dispatch", "verify"})
    with rt.connect() as db:
        db.execute("""UPDATE p8_operation SET status='started', attempts=1, arguments='{"value":42}'
                      WHERE task_id=%s AND step_id='send'""", (task,))

    class ChangedValue(BaseModel):
        value: int = Field(le=40)

    changed = Registry()
    for tool in original.tools.values():
        changed.register(replace(tool, input_model=ChangedValue) if tool.name == "send" else tool)
    worker = Runtime(rt.dsn, changed)
    run(worker, workspace)
    row = worker.get(workspace, task)
    assert row["status"] == "requires_intervention"
    assert row["operations"][0]["attempts"] == 1
    assert row["operations"][0]["error"] == "input_validation_failed"


@pytest.mark.parametrize("value,recorded,expected", [(1e20, '{"value":1e20}', "completed"),
    (1e20, '{"value":100000000000000000001}', "requires_intervention"),
    (1, '{"value":true}', "requires_intervention")])
def test_recovery_matches_postgresql_typed_arguments(db_runtime, value, recorded, expected):
    fixture, workspace = db_runtime
    class Quantity(BaseModel):
        value: float
    registry = Registry()
    def should_not_dispatch(*args):
        pytest.fail("Recovery must use the original receipt")
    registry.register(Tool("send", Quantity, Quantity, should_not_dispatch, "dispatch", "external",
                           reconcile=lambda ctx, args: args))
    registry.register(Tool("verify", Quantity, Verification, lambda ctx, args: {"verified": True}, "verify", "pure"))
    rt = Runtime(fixture.dsn, registry)
    original = dispatch_plan()
    task = rt.submit(workspace, "Reconcile a numeric receipt",
                     Plan((replace(original.steps[0], arguments={"value": value}), original.steps[1]), "verify"),
                     {"dispatch", "verify"})
    with rt.connect() as db:
        db.execute("""UPDATE p8_operation SET status='started',attempts=1,arguments=%s::jsonb
                      WHERE task_id=%s AND step_id='send'""", (recorded, task))
    run(rt, workspace)
    row = rt.get(workspace, task)
    assert row["status"] == expected
    if expected != "completed":
        assert row["operations"][0]["error"] == "dispatch_arguments_changed"


def test_strict_json_preserves_numeric_union_and_date_contracts():
    from datetime import date
    from pydantic import ValidationError
    from p8.runtime.contracts import validate_model

    class Quantities(BaseModel):
        quantity: float
        counts: list[int | float]
        measured: date

    number = 10**20
    payload = {"quantity": number, "counts": [number + 1, 0.25], "measured": "2025-01-01"}
    parsed = validate_model(Quantities, payload)
    assert type(parsed.quantity) is float and parsed.quantity == number
    assert type(parsed.counts[0]) is int and parsed.counts[0] == number + 1
    assert type(parsed.counts[1]) is float and parsed.counts[1] == 0.25
    assert parsed.measured == date(2025, 1, 1)
    for invalid in ({"quantity": str(number)}, {"counts": [True]}, {"measured": 20250101}):
        with pytest.raises(ValidationError):
            validate_model(Quantities, {**payload, **invalid})


def test_replans_preserve_verifier_version_and_cumulative_actor_budget(db_runtime):
    fixture, workspace = db_runtime
    limited = Registry([AgentPolicy("retriever", frozenset({"numbers"}), max_steps=1),
                        AgentPolicy("analyst", frozenset({"numbers"})),
                        AgentPolicy("verifier", frozenset({"verify"}))])
    for tool in registry().tools.values():
        limited.register(tool)
    rt = Runtime(fixture.dsn, limited)
    task = rt.submit(workspace, "Keep budgets on revisions", plan(), {"numbers", "verify"})
    new = plan()
    replacement = Plan((replace(new.steps[0], id="another"), new.steps[1],
                        replace(new.steps[2], id="review", depends_on=("another", "right"),
                                arguments={"left": {"$ref": "another.value"}, "right": {"$ref": "right.value"}})),
                       new.verifier)
    with pytest.raises(Conflict, match="specialist"):
        rt.replan(workspace, task, replacement)
    changed = Registry()
    for tool in registry().tools.values():
        changed.register(replace(tool, version="2") if tool.name == new.verifier else tool)
    with pytest.raises(Conflict, match="verifier version"):
        Runtime(rt.dsn, changed).replan(workspace, task, replacement)


def test_validation_matches_the_wire_and_requires_a_boolean_verdict():
    class Items(BaseModel):
        items: list[dict]
    class BadVerdict(BaseModel):
        verified: str
    registry = Registry()
    registry.register(Tool("read", Items, Value, lambda ctx, args: {"value": 42}, "read", "pure"))
    registry.register(Tool("check", Value, Verification, lambda ctx, args: {"verified": True}, "check", "pure"))
    unknown_reference = Plan((Step("items", "read", {"items": ({"$ref": "missing"},)}),
                             Step("verify", "check", {"value": {"$ref": "items.value"}}, ("items",))), "check")
    with pytest.raises(InvalidPlan, match="reference"):
        registry.validate(unknown_reference, {"read", "check"})
    registry.register(Tool("text", Value, BadVerdict, lambda ctx, args: {"verified": "yes"}, "text", "pure"))
    with pytest.raises(InvalidPlan, match="verification result"):
        registry.validate(Plan((Step("verify", "text", {"value": 1}),), "text"), {"text"})


def test_postgresql_text_validation_preserves_literal_escapes_and_unicode():
    import json
    from p8.runtime.contracts import encoded
    for text in (r"\u0000", r"\ud800", "🚲"):
        assert json.loads(encoded({"key": text}))["key"] == text
    for text in (chr(0), "abc" + chr(0), chr(0xD800), chr(0xDFFF)):
        with pytest.raises(ValueError):
            encoded({"key": text})
