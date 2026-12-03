"""Scientific plugins and auditable plans shared by the API, workers and benchmark."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from p8.runtime import Plan, Step, Tool

from .discovery import snapshot
from .evidence import make_claim, retrieve, synthesize, verify_artifact
from .statistics import CURRENT_PROTOCOL, Design, analyze, design_adapter, generate, verify_simulation


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Discovery(Payload):
    source: Literal["activity", "live"]
    topic: Literal["exercise_hypertension", "sleep_activity", "fall_prevention"] = (
        "exercise_hypertension"
    )
    keywords: str = Field(default="", pattern=r"^[A-Za-z0-9 -]{0,80}$")


class Source(Payload):
    snapshot: dict


class Search(Payload):
    question: str = Field(min_length=1, max_length=2000)
    strategy: Literal["keyword", "concept", "hybrid"] = "hybrid"
    limit: int = Field(default=5, ge=1, le=10)


class Rank(Search):
    snapshot: dict | None = None
    # Persisted release-0.1.1 plans omitted these version pins.
    evidence_schema: Literal[1, 2] = 1


class Retrieved(Payload):
    snapshot: dict | None = None
    question: str
    strategy: str
    limit: int
    version: str
    retrieved_at: str
    documents: list[dict] = Field(max_length=10)


class Extraction(Retrieved):
    evidence_schema: Literal[1, 2] = 1


class Claims(Payload):
    claims: list[dict] = Field(max_length=10)
    context: str


class Synthesis(Payload):
    retrieved: Retrieved
    claims: list[dict] = Field(max_length=10)
    focus: Literal["population", "outcome", "design", "uncertainty"]
    evidence_schema: Literal[1, 2] = 1


class Artifact(Payload):
    artifact: dict


class ExpectedSimulation(Payload):
    config: Design
    focus: Literal["precision", "attrition"]
    protocol: Literal["1", "2"] = CURRENT_PROTOCOL


class ExpectedResearch(Search):
    focus: Literal["population", "outcome", "design", "uncertainty"]
    simulation: ExpectedSimulation | None = None


class VerifyInput(Artifact):
    reference: dict | None = None
    expected: ExpectedResearch | None = None


class VerifySimulationInput(Artifact):
    expected: ExpectedSimulation | None = None


class Dossier(Payload):
    research: dict
    simulation: dict


class Verification(Artifact):
    verified: bool
    errors: list[str]


class Generation(Payload):
    config: Design


class Dataset(Payload):
    config: Design
    rows: list[dict] = Field(max_length=240)
    dataset_sha256: str


class Analysis(Payload):
    dataset: Dataset
    focus: Literal["precision", "attrition"]
    protocol: Literal["1", "2"] = "1"


def _claims(ctx, args):
    return Claims(
        claims=[make_claim(doc, schema=args.evidence_schema) for doc in args.documents],
        context="; ".join(
            d["study"] + " / " + (d.get("outcome") or "outcome unavailable")
            for d in args.documents
        )[:8192]
        or "No retrieved evidence",
    )


def register_tools(registry):
    definitions = [
        ("discover", Discovery, Source, lambda ctx, a: {"snapshot": snapshot(**a.model_dump())}),
        (
            "retrieve",
            Rank,
            Retrieved,
            lambda ctx, a: retrieve(**a.model_dump(exclude={"evidence_schema"}), schema=a.evidence_schema),
        ),
        ("extract", Extraction, Claims, _claims),
        (
            "synthesize",
            Synthesis,
            Artifact,
            lambda ctx, a: {
                "artifact": synthesize(a.retrieved.model_dump(), a.claims, a.focus, schema=a.evidence_schema)
            },
        ),
        (
            "assemble",
            Dossier,
            Artifact,
            lambda ctx, a: {"artifact": {**a.research, "simulation": a.simulation}},
        ),
        (
            "verify",
            VerifyInput,
            Verification,
            lambda ctx, a: verify_artifact(
                a.artifact, a.reference, a.expected.model_dump() if a.expected else None
            ),
        ),
        ("generate", Generation, Dataset, lambda ctx, a: generate(a.config.model_dump())),
        (
            "analyze",
            Analysis,
            Artifact,
            lambda ctx, a: {"artifact": analyze(a.dataset.model_dump(), a.focus, protocol=a.protocol)},
        ),
        (
            "verify_simulation",
            VerifySimulationInput,
            Verification,
            lambda ctx, a: verify_simulation(a.artifact, a.expected.model_dump() if a.expected else None),
        ),
    ]
    # v0.1.1 journaled the validated request before these fields existed. Current
    # plans pin protocol 2 and include the verifier's expected request explicitly.
    legacy_defaults = {
        "retrieve": (("evidence_schema", 1),),
        "extract": (("evidence_schema", 1),),
        "synthesize": (("evidence_schema", 1),),
        "analyze": (("protocol", "1"),),
        "verify": (("expected", None),),
        "verify_simulation": (("expected", None),),
    }
    for suffix, inputs, outputs, fn in definitions:
        name = "science." + suffix
        registry.register(
            Tool(name, inputs, outputs, fn, name, effect="read" if suffix == "discover" else "pure",
                 legacy_read_defaults=legacy_defaults.get(suffix, ()))
        )


def ref(path):
    return {"$ref": path}


def choice(identifier, objective, options, actor, context="", dependencies=()):
    return Step(
        identifier,
        "model.choose",
        {
            "objective": objective,
            "role": actor,
            "context": context,
            "choices": [{"key": key, "description": text} for key, text in options],
        },
        dependencies,
        actor,
    )


def build_plan(kind: str, objective: str, parameters: dict[str, Any], mode="single"):
    if mode not in {"deterministic", "single", "multi", "hybrid"}:
        raise ValueError("Unknown scientific execution mode")
    steps = []
    dynamic = mode != "deterministic"
    reference = None
    expected_deps = []
    if kind == "research":
        parameters = dict(parameters)
        trial_design = parameters.pop("simulation", None)
        external = parameters.pop("discovery", None)
        source_deps = []
        if external is not None:
            settings = Discovery.model_validate(external)
            steps.append(
                Step("sources", "science.discover", settings.model_dump(), (), "retrieval")
            )
            source_deps.append("sources")
            reference = ref("sources.snapshot")
        search = Search(question=objective, **parameters)
        args = {**search.model_dump(), "evidence_schema": 2}
        if reference is not None:
            args["snapshot"] = reference
        if dynamic:
            source_deps.append("route")
            expected_deps.append("route")
            steps.append(
                choice(
                    "route",
                    objective,
                    [
                        ("hybrid", "Merge keyword and biomedical concept rankings"),
                        ("keyword", "Search exact terms and study identifiers"),
                        ("concept", "Search biomedical synonyms and controlled concepts"),
                    ],
                    "coordinator",
                )
            )
            args["strategy"] = ref("route.choice")
        steps.append(
            Step(
                "retrieve",
                "science.retrieve",
                args,
                tuple(source_deps),
                "retrieval" if mode == "multi" else "coordinator",
            )
        )
        # Referencing individual fields preserves input contract validation before invocation.
        steps.append(
            Step(
                "extract",
                "science.extract",
                {**{k: ref("retrieve." + k) for k in Retrieved.model_fields}, "evidence_schema": 2},
                ("retrieve",),
                "extractor" if mode == "multi" else "coordinator",
            )
        )
        focus = "population"
        dependencies = ["retrieve", "extract"]
        if mode == "multi":
            steps.append(
                choice(
                    "priority",
                    objective,
                    [
                        ("population", "Emphasize eligibility differences"),
                        ("outcome", "Emphasize endpoint comparability"),
                        ("design", "Emphasize overlap and study design"),
                        ("uncertainty", "Emphasize differences between intervals"),
                    ],
                    "methodologist",
                    ref("extract.context"),
                    ("extract",),
                )
            )
            focus = ref("priority.choice")
            dependencies.append("priority")
            expected_deps.append("priority")
        steps.append(
            Step(
                "synthesis",
                "science.synthesize",
                {
                    "retrieved": ref("retrieve"), "claims": ref("extract.claims"),
                    "focus": focus, "evidence_schema": 2,
                },
                tuple(dependencies),
                "synthesist" if mode == "multi" else "coordinator",
            )
        )
        verifier = "science.verify"
        dependency = "synthesis"
        expected = {**search.model_dump(), "strategy": args["strategy"], "focus": focus, "simulation": None}
        if trial_design is not None:
            # The simulation runs independently alongside retrieval. A single verified
            # dossier preserves both the source interpretation and hypothetical analysis.
            numerical_plan = build_plan("simulation", objective, trial_design, mode)
            expected["simulation"] = numerical_plan.steps[-1].arguments["expected"]
            if dynamic:
                expected_deps.append("focus")
            steps.extend(numerical_plan.steps[:-1])
            steps.append(
                Step(
                    "dossier",
                    "science.assemble",
                    {"research": ref("synthesis.artifact"), "simulation": ref("analysis.artifact")},
                    ("synthesis", "analysis"),
                    "coordinator",
                )
            )
            dependency = "dossier"
    elif kind == "simulation":
        cfg = design_adapter.validate_python(parameters)
        steps.append(
            Step("cohort", "science.generate", {"config": cfg.model_dump()}, (), "statistician")
        )
        focus = "precision"
        dependencies = ["cohort"]
        if dynamic:
            steps.append(
                choice(
                    "focus",
                    objective,
                    [
                        ("precision", "Quantify Monte Carlo sampling error"),
                        ("attrition", "Inspect differences in missing outcomes across groups"),
                    ],
                    "statistician",
                )
            )
            focus = ref("focus.choice")
            dependencies.append("focus")
        steps.append(
            Step(
                "analysis",
                "science.analyze",
                {"dataset": ref("cohort"), "focus": focus, "protocol": CURRENT_PROTOCOL},
                tuple(dependencies),
                "statistician",
            )
        )
        verifier = "science.verify_simulation"
        dependency = "analysis"
        expected = {"config": cfg.model_dump(), "focus": focus, "protocol": CURRENT_PROTOCOL}
        if dynamic:
            expected_deps.append("focus")
    else:
        raise ValueError("Unknown scientific task kind")
    verification_args = {"artifact": ref(dependency + ".artifact"), "expected": expected}
    verify_deps = [dependency, *expected_deps]
    if reference is not None:
        verify_deps.append("sources")
        verification_args["reference"] = reference
    steps.append(
        Step(
            "verify",
            verifier,
            verification_args,
            tuple(verify_deps),
            "verifier" if mode == "multi" else "coordinator",
        )
    )
    return Plan(tuple(steps), verifier, mode)
