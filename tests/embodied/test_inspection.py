import base64
import copy
import hashlib
import time
import uuid
from types import SimpleNamespace

import pytest

from p8.embodied import build_plan, register_tools
from p8.embodied.camera import capture, decode_frame, perceive
from p8.embodied.environment import initial, intention, navigate, recover
from p8.embodied.ros_transport import process_request
from p8.embodied.verification import audit_trace, verify
from p8.runtime import Registry
from p8.runtime.contracts import resolve, validate_model
from p8 import model


def leg(scenario="detour", destination="gallery", target="red crate"):
    first = navigate(scenario, initial(), destination)
    nav = recover(scenario, first, "reroute")
    frame = capture(scenario, nav)
    return {"navigation": nav, "observation": frame, "reading": perceive(frame, target)}


def test_detour_discovers_barrier_then_reaches_goal():
    attempt = navigate("detour", initial(), "gallery")
    assert attempt["status"] == "blocked"
    assert recover("detour", attempt, "stop")["state"]["halted"]
    item = leg()
    assert item["navigation"]["state"]["path"] == ["dock", "hall", "library", "studio", "gallery"]
    assert item["reading"]["decision"] == "present"
    assert verify({"locations": ["gallery"], "target": "red crate", "scenario": "detour"}, [item])["verified"]


@pytest.mark.parametrize("scenario,place,reason", [
    ("stale", "gallery", "stale_frame"), ("camera_loss", "library", "missing_frame"),
    ("blackout", "gallery", "underexposure"), ("localization", "gallery", "missing_frame"),
    ("pose_outage", "gallery", "missing_frame"), ("closed", "studio", "missing_frame")])
def test_unknown_is_never_a_negative_observation(scenario, place, reason):
    item = leg(scenario, place)
    assert item["reading"] == {"decision": "unknown", "reason": reason, "pixels": 0}
    result = verify({"locations": [place], "target": "red crate", "scenario": scenario}, [item])
    assert not result["verified"] and result["artifact"]["unresolved"] == [place]
    if scenario in {"localization", "pose_outage"}:
        assert result["artifact"]["safe_stop"]
        assert item["navigation"]["state"]["path"] == ["dock", "hall"]


def test_replay_never_uses_forged_image_trajectory_or_label():
    item = leg()
    intent = {"locations": ["gallery"], "target": "red crate", "scenario": "detour"}
    for part, field, value in (("reading", "decision", "absent"), ("observation", "capture_ms", 0),
                               ("observation", "frame_id", "unknown"), ("observation", "location", "studio")):
        other = copy.deepcopy(item)
        other[part][field] = value
        assert not verify(intent, [other])["verified"]
    other = copy.deepcopy(item)
    other["navigation"]["state"]["events"][0]["at_ms"] += 1
    assert not verify(intent, [other])["verified"]
    tampered = dict(item["observation"])
    raw = bytearray(base64.b64decode(tampered["png_base64"]))
    raw[-14] ^= 4
    tampered.update(png_base64=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        decode_frame(tampered)


def test_only_named_tasks_compile_and_structured_parameters_agree():
    assert intention("Find the red crate in the library, gallery and studio.", {})["locations"] == ["library", "gallery", "studio"]
    assert intention("Inspect", {"locations": ["gallery"], "target": "red crate"})["locations"] == ["gallery"]
    for objective, params in [("Do not inspect the gallery for the red crate", {}),
                              ("Visit the office and gallery for the red crate", {}),
                              ("Inspect the gallery for the red crate", {"target": "blue cylinder"}),
                              ("Inspect the gallery for the red crate", {"locations": ["studio"]}),
                              ("Inspect the gallery for the red crate", {"scenario": "unknown"}),
                              ("Inspect the gallery for the red crate", {"backend": "motor"})]:
        with pytest.raises(ValueError):
            intention(objective, params)


def test_ros_limits_and_expiration():
    now = time.time()
    req = {"id": str(uuid.uuid4()), "expires": now+2, "command": "navigate",
           "args": {"scenario": "gallery", "previous": initial(), "destination": "studio"}}
    assert process_request(req, now)["status"] == "arrived"
    with pytest.raises(ValueError):
        process_request(req, now+3)
    req["args"]["destination"] = "outside"
    with pytest.raises(ValueError):
        process_request(req, now)
    req["args"]["previous"]["position"] = "studio"
    with pytest.raises(ValueError):
        process_request(req, now)


@pytest.mark.parametrize("mode", ["deterministic", "single", "multi", "hybrid"])
def test_registered_runtime_contracts_execute_and_verify(mode):
    registry = Registry()
    register_tools(registry)
    model.register_tools(registry, model.Gateway("lexical"))
    plan = build_plan("inspection", "Inspect the gallery and library for the red crate", {}, mode)
    registry.validate(plan, registry.tools.keys())
    outputs = {}
    for step in plan.steps:
        tool = registry.tools[step.tool]
        request = validate_model(tool.input_model, resolve(step.arguments, outputs))
        result = tool.function(SimpleNamespace(check_active=lambda: None), request)
        outputs[step.id] = validate_model(tool.output_model, result).model_dump()
    final = outputs["verify"]
    assert len(final["artifact"]["inspections"]) == 2
    assert {item["location"] for item in final["artifact"]["inspections"]} == {"gallery", "library"}
    if mode != "multi":  # A specialist can legitimately abstain.
        assert final["verified"]
    assert not any("objects" in x for x in outputs["plan"].keys())


def test_camera_freshness_is_independent_of_clock_origin():
    frame = leg("gallery")["observation"]
    frame["delivered_ms"] = frame["capture_ms"] - 5
    assert perceive(frame, "red crate")["decision"] == "unknown"
