"""Bounded topological indoor simulator. All clocks are integers in simulated ms."""

import re
from collections import deque
from dataclasses import dataclass

# A connected set of named map waypoints. Coordinates are in metres in the map frame.
MAP = {"dock": (0, 0), "hall": (1, 0), "gallery": (2, 0), "library": (1, 1),
       "studio": (2, 1)}
EDGES = (("dock", "hall"), ("hall", "gallery"), ("hall", "library"),
         ("gallery", "studio"), ("library", "studio"))
PLACES = ("gallery", "library", "studio")
TARGETS = ("red crate", "blue cylinder")
_PLACE = r"(?:(?:the|a) )?(?:gallery|library|studio)"
_PLACES = rf"{_PLACE}(?:(?:,? and |, | then | and then ){_PLACE})*"
_OBJECT = r"(?:(?:the|a) )?(?:red crate|blue cylinder)"
_TASK = re.compile(
    rf"(?:please )?(?:(?:inspect|check|visit|search)(?: {_PLACES})?(?: for {_OBJECT})?"
    rf"|(?:find|locate|look for) {_OBJECT}(?: (?:in|at) {_PLACES})?)"
)
MOVE_MS = 2500  # One metre per edge at 0.4 m/s.
MAX_MOVES = 12
MAX_SENSOR_AGE_MS = 250


@dataclass(frozen=True)
class Scene:
    objects: tuple[str, str, str]
    blocked: tuple[tuple[str, str], ...] = ()
    camera_fault: str = ""
    bad_localization: str = ""
    light: float = 1.0
    seed: int = 0
    stale_pose_at: str = ""


# Controller and independent scorer access this table. Planners only receive sensor reports.
SCENES = {
    "gallery": Scene(("red crate", "blue cylinder", "")),
    "detour": Scene(("red crate", "", "blue cylinder"), (("hall", "gallery"),), seed=7),
    "closed": Scene(("", "red crate", "blue cylinder"),
                    (("gallery", "studio"), ("library", "studio")), seed=2),
    "camera_loss": Scene(("blue cylinder", "", "red crate"), camera_fault="library"),
    "stale": Scene(("", "blue cylinder", "red crate"), camera_fault="gallery", seed=9),
    "localization": Scene(("red crate", "blue cylinder", ""), bad_localization="hall"),
    "dim": Scene(("blue cylinder", "red crate", ""), light=.48, seed=13),
    "blackout": Scene(("red crate", "blue cylinder", ""), light=.02, seed=4),
    "changed_layout": Scene(("", "blue cylinder", "red crate"), (("hall", "library"),), seed=15),
    "pose_outage": Scene(("red crate", "", ""), stale_pose_at="hall"),
}


def intention(objective, parameters):
    """Structured constraints can supply missing details; conflicting details require clarification."""
    if not isinstance(objective, str) or not objective.strip() or len(objective) > 2000:
        raise ValueError("Supply a bounded inspection objective")
    if not isinstance(parameters, dict) or parameters.keys() - {"locations", "target", "scenario"}:
        raise ValueError("Unknown inspection parameters")
    terms = " ".join(objective.casefold().strip().rstrip(".?!").split())
    if not _TASK.fullmatch(terms):
        raise ValueError("Specify an indoor inspection, e.g. 'Inspect the gallery and library for the red crate'")
    locations = [p for p in PLACES if re.search(r"\b" + p + r"\b", terms)]
    locations.sort(key=terms.index)
    goals = [o for o in TARGETS if re.search(r"\b" + o + r"\b", terms)]
    explicit = parameters.get("locations", locations)
    target = parameters.get("target", goals[0] if len(goals) == 1 else None)
    scenario = parameters.get("scenario", "gallery")
    if (not isinstance(explicit, list) or not 1 <= len(explicit) <= len(PLACES)
            or any(p not in PLACES for p in explicit) or len(set(explicit)) != len(explicit)):
        raise ValueError("Choose distinct inspection locations from gallery, library and studio")
    if locations and explicit != locations:
        raise ValueError("Named waypoints conflict with the requested inspection order")
    if target not in TARGETS or (goals and goals != [target]):
        raise ValueError("Identify one consistent inspection target: red crate or blue cylinder")
    if not isinstance(scenario, str) or scenario not in SCENES:
        raise ValueError("Unrecognized indoor scenario")
    return {"locations": explicit, "target": target, "scenario": scenario}


def blocked_edges(scene):
    return {frozenset(edge) for edge in scene.blocked}


def shortest_route(source, target, obstacles):
    queue = deque([(source, [])])
    seen = {source}
    while queue:
        here, path = queue.popleft()
        if here == target:
            return path
        for a, b in EDGES:
            if here not in (a, b) or frozenset((a, b)) in obstacles:
                continue
            other = b if a == here else a
            if other not in seen:
                seen.add(other)
                queue.append((other, [*path, other]))
    return None


def initial():
    return {"position": "dock", "time_ms": 0, "path": ["dock"], "events": [],
            "obstacles": [], "halted": False}


def navigate(scenario, previous, destination, action="attempt"):
    """Clocked controller; it discovers barriers only when approaching their edges."""
    if scenario not in SCENES or destination not in PLACES or action not in {"attempt", "reroute", "stop"}:
        raise ValueError("Command outside the simulated mission envelope")
    scene = SCENES[scenario]
    state = {**previous, "path": list(previous["path"]), "events": list(previous["events"]),
             "obstacles": [list(edge) for edge in previous["obstacles"]]}
    events = state["events"]
    known = {frozenset(edge) for edge in state["obstacles"]}

    def result(status):
        movement = len(state["path"]) - 1
        return {"state": state, "destination": destination, "status": status,
                "summary": f"Command status {status}; position {state['position']}; "
                           f"destination {destination}; {MAX_MOVES-movement} movement edges remaining."}

    if state["halted"]:
        return result("stopped")
    if action == "stop":
        state["halted"] = True
        events.append({"type": "safe_stop", "at_ms": state["time_ms"], "reason": "planner"})
        return result("stopped")
    while state["position"] != destination:
        here = state["position"]
        pose_capture = state["time_ms"] - (650 if here == scene.stale_pose_at else 0)
        pose_stale = state["time_ms"] - pose_capture > MAX_SENSOR_AGE_MS
        if here == scene.bad_localization or pose_stale or len(state["path"]) - 1 >= MAX_MOVES:
            reason = ("localization_lost" if here == scene.bad_localization else
                      "stale_pose" if pose_stale else "motion_budget")
            state["halted"] = True
            events.append({"type": "safe_stop", "at_ms": state["time_ms"], "reason": reason})
            return result("stopped")
        route = shortest_route(here, destination, known)
        if not route:
            events.append({"type": "unreachable", "location": destination, "at_ms": state["time_ms"]})
            return result("unreachable")
        next_place = route[0]
        edge = frozenset((here, next_place))
        if edge in blocked_edges(scene):
            state["time_ms"] += 100
            known.add(edge)
            state["obstacles"].append([here, next_place])
            events.append({"type": "obstacle", "edge": [here, next_place], "at_ms": state["time_ms"]})
            if action == "attempt":
                return result("blocked")
            continue
        state["position"] = next_place
        state["path"].append(next_place)
        state["time_ms"] += MOVE_MS
        events.append({"type": "move", "from": here, "to": next_place, "at_ms": state["time_ms"]})
    return result("arrived")


def recover(scenario, navigation, decision):
    if decision not in {"reroute", "stop"}:
        raise ValueError("Unknown recovery decision")
    if navigation["status"] != "blocked":
        return navigation
    return navigate(scenario, navigation["state"], navigation["destination"], decision)
