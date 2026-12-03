"""Resume the six scientific tool shapes changed since the v0.1.1 release.

Each intent was captured after the original worker committed its arguments in
PostgreSQL and exited from the adapter with code 77. Store large dependency
outputs once and reconstruct each captured argument object from the original
plan's references. The per-intent digest checks its exact wire representation.
"""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import numpy
from psycopg.types.json import Jsonb
import pytest
import scipy

from p8 import model, science
from p8.runtime import Plan, Registry, Runtime
from p8.runtime.contracts import encoded, resolve


HERE = Path(__file__).parent
GRAPHS = {case["body"]["request_id"]: case for case in json.loads(
    (HERE.parent / "platform/v011-submissions.json").read_text(encoding="utf-8"))["cases"]}
ARCHIVE = json.loads((HERE / "v011-dispatch.json").read_text(encoding="utf-8"))["tasks"]
WINDOWS = [(group, intent) for group in ARCHIVE for intent in group["intents"]]


@pytest.fixture
def runtime():
    dsn = os.getenv("P8_TEST_DSN") or os.getenv("P8_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("P8_TEST_DSN enables PostgreSQL restart tests")
    registry = Registry()
    science.register_tools(registry)
    model.register_tools(registry, model.Gateway("lexical"))
    rt = Runtime(dsn, registry)
    rt.initialize()
    return rt


def restore(rt, group, intent, *, drift=None):
    case = GRAPHS[group["case"]]
    plan = Plan.from_dict(case["original"])
    step_id = intent["step"]
    step = next(s for s in plan.steps if s.id == step_id)
    sources = {**group["outputs"], **intent["overrides"]}
    args = {**resolve(step.arguments, sources), **intent["extra"]}
    assert hashlib.sha256(encoded(args).encode()).hexdigest() == intent["arguments_sha256"]
    if drift == "existing_value":
        args["limit"] += 1
    elif drift == "existing_default":
        del args["snapshot"]
    elif drift == "wrong_protocol":
        args["evidence_schema"] = 2
    elif drift == "boolean_protocol":
        args["evidence_schema"] = True
    elif drift == "explicit_plan":
        step = replace(step, arguments={**step.arguments, "evidence_schema": 1})
        plan = replace(plan, steps=tuple(step if s.id == step_id else s for s in plan.steps))
    workspace = uuid4().hex
    task = rt.submit(workspace, case["body"]["objective"], plan, case["scope"])
    with rt.connect() as db:
        for completed in intent["completed"]:
            db.execute("""UPDATE p8_operation SET status='completed',attempts=1,output=%s
                WHERE task_id=%s AND step_id=%s""", (Jsonb(sources[completed]), task, completed))
        db.execute("""UPDATE p8_operation SET status='started',attempts=1,arguments=%s
            WHERE task_id=%s AND step_id=%s""", (Jsonb(args), task, step_id))
        db.execute("""UPDATE p8_task SET status='running',owner='old-worker',fence=%s,lease_until=clock_timestamp()
            WHERE task_id=%s""", (intent["fence"], task))
    return workspace, task, args


@pytest.mark.parametrize("group,intent", WINDOWS, ids=[g["case"]+"-"+i["step"] for g,i in WINDOWS])
def test_old_worker_intent_resumes_with_original_inputs(runtime, group, intent):
    workspace, task, args = restore(runtime, group, intent)
    assert runtime.work_once("replacement", workspace=workspace)
    for _ in range(10):
        if not runtime.work_once("replacement", workspace=workspace):
            break
    row = runtime.get(workspace, task)
    recovered = next(op for op in row["operations"] if op["step_id"] == intent["step"])
    assert recovered["status"] == "completed" and recovered["attempts"] == 2
    assert recovered["arguments"] == args
    assert row["fence"] > intent["fence"]
    # An archived statistical result pins its numerical libraries. Verification
    # legitimately reports a mismatch if a replacement uses different versions.
    if group["case"] == "original-1" and intent["step"] == "verify":
        versions = args["artifact"]["tool_versions"]
        if (versions["numpy"], versions["scipy"]) != (numpy.__version__, scipy.__version__):
            assert "Recomputed tool_versions differs" in recovered["output"]["errors"]
            assert row["status"] == "failed"
            return
    assert row["status"] == "completed"


@pytest.mark.parametrize("drift", ["existing_value", "existing_default", "wrong_protocol",
                                    "boolean_protocol", "explicit_plan"])
def test_read_compatibility_rejects_changed_dispatch_arguments(runtime, drift):
    group, intent = WINDOWS[0]  # The originally dispatched scientific retrieval request.
    workspace, task, args = restore(runtime, group, intent, drift=drift)
    assert runtime.work_once("replacement", workspace=workspace)
    row = runtime.get(workspace, task)
    op = row["operations"][0]
    assert row["status"] == "failed" and op["error"] == "dispatch_arguments_changed"
    assert op["attempts"] == 1 and op["arguments"] == args


@pytest.mark.parametrize("effect", ["idempotent", "external", "physical"])
def test_effectful_tools_cannot_opt_into_argument_compatibility(effect):
    science_registry = Registry()
    science.register_tools(science_registry)
    with pytest.raises(ValueError, match="read-only"):
        Registry().register(replace(science_registry.tools["science.retrieve"], effect=effect))
