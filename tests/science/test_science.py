from copy import deepcopy
import json
from pathlib import Path
from statistics import NormalDist

import pytest
from pydantic import ValidationError

from p8.model.contracts import Decision, Selection
from p8.runtime import Plan, Registry, Tool
from p8.runtime.contracts import resolve, validate_model
from p8.science import build_plan, register_tools, research, review, simulate
from p8.science.evidence import make_claim, verify_artifact, verify_claim
from p8.science.sources import digest, load_corpus
from p8.science.statistics import continuous_power, verify_simulation

COMMON = {"seed": 17, "n_per_arm": 40, "alpha": 0.05, "dropout": 0.1, "replicates": 100}
NORMAL = dict(
    **COMMON,
    outcome="continuous",
    baseline_mean=0.0,
    difference=0.6,
    standard_deviation=1.0,
    desired_power=0.8,
)


def test_frozen_study_quantities_and_correction_links():
    docs = {d["id"]: d for d in load_corpus()["documents"]}
    assert docs["NCT00000620"]["sample"] == 10251
    assert docs["PMID:20228401"]["sample"] == 4733
    assert {"type": "Erratum in", "pmid": "29262284"} in docs["PMID:26551272"][
        "publication_notices"
    ]
    claim = make_claim(docs["PMID:20228401"])
    assert claim["quantities"] == {
        "measure": "hazard ratio",
        "value": 0.88,
        "lower": 0.73,
        "upper": 1.06,
    }
    claim["text"] = claim["text"].replace("0.88", "0.78")
    assert not verify_claim(claim, list(docs.values()))["verified"]


def test_original_extraction_and_reviews_keep_distinct_provenance():
    original = research("SPRINT blood pressure clinical outcomes")
    assert verify_artifact(original)["verified"]
    ident = original["claims"][0]["id"]
    revision = review(
        original, ident, "Notation clarified", "correct", "user-1", "Human-authored interpretation."
    )
    assert revision["reviews"][0]["replacement"] == "Human-authored interpretation."
    corrected = review(
        original, ident, "Compared with source", "correct", "reviewer", "72", "sample"
    )
    assert corrected["studies"] == original["studies"]
    assert corrected["reviewed_studies"][0]["sample"] == 72
    assert corrected["reviews"][0]["previous"] == original["studies"][0]["sample"]
    with pytest.raises(ValueError):
        review(original, ident, "Unsupported count", "correct", "reviewer", "-1", "sample")
    assert not original["reviews"]
    assert original["claims"] == revision["claims"]
    with pytest.raises(ValueError):
        review(original, ident, "No replacement", "correct", "user-1")


def test_unsupported_question_is_explicit_and_tampering_detected():
    assert (
        "dementia" in research("Long-term dementia outcomes for SPRINT")["uncovered_question_terms"]
    )
    result = research("lunar basalt temperatures")
    assert result["finding"] == "insufficient_evidence"
    assert verify_artifact(result)["verified"]
    original = research("SPRINT and ACCORD pressure trial")
    result = deepcopy(original)
    result["claims"].pop()
    result["documents"].pop()
    assert not verify_artifact(result)["verified"]
    result = deepcopy(original)
    result["documents"][0]["excerpt"] = "modified"
    assert not verify_artifact(result)["verified"]
    result = deepcopy(original)
    result["studies"][0]["sample"] = -6
    assert not verify_artifact(result)["verified"]


def test_balanced_normal_power_reference_and_seeded_rows():
    result = simulate(NORMAL)
    assert result == simulate(NORMAL)
    assert result["rows"] != simulate({**NORMAL, "seed": 18})["rows"]
    assert verify_simulation(result)["verified"]
    result["analysis"]["effect"] += 0.5
    assert not verify_simulation(result)["verified"]
    z = NormalDist().inv_cdf(0.975)
    noncentral = 0.6 / (2 / 40) ** 0.5
    expected = 1 - NormalDist().cdf(z - noncentral) + NormalDist().cdf(-z - noncentral)
    assert continuous_power(0.6, 1.0, 40, 40, 0.05) == pytest.approx(expected)
    assert continuous_power(0, 1.0, 40, 40, 0.05) == pytest.approx(0.05)
    tiny = simulate({**NORMAL, "difference": 1e-250})["analysis"]
    assert tiny["sample_size_status"] == "exceeds exact JSON integer precision"
    assert simulate(NORMAL)["analysis"]["sample_size_per_arm_normal_approximation"] == 49


@pytest.mark.parametrize(
    "options",
    [
        {"outcome": "binary", "control_probability": 0.1, "intervention_probability": 0.25},
        {
            "outcome": "survival",
            "control_hazard": 0.1,
            "intervention_hazard": 0.08,
            "horizon": 12.0,
        },
    ],
)
def test_binary_and_censored_survival(options):
    r = simulate({**COMMON, "replicates": 20, **options})
    assert verify_simulation(r)["verified"]
    assert 0 <= r["analysis"]["p"] <= 1
    if options["outcome"] == "survival":
        assert all(row["value"] is None or row["value"] <= 12 for row in r["rows"])


def test_missing_unbounded_or_unknown_design_rejected():
    for config in (
        {},
        {**NORMAL, "n_per_arm": 5000},
        {**NORMAL, "untrusted": "do something"},
        {**NORMAL, "difference": float("nan")},
    ):
        with pytest.raises(ValidationError):
            simulate(config)


def test_verification_checks_requested_analyses_and_human_revision_provenance():
    dossier = research("SPRINT")
    design = {"config": NORMAL, "focus": "precision"}
    request = {
        "question": "SPRINT", "strategy": "hybrid", "limit": 5, "focus": "population",
        "simulation": design,
    }
    assert not verify_artifact(dossier, expected_request=request)["verified"]
    dossier["simulation"] = simulate(NORMAL)
    assert verify_artifact(dossier, expected_request=request)["verified"]
    assert not verify_artifact(dossier, expected_request={**request, "question": "ACCORD"})["verified"]
    wrong_seed = {"config": {**NORMAL, "seed": 24}, "focus": "precision"}
    assert not verify_simulation(dossier["simulation"], wrong_seed)["verified"]
    assert not verify_simulation({"analysis": {}}, design)["verified"]
    assert not verify_artifact({"type": "research"})["verified"]
    ident = dossier["claims"][0]["id"]
    updated = review(dossier, ident, "No participants enrolled", "correct", "reviewer", "0", "sample")
    assert verify_artifact(updated)["verified"]
    assert not verify_artifact(updated, expected_request=request)["verified"]
    updated["reviewed_studies"][0]["sample"] = 240
    assert not verify_artifact(updated)["verified"]


def test_extreme_mean_difference_still_requires_two_observed_participants_per_arm():
    assert simulate({**NORMAL, "difference": 1000, "dropout": 0})["analysis"]["sample_size_per_arm_normal_approximation"] == 2


def test_historical_dossiers_and_reference_simulations_can_be_rechecked():
    # Frozen output of research() and simulate() from release commit 4a775c9.
    dossier = json.loads(Path(__file__).with_name("protocol1-dossier.json").read_text(encoding="utf8"))
    old = dossier["simulation"]
    current = simulate(old["config"])
    environment = current["tool_versions"]
    if (environment["numpy"], environment["scipy"]) == ("2.2.5", "1.15.3"):
        # The installed 0.1.1 Linux release produced byte-identical results under these pins.
        old["tool_versions"].update(numpy="2.2.5", scipy="1.15.3")
        assert digest(dossier) == "2f56a768687d27ad780b399f62c944a106b56ca25a8a6ee5d8c95671e16ff94b"
    else:
        assert digest(dossier) == "0b1027055c09db3a3e9b6da969bb39df9e0a0df8111938fc5da92b9762f0705c"
    field = "sample_size_per_arm_normal_approximation"
    assert old["analysis"][field] == 1
    assert current["analysis"][field] == 2
    expected = {"config": old["config"], "focus": old["focus"], "protocol": "2"}
    assert verify_simulation(current, expected)["verified"]
    assert not verify_simulation(old, expected)["verified"]
    if any(environment[k] != old["tool_versions"][k] for k in ("numpy", "scipy")):
        assert "Recomputed tool_versions differs" in verify_artifact(dossier)["errors"]
        return
    assert verify_simulation(old)["verified"]
    assert verify_artifact(dossier)["verified"]
    old["analysis"][field] = 2
    assert not verify_artifact(dossier)["verified"]


def test_release_011_checkpoint_can_resume_under_its_original_plan():
    record = json.loads(
        Path(__file__).with_name("schema1-checkpoint.json").read_text(encoding="utf8")
    )
    registry = Registry()
    register_tools(registry)
    plan = Plan.from_dict(record["plan"])
    registry.validate(plan, registry.tools)
    outputs = {}
    for step in plan.steps:
        tool = registry.tools[step.tool]
        args = validate_model(tool.input_model, resolve(step.arguments, outputs))
        result = validate_model(tool.output_model, tool.function(None, args)).model_dump(mode="json")
        if step.id == "extract":
            assert result == record["extracted"]
            outputs[step.id] = record["extracted"]
        else:
            outputs[step.id] = result
    assert outputs["verify"]["verified"]
    assert outputs["verify"]["artifact"]["schema"] == 1


@pytest.mark.parametrize(
    "kind,parameters",
    [
        ("research", {}),
        ("simulation", NORMAL),
        ("research", {"simulation": NORMAL}),
        ("research", {"discovery": {"source": "activity"}}),
    ],
)
@pytest.mark.parametrize("mode", ["single", "multi", "deterministic"])
def test_plan_calls_typed_tools_and_requires_a_verified_output(kind, parameters, mode):
    registry = Registry()
    register_tools(registry)

    def choose(_, arg):
        return {
            "choice": arg.choices[0].key,
            "backend": "fixture",
            "model": "bounded-fixture",
            "latency_ms": 0,
        }

    registry.register(Tool("model.choose", Decision, Selection, choose, "model.choose"))
    question = "Exercise hypertension" if "discovery" in parameters else "Compare SPRINT and ACCORD outcomes"
    plan = build_plan(kind, question, parameters, mode)
    registry.validate(plan, registry.tools.keys())
    outputs = {}
    for step in plan.steps:
        tool = registry.tools[step.tool]
        args = validate_model(tool.input_model, resolve(step.arguments, outputs))
        result = tool.function(None, args)
        outputs[step.id] = validate_model(tool.output_model, result).model_dump(mode="json")
    assert outputs["verify"]["verified"]
    if "discovery" in parameters:
        assert any(c["document_id"].startswith("PMID:") for c in outputs["extract"]["claims"])
        assert "outcome unavailable" in outputs["extract"]["context"]
    assert (any(step.tool == "model.choose" for step in plan.steps)) == (mode != "deterministic")
