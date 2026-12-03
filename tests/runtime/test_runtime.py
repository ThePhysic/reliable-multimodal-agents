from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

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
