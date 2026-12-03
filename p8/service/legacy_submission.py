"""Recognize v0.1.1 API request keys from the immutable admission event."""

import hashlib
import json
import re
from uuid import UUID

from p8 import embodied, science
from p8.embodied.environment import PLACES, TARGETS, _TASK
from p8.runtime import Conflict
from p8.runtime.contracts import encoded
from .projects import apply_memory


LEGACY_SCOPE = {
    "inspection": sorted(["model.choose", *("embodied." + name for name in
        ("plan", "navigate", "recover", "observe", "perceive", "adjudicate", "verify"))]),
    "science": sorted(["model.choose", *("science." + name for name in
        ("discover", "retrieve", "extract", "synthesize", "assemble", "verify", "generate", "analyze", "verify_simulation"))]),
}


def _inspection_plan(body):
    objective = body.objective
    terms = " ".join(objective.casefold().strip().rstrip(".?!").split())
    places = re.findall(r"\b(?:gallery|library|studio)\b", terms)
    if len(places) != len(set(places)):
        # The original parser collapsed duplicate waypoints after checking the grammar.
        if len(objective) > 2000 or not _TASK.fullmatch(terms):
            raise ValueError("invalid legacy objective")
        places = sorted((p for p in PLACES if p in places), key=terms.index)
        target = next((t for t in TARGETS if t in terms), None)
        objective = "Inspect " + " and ".join(places) + (" for " + target if target else "")
    raw = embodied.build_plan("inspection", objective, body.parameters, body.mode).to_dict()
    raw["steps"][0]["arguments"]["objective"] = body.objective
    for step in raw["steps"]:
        if step["tool"] == "embodied.navigate":
            step["depends_on"] = [dep for dep in step["depends_on"] if not dep.startswith("observe_")]
    return raw


def _original_notes(original, note_ids):
    if (not isinstance(note_ids, list) or len(note_ids) > 3
            or any(str(UUID(x)) != x for x in note_ids) or len(set(note_ids)) != len(note_ids)):
        raise ValueError("invalid note identities")
    route = next(s for s in original["steps"] if s["id"] == "route" and s["tool"] == "model.choose")
    snapshot = route["arguments"]["context"]
    notes = json.loads(snapshot) if snapshot else []
    if not isinstance(notes, list) or len(notes) != len(note_ids):
        raise ValueError("invalid note snapshot")
    for n in notes:
        if (not isinstance(n, dict) or set(n) != {"source_task", "researcher_annotation"}
                or str(UUID(n["source_task"])) != n["source_task"]
                or not isinstance(n["researcher_annotation"], str)
                or not 1 <= len(n["researcher_annotation"]) <= 500):
            raise ValueError("invalid note provenance")
    return [{"source_task_id": n["source_task"], "text": n["researcher_annotation"]} for n in notes]


def legacy_task_id(db, workspace, body):
    """Return an existing receipt only when the v0.1.1 API would have generated it.

    The original key covered the compiled graph. Omitted defaults and normalized
    statistical inputs could be equivalent. A model-directed research graph
    replaced a valid explicit retrieval strategy with the model choice, so the
    original receipt could not distinguish those strategy values.
    """
    record = db.execute("""SELECT t.task_id,t.objective,t.permissions,t.max_steps,t.fingerprint,
        t.application_context,e.data->'plan' AS original FROM p8_task t
        JOIN p8_event e ON e.task_id=t.task_id AND e.kind='plan_accepted' AND e.data->>'revision'='1'
        WHERE t.workspace=%s AND t.request_id=%s ORDER BY e.id LIMIT 1""",
        (workspace, body.request_id)).fetchone()
    conflict = "request id reused for a different task"
    if not record or record["objective"] != body.objective or record["max_steps"] != 64:
        raise Conflict(conflict)
    scope = LEGACY_SCOPE["inspection" if body.kind == "inspection" else "science"]
    context = record["application_context"]
    expected_context = {"project_id": str(body.project_id)} if body.project_id else {}
    if body.use_project_memory and (not body.project_id or body.kind != "research" or body.mode == "deterministic"):
        raise Conflict(conflict)
    try:
        if body.use_project_memory:
            expected_context["note_ids"] = context["note_ids"]
        if context != expected_context or record["permissions"] != scope:
            raise Conflict(conflict)
        if body.kind == "inspection":
            candidate = _inspection_plan(body)
        else:
            plan = science.build_plan(body.kind, body.objective, body.parameters, body.mode)
            if body.use_project_memory:
                plan = apply_memory(plan, _original_notes(record["original"], context["note_ids"]))
            candidate = plan.to_dict()
            for step in candidate["steps"]:
                if step["tool"] in ("science.retrieve", "science.extract", "science.synthesize"):
                    step["arguments"].pop("evidence_schema", None)
                elif step["tool"] == "science.analyze":
                    step["arguments"].pop("protocol", None)
            verifier = candidate["steps"][-1]
            verifier["arguments"].pop("expected")
            artifact_step = verifier["arguments"]["artifact"]["$ref"].split(".")[0]
            verifier["depends_on"] = [artifact_step]
            if "reference" in verifier["arguments"]:
                verifier["depends_on"].append("sources")
        identity = [body.objective, candidate, scope, 64, 300]
        if context:
            identity.append(context)
        digest = hashlib.sha256(encoded(identity).encode()).hexdigest()
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, StopIteration) as error:
        raise Conflict(conflict) from error
    if candidate != record["original"] or digest != record["fingerprint"]:
        raise Conflict(conflict)
    return record["task_id"]
