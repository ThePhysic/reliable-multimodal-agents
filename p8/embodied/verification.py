"""Independent reconstruction from controller events, sensor receipts and scenario labels."""

from .camera import capture, decode_frame
from .environment import (EDGES, MAP, MAX_MOVES, MAX_SENSOR_AGE_MS, MOVE_MS, PLACES, SCENES,
                          blocked_edges, intention, shortest_route)


def audit_trace(scene, nav):
    state = nav.get("state")
    if (not isinstance(state, dict) or type(state.get("halted")) is not bool
            or type(state.get("time_ms")) is not int or not isinstance(state.get("events"), list)
            or len(state["events"]) > 32):
        return False
    allowed = {frozenset(edge) for edge in EDGES}
    blocked = blocked_edges(scene)
    pose, now, path, discovered, obstacles, halted = "dock", 0, ["dock"], set(), [], False
    for event in state["events"]:
        if halted or not isinstance(event, dict) or type(event.get("at_ms")) is not int:
            return False
        kind = event.get("type")
        ready = pose not in (scene.bad_localization, scene.stale_pose_at) and len(path) <= MAX_MOVES
        if kind == "move":
            dest = event.get("to")
            if not isinstance(dest, str):
                return False
            edge = frozenset((pose, dest))
            if not ready or event.get("from") != pose or edge not in allowed or edge in blocked:
                return False
            pose = dest
            path.append(pose)
            now += MOVE_MS
        elif kind == "obstacle":
            pair = event.get("edge")
            if (not ready or not isinstance(pair, list) or len(pair) != 2
                    or pair[0] != pose or not isinstance(pair[1], str)):
                return False
            edge = frozenset(pair)
            if edge not in blocked or edge in discovered:
                return False
            discovered.add(edge)
            obstacles.append(pair)
            now += 100
        elif kind == "safe_stop":
            reason = event.get("reason")
            if not (reason == "planner" or (reason == "stale_pose" and pose == scene.stale_pose_at)
                    or (reason == "localization_lost" and pose == scene.bad_localization)
                    or (reason == "motion_budget" and len(path) == MAX_MOVES + 1)):
                return False
            halted = True
        elif kind == "unreachable":
            target = event.get("location")
            if not ready or target not in PLACES or shortest_route(pose, target, discovered) is not None:
                return False
        else:
            return False
        if now != event["at_ms"]:
            return False
    return (path == state.get("path") and pose == state.get("position") and now == state["time_ms"]
            and obstacles == state.get("obstacles") and halted == state["halted"])


def audit_navigation(scene, nav):
    if not audit_trace(scene, nav) or nav.get("destination") not in PLACES:
        return False
    state, status, destination = nav["state"], nav.get("status"), nav["destination"]
    if state["halted"]:
        return status == "stopped"
    if state["position"] == destination:
        return status == "arrived"
    last = state["events"][-1] if state["events"] else {}
    if status == "blocked" and last.get("type") == "obstacle":
        prior = {frozenset(edge) for edge in state["obstacles"][:-1]}
        route = shortest_route(state["position"], destination, prior)
        return bool(route and route[0] == last["edge"][1])
    return status == "unreachable" and last.get("type") == "unreachable" and last.get("location") == destination


def verify(intent, legs):
    intention("Inspect", {key: intent[key] for key in ("locations", "target", "scenario")})
    scene = SCENES[intent["scenario"]]
    reports, issues = [], []
    previous_events = []
    last_valid_state = {}
    valid_motion = True
    if len(legs) != len(intent["locations"]):
        issues.append("incomplete receipt chain")
    for expected, leg in zip(intent["locations"], legs):
        nav, observation, reading = leg["navigation"], leg["observation"], leg["reading"]
        state = nav["state"]
        events = state["events"]
        valid_motion = (valid_motion and audit_navigation(scene, nav) and events[:len(previous_events)] == previous_events
                        and nav["destination"] == expected)
        previous_events = events
        if not valid_motion:
            issues.append(f"{expected}: invalid motion trace")
        else:
            last_valid_state = state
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
    state = last_valid_state
    outcome = "complete" if not unresolved and not issues else ("partial" if done else "unresolved")
    return {"verified": outcome == "complete", "artifact": {
        "environment": "indoor visual simulation", "scenario": intent["scenario"], "target": intent["target"],
        "outcome": outcome, "inspections": reports, "unresolved": unresolved, "issues": issues,
        "path": state.get("path", []), "events": state.get("events", []),
        "safe_stop": state.get("halted", False), "clock": "simulation milliseconds"}}
