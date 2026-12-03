"""Compile a model-authored staged plan to trusted bindings for an immutable visual simulator."""

import json
from dataclasses import dataclass

from p8.embodied.environment import initial, intention
from p8.runtime import InvalidPlan, Plan, Step

PRIMITIVES = ("navigate", "recover", "observe", "perceive")
VERIFIER = "embodied.verify"
PERMISSIONS = frozenset(f"embodied.{verb}" for verb in ("plan", *PRIMITIVES, "verify"))
MAX_STEPS = 14


def distinct_keys(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise InvalidPlan("Duplicate JSON property")
        obj[name] = value
    return obj


@dataclass(frozen=True)
class Mission:
    objective: str
    scenario: str
    locations: tuple[str, ...]
    target: str

    @classmethod
    def parse(cls, objective, scenario):
        trusted = intention(objective, {"scenario": scenario})
        return cls(objective, scenario, tuple(trusted["locations"]), trusted["target"])

    @property
    def vocabulary(self):
        return {f"{verb} {place}": (verb, place) for place in self.locations for verb in PRIMITIVES}

    def schema(self, *, serial=False):
        # Grammar restricts syntax and names. Semantic scheduling is checked independently below.
        group = {"type": "array", "items": {"type": "string", "enum": list(self.vocabulary)},
                 "minItems": 1, "maxItems": 1 if serial else len(self.locations)}
        return {"type": "object", "additionalProperties": False, "required": ["stages", "verifier"],
                "properties": {"stages": {"type": "array", "minItems": 3, "maxItems": 4*len(self.locations),
                                          "items": group}, "verifier": {"type": "string", "enum": [VERIFIER]}}}


def ref(step, field=None):
    return {"$ref": step + ("." + field if field else "")}


def compile_proposal(mission, raw, registry, step_budget=MAX_STEPS, *, serial=False):
    if Mission.parse(mission.objective, mission.scenario) != mission:
        raise InvalidPlan("Mission scope differs from the original objective")
    if not isinstance(raw, str):
        raise InvalidPlan("Expected a text plan")
    try:
        size = len(raw.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise InvalidPlan("Plan contains invalid Unicode") from exc
    if size > 2200:
        raise InvalidPlan("Plan response exceeds budget")
    if type(step_budget) is not int or not 5 <= step_budget <= MAX_STEPS:
        raise InvalidPlan("Step budget outside operator policy")
    try:
        graph = json.loads(raw, object_pairs_hook=distinct_keys)
    except (ValueError, RecursionError) as exc:
        raise InvalidPlan("Plan must be a single JSON object with unique fields") from exc
    if not isinstance(graph, dict) or set(graph) != {"verifier", "stages"} or graph["verifier"] != VERIFIER:
        raise InvalidPlan("The original inspection verifier is required")
    groups = graph["stages"]
    if not isinstance(groups, list) or not 1 <= len(groups) <= step_budget-2:
        raise InvalidPlan("Invalid stage count")
    vocabulary = mission.vocabulary
    stages, schedule = [], {}
    for stage_no, group in enumerate(groups):
        if not isinstance(group, list) or not 1 <= len(group) <= (1 if serial else len(mission.locations)):
            raise InvalidPlan("Each stage requires a bounded nonempty operation group")
        for name in group:
            if not isinstance(name, str) or name not in vocabulary or name in schedule:
                raise InvalidPlan("Duplicate, out-of-scope or unauthorized operation")
            schedule[name] = stage_no
        stages.append(group)
    if len(schedule) + 2 > step_budget:
        raise InvalidPlan("Proposed operations exceed step budget")
    for place in mission.locations:
        chain = [f"{verb} {place}" for verb in PRIMITIVES if verb != "recover" or f"recover {place}" in schedule]
        if any(name not in schedule for name in chain):
            raise InvalidPlan(f"Missing required navigation, observation or perception for {place}")
        if any(schedule[first] >= schedule[second] for first, second in zip(chain, chain[1:])):
            raise InvalidPlan(f"Order operations on {place} as navigate, optional recover, observe, perceive")
    for source, destination in zip(mission.locations, mission.locations[1:]):
        if schedule[f"observe {source}"] >= schedule[f"navigate {destination}"]:
            raise InvalidPlan("Capture each location before moving to the next requested waypoint")

    # Mission, destinations, robot state and verifier inputs derive from trusted values or prior receipts.
    # A model controls scheduling and optional recovery, never raw arguments or tool identity bindings.
    steps = [Step("intent", "embodied.plan", {"objective": mission.objective, "parameters": {"scenario": mission.scenario}})]
    receipts, previous_stage = {}, ["intent"]
    for group in stages:
        ids = []
        for name in group:
            verb, place = vocabulary[name]
            location_no = mission.locations.index(place)
            identifier = f"{verb}_{place}"
            leg = receipts.setdefault(place, {})
            deps = list(previous_stage)

            def output(source, field=None):
                if source not in deps:
                    deps.append(source)
                return ref(source, field)

            if verb == "navigate":
                start = initial()
                if location_no:
                    prior = receipts[mission.locations[location_no-1]]
                    start = output(prior["navigation"], "state")
                args = {"scenario": mission.scenario, "previous": start, "destination": place}
                leg["navigation"] = identifier
            elif verb == "recover":
                args = {"scenario": mission.scenario, "navigation": output(leg["navigation"]), "decision": "reroute"}
                leg["navigation"] = identifier
            elif verb == "observe":
                args = {"scenario": mission.scenario, "navigation": output(leg["navigation"])}
                leg["observation"] = identifier
            else:
                args = {"observation": output(leg["observation"]), "target": mission.target}
                leg["reading"] = identifier
            steps.append(Step(identifier, f"embodied.{verb}", args, tuple(deps)))
            ids.append(identifier)
        previous_stage = ids
    evidence = [{key: ref(step) for key, step in receipts[place].items()} for place in mission.locations]
    deps = tuple(dict.fromkeys(["intent", *previous_stage, *(step for leg in receipts.values() for step in leg.values())]))
    steps.append(Step("verify", VERIFIER, {"intent": ref("intent"), "legs": evidence}, deps))
    plan = Plan(tuple(steps), VERIFIER, mode="hybrid")
    for step in plan.steps:
        tool = registry.tools.get(step.tool)
        if tool is None or tool.permission != step.tool or tool.effect != "pure" or step.tool not in PERMISSIONS:
            raise InvalidPlan("Simulator binding is outside trusted permissions")
    registry.validate(plan, PERMISSIONS, step_budget)
    return plan
