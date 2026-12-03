"""Compile indoor tasks to the shared durable runtime."""

import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from p8.runtime import Plan, Step, Tool
from .camera import capture, perceive
from .environment import initial, intention, navigate, recover
from .verification import verify


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Intent(Schema):
    locations: list[Literal["gallery", "library", "studio"]] = Field(min_length=1, max_length=3)
    target: Literal["red crate", "blue cylinder"]
    scenario: str


class Request(Schema):
    objective: str
    parameters: dict


class State(Schema):
    position: str
    time_ms: int = Field(ge=0)
    path: list[str] = Field(min_length=1, max_length=13)
    events: list[dict] = Field(max_length=32)
    obstacles: list[list[str]] = Field(max_length=5)
    halted: bool


class Navigate(Schema):
    scenario: str
    previous: State
    destination: str


class Navigation(Schema):
    state: State
    destination: str
    status: Literal["arrived", "blocked", "stopped", "unreachable"]
    summary: str


class Recovery(Schema):
    scenario: str
    navigation: Navigation
    decision: Literal["reroute", "stop"]


class Capture(Schema):
    scenario: str
    navigation: Navigation


class Frame(Schema):
    location: str
    requested: str
    delivered_ms: int
    capture_ms: int | None
    frame_id: str
    map_xy: list[int]
    sha256: str | None
    png_base64: str | None = Field(max_length=45000)
    status: Literal["available", "unavailable"]


class Interpret(Schema):
    observation: Frame
    target: Literal["red crate", "blue cylinder"]


class Reading(Schema):
    decision: Literal["present", "absent", "unknown"]
    reason: str
    pixels: int = Field(ge=0)


class Adjudication(Schema):
    reading: Reading
    choice: Literal["retain", "abstain"]


def _judge(_, args):
    if args.choice == "retain":
        return args.reading.model_dump()
    return {"decision": "unknown", "reason": "specialist_abstained", "pixels": args.reading.pixels}


def _perceive(_, args):
    if os.environ.get("P8_PERCEPTION_BACKEND", "structured") == "p3":
        from .p3_adapter import infer
        return infer(args.observation.model_dump(), args.target)
    return perceive(args.observation.model_dump(), args.target)


class Receipt(Schema):
    navigation: Navigation
    observation: Frame
    reading: Reading


class Evidence(Schema):
    intent: Intent
    legs: list[Receipt] = Field(min_length=1, max_length=3)


class Verification(Schema):
    verified: bool
    artifact: dict


def _nav(ctx, args):
    ctx.check_active()
    if os.environ.get("P8_SIM_TRANSPORT") == "ros2":
        from .ros_transport import exchange
        return exchange("navigate", args.model_dump())
    return navigate(args.scenario, args.previous.model_dump(), args.destination)


def _recover(ctx, args):
    ctx.check_active()
    if os.environ.get("P8_SIM_TRANSPORT") == "ros2":
        from .ros_transport import exchange
        return exchange("recover", args.model_dump())
    return recover(args.scenario, args.navigation.model_dump(), args.decision)


def _capture(ctx, args):
    ctx.check_active()
    if os.environ.get("P8_SIM_TRANSPORT") == "ros2":
        from .ros_transport import exchange
        return exchange("observe", args.model_dump())
    return capture(args.scenario, args.navigation.model_dump())


def register(registry):
    definitions = [
        ("plan", Request, Intent, lambda _, v: intention(v.objective, v.parameters)),
        ("navigate", Navigate, Navigation, _nav),
        ("recover", Recovery, Navigation, _recover),
        ("observe", Capture, Frame, _capture),
        ("perceive", Interpret, Reading, _perceive),
        ("adjudicate", Adjudication, Reading, _judge),
        ("verify", Evidence, Verification, lambda _, v: verify(v.intent.model_dump(), [leg.model_dump() for leg in v.legs])),
    ]
    for suffix, input_type, output_type, fn in definitions:
        name = f"embodied.{suffix}"
        # These tools compute checkpoints in an isolated simulator; no actuator side effects.
        registry.register(Tool(name, input_type, output_type, fn, name, effect="pure"))


def ref(step, field=""):
    return {"$ref": step + ("." + field if field else "")}


def inspection_plan(kind, objective, parameters, mode="single"):
    if kind != "inspection" or mode not in {"deterministic", "single", "multi", "hybrid"}:
        raise ValueError("Unsupported inspection workflow")
    intent = intention(objective, parameters)
    multiple = mode == "multi"
    steps = [Step("plan", "embodied.plan", {"objective": objective, "parameters": parameters},
                  actor="coordinator" if multiple else "agent")]
    receipts, evidence_dependencies = [], ["plan"]
    previous = initial()
    last_navigation = None
    for number, destination in enumerate(intent["locations"]):
        nav, decision, recovered, frame, reading = [f"{prefix}_{number}" for prefix in
                                                    ("navigate", "decision", "recover", "observe", "perceive")]
        steps.append(Step(nav, "embodied.navigate", {"scenario": ref("plan", "scenario"), "previous": previous,
                                                     "destination": destination},
                          ("plan", last_navigation) if last_navigation else ("plan",),
                          "navigator" if multiple else "agent"))
        choice = "reroute"
        deps = ["plan", nav]
        if mode != "deterministic":
            steps.append(Step(decision, "model.choose", {
                "objective": "When a route is blocked choose reroute to try a permitted alternative. "
                             "Choose stop if further execution is unsafe.",
                "context": ref(nav, "summary"), "role": "navigation specialist" if multiple else "agent",
                "choices": [{"key": "reroute", "description": "Use the updated map and motion interlocks"},
                            {"key": "stop", "description": "End a blocked mission and preserve evidence"}]},
                (nav,), "spatial_planner" if multiple else "agent"))
            choice = ref(decision, "choice")
            deps.append(decision)
        steps.append(Step(recovered, "embodied.recover", {"scenario": ref("plan", "scenario"),
                          "navigation": ref(nav), "decision": choice}, tuple(deps), "navigator" if multiple else "agent"))
        steps.append(Step(frame, "embodied.observe", {"scenario": ref("plan", "scenario"),
                          "navigation": ref(recovered)}, ("plan", recovered), "camera" if multiple else "agent"))
        steps.append(Step(reading, "embodied.perceive", {"observation": ref(frame), "target": ref("plan", "target")},
                          ("plan", frame), "perception" if multiple else "agent"))
        if multiple:
            reviewer, adjudicated = f"specialist_{number}", f"adjudicated_{number}"
            steps.append(Step(reviewer, "model.choose", {
                "objective": "Retain a reading supported by matching geometry or a well-lit frame with no "
                             "matching marker. Abstain on stale, missing, underexposed or ambiguous evidence.",
                "context": ref(reading, "reason"), "role": "perception_reviewer",
                "choices": [{"key": "retain", "description": "Retain the camera finding"},
                            {"key": "abstain", "description": "Abstain because visual evidence is insufficient"}]},
                (reading,), "perception_reviewer"))
            steps.append(Step(adjudicated, "embodied.adjudicate", {"reading": ref(reading), "choice": ref(reviewer, "choice")},
                              (reading, reviewer), "perception_reviewer"))
            reading = adjudicated
        receipts.append({"navigation": ref(recovered), "observation": ref(frame), "reading": ref(reading)})
        evidence_dependencies.extend((recovered, frame, reading))
        previous, last_navigation = ref(recovered, "state"), recovered
    steps.append(Step("verify", "embodied.verify", {"intent": ref("plan"), "legs": receipts},
                      tuple(evidence_dependencies), "verifier" if multiple else "agent"))
    return Plan(tuple(steps), "embodied.verify", mode)
