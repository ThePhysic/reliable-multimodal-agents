import base64
import copy
import hashlib
import sys
import time
import uuid
from functools import lru_cache
from itertools import permutations
from types import SimpleNamespace

import pytest

from p8.embodied import build_plan, register_tools
from p8.embodied.camera import capture, decode_frame, perceive
from p8.embodied.environment import PLACES, SCENES, TARGETS, initial, intention, navigate, recover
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


def test_repeated_waypoints_require_a_distinct_mission():
    with pytest.raises(ValueError):
        intention("Inspect the gallery and library and gallery for the red crate", {})
    intent = {"locations": ["gallery", "gallery"], "target": "red crate", "scenario": "gallery"}
    item = leg("gallery")
    with pytest.raises(ValueError):
        verify(intent, [item, item])


@pytest.mark.parametrize("mode", ["deterministic", "single", "multi", "hybrid"])
def test_camera_capture_precedes_departure_even_with_parallel_workers(mode):
    plan = build_plan("inspection", "Inspect the studio then gallery for the red crate", {}, mode)
    ops = {step.id: step for step in plan.steps}
    assert {"recover_0", "observe_0"} <= set(ops["navigate_1"].depends_on)
    assert "perceive_0" not in ops["navigate_1"].depends_on


def test_halted_checkpoints_cannot_supply_an_arrival_or_verified_camera_receipt():
    item = leg("gallery")
    nav = item["navigation"]
    state = nav["state"]
    state["events"].append({"type": "safe_stop", "reason": "planner", "at_ms": state["time_ms"]})
    state["halted"] = True
    assert audit_trace(SCENES["gallery"], nav)
    assert capture("gallery", nav)["status"] == "unavailable"
    intent = {"locations": ["gallery"], "scenario": "gallery", "target": "red crate"}
    result = verify(intent, [item])
    assert not result["verified"] and result["artifact"]["issues"] and not result["artifact"]["path"]
    now = time.time()
    for command in ("recover", "observe"):
        args = {"scenario": "gallery", "navigation": nav}
        if command == "recover":
            args["decision"] = "reroute"
        request = {"id": str(uuid.uuid4()), "command": command, "args": args, "expires": now+2}
        with pytest.raises(ValueError, match="receipt"):
            process_request(request, now)


@pytest.mark.parametrize("event", [
    {}, {"type": "move", "from": "dock", "to": [], "at_ms": 2500},
    {"type": "safe_stop", "reason": "stale_pose", "at_ms": 0},
    {"type": "unreachable", "location": "gallery", "at_ms": 0},
    {"type": "obstacle", "edge": [[]], "at_ms": 100},
])
def test_malformed_or_impossible_controller_events_fail_closed(event):
    state = initial()
    state["events"] = [event]
    state["halted"] = event.get("type") == "safe_stop"
    assert not audit_trace(SCENES["gallery"], {"state": state})


def test_a_broken_checkpoint_chain_cannot_contribute_verified_later_evidence():
    first = leg("gallery")
    nav = navigate("gallery", first["navigation"]["state"], "library")
    frame = capture("gallery", nav)
    second = {"navigation": nav, "observation": frame, "reading": perceive(frame, "red crate")}
    intent = {"locations": ["gallery", "library"], "target": "red crate", "scenario": "gallery"}
    assert verify(intent, [first, second])["verified"]
    # Both snapshots have a plausible path but the first contradicts its own arrival.
    first["navigation"]["status"] = "blocked"
    judged = verify(intent, [first, second])["artifact"]
    assert judged["unresolved"] == ["gallery", "library"]
    assert not any(report["verified"] for report in judged["inspections"])


def test_p3_honors_withdrawn_camera_status_even_with_retained_image():
    from p8.embodied.p3_adapter import infer
    frame = leg("gallery")["observation"]
    frame["status"] = "unavailable"
    assert infer(frame, "red crate")["decision"] == "unknown"


@pytest.mark.parametrize("tracking, delivery, expected", [
    ({"capture_ns": "10", "state": "tracking"}, 12, True),
    ({"capture_ns": "9", "state": "tracking"}, 12, False),
    ({"capture_ns": "10", "state": "lost"}, 12, False),
    ({"capture_ns": "10", "state": "tracking"}, 21, False),
    ({"capture_ns": "10", "state": "tracking"}, 9, False),
    (None, 12, False),
])
def test_p4_recording_requires_aligned_available_tracking_and_camera(monkeypatch, tracking, delivery, expected):
    from pathlib import Path
    from p8.embodied.p4_replay import recorded_observation
    source = {"tracking": tracking, "pose": {"capture_ns": "10"},
              "camera": {"rgb": "fixture.ppm", "capture_ns": "10", "delivery_ns": str(delivery)}}
    monkeypatch.setitem(sys.modules, "integrations.agent", SimpleNamespace(observe=lambda *_: source))
    monkeypatch.setitem(sys.modules, "evaluation.data", SimpleNamespace(
        image_path=lambda *_: SimpleNamespace(read_bytes=lambda: b"camera fixture")))
    assert recorded_observation(Path("."), 20)["usable_observation"] is expected


def test_blocked_receipt_must_match_the_attempted_route():
    nav = navigate("detour", initial(), "gallery")
    assert nav["status"] == "blocked"
    nav["destination"] = "library"
    now = time.time()
    request = {"id": str(uuid.uuid4()), "command": "recover", "expires": now+2,
               "args": {"scenario": "detour", "navigation": nav, "decision": "reroute"}}
    with pytest.raises(ValueError, match="receipt"):
        process_request(request, now)


def test_every_reference_mission_matches_the_scene_and_available_evidence(monkeypatch):
    from p8.embodied import camera
    # Immutable simulated room images recur across missions. Keep the per-leg receipt and score checks.
    monkeypatch.setattr(camera, "render", lru_cache(maxsize=None)(camera.render))
    for scenario, scene in SCENES.items():
        for size in range(1, len(PLACES) + 1):
            for places in permutations(PLACES, size):
                for target in TARGETS:
                    state, legs, expected = initial(), [], []
                    for place in places:
                        nav = recover(scenario, navigate(scenario, state, place), "reroute")
                        state = nav["state"]
                        frame = capture(scenario, nav)
                        reading = perceive(frame, target)
                        usable = nav["status"] == "arrived" and place != scene.camera_fault and scene.light >= .1
                        label = "present" if scene.objects[PLACES.index(place)] == target else "absent"
                        assert reading["decision"] == (label if usable else "unknown")
                        legs.append({"navigation": nav, "observation": frame, "reading": reading})
                        expected.append(usable)
                    intent = {"locations": list(places), "scenario": scenario, "target": target}
                    judged = verify(intent, legs)
                    assert not judged["artifact"]["issues"], intent
                    assert judged["verified"] == all(expected), intent
                    assert [leg["verified"] for leg in judged["artifact"]["inspections"]] == expected, intent
