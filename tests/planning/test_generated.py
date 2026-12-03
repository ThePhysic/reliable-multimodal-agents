import json
import os
import time
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from p8.embodied import register_tools
from p8.planning import Mission, compile_proposal
from p8.model import Gateway
from p8.planning.generate import propose_and_submit, request_plan
from p8.runtime import InvalidPlan, Registry, Runtime


@pytest.fixture
def registry():
    tools = Registry()
    register_tools(tools)
    return tools


def proposal(stages):
    return json.dumps({"stages": stages, "verifier": "embodied.verify"})


ONE = [["navigate gallery"], ["observe gallery"], ["perceive gallery"]]


def test_model_controls_optional_recovery_and_stage_parallelism(registry):
    mission = Mission.parse("Inspect the gallery and library for the red crate", "detour")
    graph = [*ONE[:1], ["recover gallery"], ["observe gallery"],
             ["perceive gallery", "navigate library"], ["observe library"], ["perceive library"]]
    plan = compile_proposal(mission, proposal(graph), registry)
    ops = {s.id: s for s in plan.steps}
    assert "recover_gallery" in ops
    assert ops["navigate_library"].arguments["previous"] == {"$ref": "recover_gallery.state"}
    assert "observe_gallery" in ops["navigate_library"].depends_on
    assert "perceive_gallery" not in ops["navigate_library"].depends_on
    assert ops["verify"].arguments["intent"] == {"$ref": "intent"}
    assert ops["perceive_library"].arguments["target"] == "red crate"
    serial = [*ONE, ["navigate library"], ["observe library"], ["perceive library"]]
    different = compile_proposal(mission, proposal(serial), registry)
    assert "perceive_gallery" in next(s for s in different.steps if s.id=="navigate_library").depends_on
    assert "embodied.recover" not in {s.tool for s in different.steps}


@pytest.mark.parametrize("text", [
    "words instead of a plan", "{}",
    json.dumps({"stages": ONE,"verifier":"science.verify"}),
    json.dumps({"stages": ONE,"verifier":"embodied.verify","permissions":["publish"]}),
    proposal([["navigate gallery"],["observe studio"],["perceive gallery"]]),
    proposal([["navigate gallery"],["science.retrieve"],["perceive gallery"]]),
    proposal([["navigate gallery"],["perceive gallery"],["observe gallery"]]),
    proposal([["navigate gallery"],["navigate gallery"],["observe gallery"],["perceive gallery"]]),
    proposal([["navigate gallery"],["perceive gallery"]]),
    '{"stages":[],"stages":[["navigate gallery"],["observe gallery"],["perceive gallery"]],"verifier":"embodied.verify"}',
])
def test_untrusted_graph_rejection(registry,text):
    with pytest.raises(InvalidPlan):
        compile_proposal(Mission.parse("Inspect the gallery for a red crate","gallery"),text,registry)


def test_model_cannot_drop_or_reorder_requested_rooms_or_bypass_budget(registry):
    mission = Mission.parse("Inspect the gallery and library for the red crate","gallery")
    backwards = [["navigate library"],["observe library"],["perceive library"],*ONE]
    for graph in (ONE, backwards):
        with pytest.raises(InvalidPlan):
            compile_proposal(mission,proposal(graph),registry)
    with pytest.raises(InvalidPlan):
        compile_proposal(mission,proposal([*ONE, ["navigate library"], ["observe library"], ["perceive library"]]),
                         registry, step_budget=6)


def test_all_rejected_proposals_never_reach_submission(registry):
    engine = SimpleNamespace(registry=registry)
    def invalid(*args):
        return '{"verifier":"other","stages":[]}', {"finish_reason":"stop","model":"fixture"}
    audit = propose_and_submit(engine, "ws", None, Mission.parse("Inspect the gallery for a red crate","gallery"),
                               attempts=2, proposer=invalid)
    assert audit["status"] == "rejected" and len(audit["proposals"]) == 2
    assert all("rejection" in item for item in audit["proposals"])


def test_success_binds_proposal_and_provenance_to_submission(registry):
    calls = []
    def submit(*args, **kwargs):
        calls.append((args,kwargs))
        return "new-task"
    text = proposal(ONE)
    def valid(*args):
        return text, {"finish_reason":"stop","model":"fixture"}
    audit = propose_and_submit(SimpleNamespace(registry=registry, submit=submit),"workspace",None,
                Mission.parse("Inspect the gallery for the red crate","gallery"),proposer=valid)
    assert audit["status"] == "accepted" and len(calls) == 1
    args, kwargs = calls[0]
    assert args[0] == "workspace" and args[1] == audit["objective"]
    assert kwargs["application_context"]["planner"]["accepted"]["raw"] == text
    assert 0 < kwargs["timeout_seconds"] <= audit["timeout_seconds"]


def test_expired_generation_never_submits(registry, monkeypatch):
    clock = [10.]
    monkeypatch.setattr("p8.planning.generate.time.monotonic", lambda: clock[0])
    def timeout(*args):
        clock[0] += 2
        return proposal(ONE), {"finish_reason":"stop","model":"fixture"}
    audit = propose_and_submit(SimpleNamespace(registry=registry),"ws",None,
                               Mission.parse("Inspect the gallery for a red crate","gallery"),
                               timeout=1,proposer=timeout)
    assert audit["status"] == "rejected"
    assert audit["deadline_exhausted"]


def test_retry_enforces_the_serial_schema_and_mission_is_bound_before_generation(registry):
    mission = Mission.parse("Inspect the gallery and library for the red crate", "gallery")
    stages = [["navigate gallery"], ["observe gallery"], ["perceive gallery", "navigate library"],
              ["observe library"], ["perceive library"]]
    calls = []
    def suggest(gateway, mission, feedback, deadline):
        calls.append(feedback)
        return (proposal(stages) if feedback else "{}"), {"finish_reason": "stop"}
    service = SimpleNamespace(registry=registry)
    result = propose_and_submit(service, "ws", None, mission, proposer=suggest)
    assert result["status"] == "rejected" and len(calls) == 2
    with pytest.raises(InvalidPlan):
        propose_and_submit(service, "ws", None, replace(mission, locations=("studio",)), proposer=suggest)
    assert len(calls) == 2


def test_registered_binding_and_mission_cannot_change_authority(registry):
    mission = Mission.parse("Inspect the gallery for the red crate","gallery")
    with pytest.raises(InvalidPlan):
        compile_proposal(replace(mission,target="blue cylinder"),proposal(ONE),registry)
    changed = Registry()
    for name, tool in registry.tools.items():
        changed.register(replace(tool,effect="physical") if name == "embodied.navigate" else tool)
    with pytest.raises(InvalidPlan):
        compile_proposal(mission,proposal(ONE),changed)


@pytest.mark.parametrize("reply", [[], {"model": "unexpected-model"},
                                    {"model":"fixture","choices":[{"message":[]}]},
                                    {"model":"fixture","choices":[{"message":{"content":"\ud800"}}]},
                                    {"model":"fixture","choices":[{"message":{"content":"{}"}}], "usage":[]},
                                    {"model":"fixture","choices":[{"message":{"content":"{}"}}],
                                     "usage":{"completion_tokens":"unknown"}}])
def test_invalid_provider_envelope_is_rejected_before_scheduling(monkeypatch, reply):
    real_client = httpx.Client
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200, stream=httpx.ByteStream(json.dumps(reply).encode())))
    monkeypatch.setattr("p8.planning.generate.httpx.Client",
                        lambda **kwargs: real_client(transport=transport, **kwargs))
    mission = Mission.parse("Inspect the gallery for the red crate","gallery")
    with pytest.raises(ValueError):
        request_plan(Gateway("chat","http://localhost:12345","fixture"),mission,None,time.monotonic()+2)


def test_persisted_generated_graph_is_executed_and_verified(registry):
    dsn = os.getenv("P8_TEST_DSN")
    if not dsn:
        pytest.skip("P8_TEST_DSN required for stored-plan integration")
    engine = Runtime(dsn, registry)
    workspace = uuid4().hex
    graph = proposal([["navigate gallery"],["recover gallery"],["observe gallery"],["perceive gallery"]])
    mission = Mission.parse("Inspect the gallery for the red crate","detour")
    try:
        engine.initialize()
        def supply(*args):
            return graph, {"model":"test-fixture", "finish_reason":"stop"}
        audit = propose_and_submit(engine,workspace,None,mission,proposer=supply)
        for _ in range(12):
            if not engine.work_once("test-generated",workspace=workspace):
                break
        recorded = engine.get(workspace,audit["task_id"])
        assert recorded["application_context"]["planner"]["accepted"]["raw"] == graph
        assert recorded["plan"] == audit["executable_plan"]
        assert recorded["status"] == "completed"
        assert recorded["operations"][-1]["output"]["verified"] is True
    finally:
        engine.close()
