"""Independent reconstruction from controller events, sensor receipts and scenario labels."""

from .camera import capture, decode_frame
from .environment import EDGES, MAP, MAX_MOVES, MAX_SENSOR_AGE_MS, MOVE_MS, PLACES, SCENES, blocked_edges


def audit_trace(scene, nav):
    state = nav["state"]
    allowed = {frozenset(edge) for edge in EDGES}
    blocked = blocked_edges(scene)
    pose, now, path, discovered, halted = "dock", 0, ["dock"], set(), False
    for event in state["events"]:
        if halted:
            return False
        kind = event["type"]
        if kind == "move":
            dest = event.get("to")
            edge = frozenset((pose, dest))
            if (event.get("from") != pose or edge not in allowed or edge in blocked
                    or pose in (scene.bad_localization, scene.stale_pose_at) or len(path) > MAX_MOVES):
                return False
            pose = dest
            path.append(pose)
            now += MOVE_MS
        elif kind == "obstacle":
            edge = frozenset(event.get("edge", ()))
            if pose not in edge or edge not in blocked or edge in discovered:
                return False
            discovered.add(edge)
            now += 100
        elif kind == "safe_stop":
            halted = True
        elif kind != "unreachable":
            return False
        if now != event["at_ms"]:
            return False
    return (path == state["path"] and pose == state["position"] and now == state["time_ms"]
            and discovered == {frozenset(e) for e in state["obstacles"]} and halted == state["halted"])


def verify(intent, legs):
    scene = SCENES[intent["scenario"]]
    reports, issues = [], []
    previous_events = []
    if len(legs) != len(intent["locations"]):
        issues.append("incomplete receipt chain")
    for expected, leg in zip(intent["locations"], legs):
        nav, observation, reading = leg["navigation"], leg["observation"], leg["reading"]
        state = nav["state"]
        events = state["events"]
        valid_motion = (audit_trace(scene, nav) and events[:len(previous_events)] == previous_events
                        and nav["destination"] == expected)
        previous_events = events
        if not valid_motion:
            issues.append(f"{expected}: invalid motion trace")
        frame_ok = False
        if (valid_motion and nav["status"] == "arrived" and state["position"] == expected
                and observation["location"] == expected and observation["map_xy"] == list(MAP[expected])
                and observation["status"] == "available" and observation["capture_ms"] is not None):
            # This digital twin makes exact exposure comparison possible only inside the simulator.
            expected_frame = capture(intent["scenario"], nav)
            frame_ok = (observation == expected_frame
                        and 0 <= observation["delivered_ms"] - observation["capture_ms"] <= MAX_SENSOR_AGE_MS)
            if frame_ok:
                decode_frame(observation)
        truth = scene.objects[PLACES.index(expected)] == intent["target"]
        label = "present" if truth else "absent"
        confirmed = frame_ok and scene.light >= .1 and reading["decision"] == label
        reports.append({"location": expected, "navigation_status": nav["status"],
                        "observation": observation, "reading": reading, "verified": confirmed})
    done = [r["location"] for r in reports if r["verified"]]
    unresolved = [p for p in intent["locations"] if p not in done]
    state = legs[-1]["navigation"]["state"] if legs else {}
    outcome = "complete" if not unresolved and not issues else ("partial" if done else "unresolved")
    return {"verified": outcome == "complete", "artifact": {
        "environment": "indoor visual simulation", "scenario": intent["scenario"], "target": intent["target"],
        "outcome": outcome, "inspections": reports, "unresolved": unresolved, "issues": issues,
        "path": state.get("path", []), "events": state.get("events", []),
        "safe_stop": state.get("halted", False), "clock": "simulation milliseconds"}}
