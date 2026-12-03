"""Passage-grounded extraction, retrieval and revision-tracked human review."""

from __future__ import annotations

import math
import re
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime

from .discovery import new_claim
from .sources import digest, load_corpus

STOP = {
    "a",
    "an",
    "the",
    "is",
    "on",
    "of",
    "all",
    "in",
    "and",
    "to",
    "for",
    "with",
    "what",
    "how",
    "did",
    "does",
    "were",
    "studies",
    "study",
    "participants",
    "patients",
    "trial",
    "compare",
    "results",
    "who",
    "which",
    "reported",
    "do",
    "among",
    "between",
    "evidence",
    "show",
    "tell",
    "me",
    "about",
    "using",
    "without",
}
CONCEPTS = {
    "pressure": ("hypertension", "hypertensive", "blood pressure", "systolic", "sbp"),
    "older": ("elderly", "geriatric", "aged 75", "age 75", "older"),
    "risk": ("cvd", "cardiovascular", "heart disease", "cardiac"),
    "diabetes": ("t2dm", "type 2 diabetes", "diabetic"),
    "enrollment": ("enrollment", "enrolment", "registered", "registration", "registry"),
    "effect": ("hazard ratio", "treatment effect", "primary composite"),
}


def words(text):
    return [x for x in re.findall(r"[a-z0-9]+", text.lower()) if x not in STOP]


def concepts(text):
    text = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    return {
        key
        for key, aliases in CONCEPTS.items()
        if any(re.search(r"\b" + alias + r"\b", text) for alias in aliases)
    }


def searchable(doc):
    content = " ".join(
        str(doc[k])
        for k in (
            "id",
            "study",
            "title",
            "population",
            "outcome",
            "design",
            "conditions",
            "sample",
            "excerpt",
            "intervention",
            "comparator",
        )
        if doc.get(k) is not None
    )
    return content + (" registry enrollment" if doc["kind"] == "registration" else "")


def retrieve(question, strategy="hybrid", limit=5, snapshot=None):
    if not question.strip() or len(question) > 2000 or not 1 <= limit <= 10:
        raise ValueError("Supply a question (1–2000 characters) and a limit from 1 to 10")
    if strategy not in {"keyword", "concept", "hybrid"}:
        raise ValueError("Unknown retrieval strategy")
    supplied = snapshot is not None
    snapshot = load_corpus() if snapshot is None else snapshot
    docs = snapshot["documents"]
    if len(docs) > 12 or digest(docs) != snapshot["version"]:
        raise ValueError("Invalid discovery snapshot")
    texts = [searchable(d) for d in docs]
    vectors = [Counter(words(t)) for t in texts]
    lengths = [sum(v.values()) for v in vectors]
    mean_len = sum(lengths) / len(docs) if docs else 1
    q = set(words(question))
    cq = concepts(question)
    keyword, semantic = [], []
    for idx, (vec, n, text) in enumerate(zip(vectors, lengths, texts)):
        bm25 = 0.0
        for term in sorted(q.intersection(vec)):
            df = sum(term in v for v in vectors)
            idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
            tf = vec[term]
            bm25 += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * n / mean_len))
        cd = concepts(text)
        cosine = len(cq & cd) / math.sqrt(len(cq) * len(cd)) if cq and cd else 0
        if bm25:
            keyword.append((idx, bm25))
        if cosine:
            semantic.append((idx, cosine))
    scores = Counter()
    lanes = {"keyword": [keyword], "concept": [semantic], "hybrid": [keyword, semantic]}[strategy]
    for lane in lanes:
        # Equal scores retain equal contributions, irrespective of corpus order.
        previous_score = None
        for i, (idx, score) in enumerate(sorted(lane, key=lambda item: -item[1]), 1):
            if score != previous_score:
                rank = i
            scores[idx] += 1 / (10 + rank)
            previous_score = score
    matches = sorted(scores, key=lambda i: (-scores[i], docs[i]["id"]))[:limit]
    return {
        "question": question,
        "strategy": strategy,
        "limit": limit,
        "version": snapshot["version"],
        "retrieved_at": snapshot["retrieved"],
        "snapshot": snapshot if supplied else None,
        "documents": [docs[i] for i in matches],
    }


def extract(doc):
    if doc["kind"] == "registration":
        return {"measure": "registered enrollment", "value": int(doc["excerpt"])}
    values = re.search(r"(0\.\d+).*?95%.*?(0\.\d+)(?: to |-)([01]\.\d+)", doc["excerpt"])
    if values is None:
        raise ValueError(f"Missing effect estimate in {doc['id']}")
    estimate, lower, upper = map(float, values.groups())
    if not 0 < lower <= estimate <= upper:
        raise ValueError("Invalid confidence interval")
    return {"measure": "hazard ratio", "value": estimate, "lower": lower, "upper": upper}


def make_claim(doc):
    if doc.get("origin") == "discovery":
        return new_claim(doc)
    quantities = extract(doc)
    if doc["kind"] == "registration":
        statement = (
            f"{doc['study']} lists {quantities['value']} participants in the full registry record."
        )
    else:
        statement = (
            f"{doc['study']} reported a primary-outcome hazard ratio of {quantities['value']:.2f} "
            f"(95% CI {quantities['lower']:.2f}–{quantities['upper']:.2f}) for intensive versus standard targeting."
        )
    return {
        "id": f"{doc['id']}:primary",
        "document_id": doc["id"],
        "section": doc["section"],
        "passage": doc["excerpt"],
        "text": statement,
        "quantities": quantities,
        "population": doc.get("population"),
        "outcome": doc.get("outcome"),
    }


def verify_claim(claim, documents, *, schema=2):
    source = next((d for d in documents if d["id"] == claim.get("document_id")), None)
    if source is None:
        return {"verified": False, "errors": ["Document missing from retrieved sources"]}
    expected = make_claim(source)
    if schema == 1 and source.get("origin") == "discovery":
        quantity = expected["quantities"]
        if quantity["measure"] == "registered enrollment":
            expected["text"] = f"The registry enrollment field reports {quantity['value']} participants."
        elif quantity["value"] is not None:
            from .discovery import EFFECT

            value = EFFECT.search(expected["passage"])[2]
            suffix = f" {quantity['unit']}" if quantity.get("unit") else ""
            expected["text"] = f"The abstract reports {quantity['measure']} {value}{suffix}."
    errors = [f"Mismatch in {k}" for k in expected if digest(claim.get(k)) != digest(expected[k])]
    if set(claim) != set(expected):
        errors.append("Unexpected or missing claim fields")
    return {"verified": not errors, "errors": errors}


def comparisons(documents, focus):
    if any(d.get("origin") == "discovery" for d in documents):
        notes = []
        if any(d["kind"] == "registration" for d in documents):
            notes.append(
                {
                    "dimension": "design",
                    "text": "Registry endpoints describe the planned measurements. Enrollment includes both estimated and actual counts depending on the record.",
                }
            )
        if any(d["kind"] == "publication" for d in documents):
            notes.append(
                {
                    "dimension": "uncertainty",
                    "text": "Inspect reported estimates in context. Numeric and narrative evidence have different interpretation limits.",
                }
            )
        if len({d["outcome"] for d in documents if d.get("outcome")}) > 1:
            notes.append(
                {
                    "dimension": "outcome",
                    "text": "The registered primary outcomes differ across these studies.",
                }
            )
        return sorted(notes, key=lambda n: n["dimension"] != focus)
    pubs = [d for d in documents if d["kind"] == "publication"]
    notes = []
    if len({p["population"] for p in pubs}) > 1:
        notes.append(
            (
                "population",
                "Eligibility differs across these reports. Inspect diabetes status and age before comparing groups.",
            )
        )
    if len({p["outcome"] for p in pubs}) > 1:
        notes.append(
            (
                "outcome",
                "The primary composite includes different cardiovascular events across reports. A pooled estimate requires endpoint harmonization.",
            )
        )
    if len({p["registry"] for p in pubs}) < len(pubs):
        notes.append(
            (
                "design",
                "The SPRINT age subgroup overlaps the parent trial. Counting both as independent would duplicate participants.",
            )
        )
    intervals = [extract(p) for p in pubs]
    if any(x["lower"] <= 1 <= x["upper"] for x in intervals) and any(
        x["upper"] < 1 for x in intervals
    ):
        notes.append(
            (
                "uncertainty",
                "One or more intervals include 1 and others exclude it. This difference alone cannot establish that effects differ between populations.",
            )
        )
    if any(d["id"] == "NCT00000620" for d in documents):
        notes.append(
            (
                "design",
                "ACCORD's registry enrollment includes participants outside the blood pressure comparison.",
            )
        )
    if any(d.get("publication_notices") for d in pubs):
        notes.append(
            (
                "design",
                "A linked publication notice is present. Review its source before reusing findings.",
            )
        )
    notes.sort(key=lambda pair: pair[0] != focus)
    return [{"dimension": k, "text": v} for k, v in notes]


def uncovered_terms(question, documents):
    # This lexical coverage warning is deliberately conservative. Related records
    # can be valid citations even when the question asks about an absent endpoint.
    ignored = {
        "long",
        "term",
        "reported",
        "main",
        "their",
        "they",
        "reports",
        "describe",
        "primary",
        "treatment",
        "control",
        "intensive",
        "standard",
        "were",
        "can",
        "are",
        "has",
        "differences",
        "effects",
        "effect",
        "specific",
        "specified",
        "relevant",
        "findings",
        "populations",
        "outcomes",
        "trials",
        "compare",
        "comparison",
        "please",
        "across",
        "evidence",
        "information",
        "explain",
        "results",
        "published",
        "registration",
        "many",
        "hazard",
        "ratios",
        "numbers",
        "rates",
        "analyses",
        "arm",
        "arms",
        "risk",
        "find",
        "related",
    }

    def norm(term):
        return term.rstrip("s") if len(term) > 4 else term

    document_text = " ".join(searchable(d) for d in documents)
    found = {norm(t) for t in words(document_text)}
    covered_aliases = {
        norm(t) for c in concepts(document_text) for alias in CONCEPTS[c] for t in words(alias)
    }
    return sorted(
        {
            t
            for t in words(question)
            if len(t) > 2
            and not t.isnumeric()
            and t not in ignored
            and norm(t) not in found | covered_aliases
        }
    )


def synthesize(retrieved, claims, focus="population"):
    documents = retrieved["documents"]
    gaps = uncovered_terms(retrieved["question"], documents)
    source_errors = (retrieved.get("snapshot") or {}).get("source_errors", {})
    rows = [
        {
            k: doc.get(k)
            for k in (
                "id",
                "study",
                "population",
                "sample",
                "intervention",
                "comparator",
                "outcome",
                "follow_up",
                "design",
                "kind",
                "section",
            )
        }
        for doc in documents
    ]
    return {
        "type": "research",
        "schema": 2,
        "question": retrieved["question"],
        "corpus_version": retrieved["version"],
        "source_retrieved_at": retrieved["retrieved_at"],
        "strategy": retrieved["strategy"],
        "limit": retrieved["limit"],
        "focus": focus,
        "documents": documents,
        "claims": claims,
        "studies": rows,
        "comparison": comparisons(documents, focus),
        "finding": (
            "insufficient_evidence" if not claims else
            "partial_evidence" if gaps or source_errors else "source_evidence"
        ),
        "uncovered_question_terms": gaps,
        "limitations": [
            "This frozen collection covers three published analyses from two trial registrations.",
            "Curated study characteristics and abstract excerpts cannot establish comprehensive evidence coverage.",
        ],
        "reviews": [],
        **(
            {
                "source_snapshot": retrieved["snapshot"],
                "limitations": [
                    "Discovery includes bounded first-page public results and explicitly reusable abstracts.",
                    *[
                        f"{source} retrieval incomplete ({reason})."
                        for source, reason in source_errors.items()
                    ],
                    "Unreported or unparsed characteristics remain missing. Registry outcomes describe intended measurements.",
                ],
            }
            if retrieved.get("snapshot") is not None
            else {}
        ),
    }


def verify_artifact(artifact, reference=None, expected_request=None):
    try:
        return _verify_artifact(artifact, reference, expected_request)
    except (AttributeError, IndexError, KeyError, StopIteration, TypeError, ValueError) as error:
        return {"verified": False, "errors": [f"Invalid research artifact: {error}"], "artifact": artifact}


def _verify_artifact(artifact, reference, expected_request):
    if artifact.get("source_snapshot") != reference:
        return {
            "verified": False,
            "errors": ["Document snapshot differs from the pinned retrieval operation"],
            "artifact": artifact,
        }
    snapshot = load_corpus() if reference is None else reference
    source_map = {d["id"]: d for d in snapshot["documents"]}
    docs = artifact["documents"]
    errors = []
    schema = artifact["schema"]
    if type(schema) is not int or schema not in {1, 2}:
        errors.append("Unsupported research artifact version")
    if expected_request is not None:
        if schema != 2:
            errors.append("Unexpected research artifact version for this workflow")
        for key in ("question", "limit", "strategy", "focus"):
            if artifact.get(key) != expected_request[key]:
                errors.append(f"Artifact {key} differs from the requested workflow")
        if ("simulation" in artifact) != (expected_request["simulation"] is not None):
            errors.append("Dossier differs from the requested simulation design")
        if artifact.get("reviews") or "reviewed_studies" in artifact:
            errors.append("An unreviewed workflow output contains human annotations")
    if artifact["corpus_version"] != snapshot["version"] or any(
        source_map.get(d["id"]) != d for d in docs
    ):
        errors.append("Source snapshot does not match pinned record")
    ids = [d["id"] for d in docs]
    if len(set(ids)) != len(ids) or [c["document_id"] for c in artifact["claims"]] != ids:
        errors.append("Claim coverage does not match retrieved evidence")
    ranked = retrieve(artifact["question"], artifact["strategy"], artifact["limit"], reference)
    if [d["id"] for d in ranked["documents"]] != ids:
        errors.append(
            "Retrieved records differ from an independent query against the pinned corpus"
        )
    if not errors:
        for claim in artifact["claims"]:
            errors.extend(verify_claim(claim, docs, schema=schema)["errors"])
        expected = synthesize(
            {
                "question": artifact["question"],
                "strategy": artifact["strategy"],
                "documents": docs,
                "snapshot": reference,
                "limit": artifact["limit"],
                "version": snapshot["version"],
                "retrieved_at": snapshot["retrieved"],
            },
            artifact["claims"],
            artifact["focus"],
        )
        if schema == 1:
            expected["schema"] = 1
            expected["finding"] = "source_evidence" if artifact["claims"] else "insufficient_evidence"
            if reference:
                expected["limitations"] = [
                    line.replace(" retrieval incomplete (", " unavailable during retrieval (")
                    for line in expected["limitations"]
                ]
        if set(artifact) - set(expected) - {"simulation", "reviewed_studies"}:
            errors.append("Unrecognized research artifact fields")
        for key in (
            "type",
            "schema",
            "studies",
            "comparison",
            "finding",
            "limitations",
            "source_retrieved_at",
            "uncovered_question_terms",
        ):
            if artifact.get(key) != expected[key]:
                errors.append(f"Derived {key} differs from source-backed reconstruction")
        for entry in artifact["reviews"]:
            stamp = datetime.fromisoformat(entry["at"])
            if stamp.utcoffset() is None:
                errors.append("Review timestamp must include its timezone")
            _record_review(
                expected, entry["claim_id"], entry["note"], entry["decision"], entry["reviewer"],
                entry.get("replacement"), entry.get("field"), entry["at"],
            )
        if (
            artifact["reviews"] != expected["reviews"]
            or artifact.get("reviewed_studies") != expected.get("reviewed_studies")
        ):
            errors.append("Review history and corrected fields are inconsistent")
    if "simulation" in artifact:
        from .statistics import verify_simulation

        design = expected_request["simulation"] if expected_request else None
        errors.extend(verify_simulation(artifact["simulation"], design)["errors"])
    return {"verified": not errors, "errors": errors, "artifact": artifact}


def research(question, strategy="hybrid", limit=5):
    result = retrieve(question, strategy, limit)
    return synthesize(result, [make_claim(d) for d in result["documents"]])


def review(artifact, claim_id, note, decision, reviewer, replacement=None, field=None):
    result = deepcopy(artifact)
    _record_review(result, claim_id, note, decision, reviewer, replacement, field, datetime.now(UTC).isoformat())
    return result


def _record_review(result, claim_id, note, decision, reviewer, replacement, field, timestamp):
    if result.get("type") != "research" or claim_id not in {c["id"] for c in result["claims"]}:
        raise ValueError("Unknown research claim")
    if (
        decision not in {"accept", "reject", "correct"}
        or not note.strip()
        or len(note) > 2000
        or not reviewer
    ):
        raise ValueError("A valid decision, reviewer and 1–2000 character note are required")
    if decision == "correct" and (
        not replacement or not replacement.strip() or len(replacement) > 2000
    ):
        raise ValueError("A correction requires 1–2000 characters of replacement text")
    if decision != "correct" and replacement is not None:
        raise ValueError("Replacement applies to corrections only")
    entry = {
        "revision": len(result["reviews"]) + 1,
        "claim_id": claim_id,
        "reviewer": reviewer,
        "decision": decision,
        "note": note.strip(),
        "replacement": replacement.strip() if replacement else None,
        "at": timestamp,
        "source_claim_sha256": digest(next(c for c in result["claims"] if c["id"] == claim_id)),
    }
    if field is not None:
        if decision != "correct" or field not in {
            "population",
            "sample",
            "outcome",
            "intervention",
            "comparator",
            "follow_up",
            "design",
        }:
            raise ValueError("A study-field edit requires a correction and a supported field")
        value = replacement.strip()
        if field == "sample":
            if not re.fullmatch(r"0|[1-9][0-9]{0,8}", value):
                raise ValueError(
                    "Corrected enrollment must be a nonnegative integer of up to nine digits"
                )
            value = int(value)
        document_id = next(c["document_id"] for c in result["claims"] if c["id"] == claim_id)
        if "reviewed_studies" not in result:
            result["reviewed_studies"] = deepcopy(result["studies"])
        row = next(r for r in result["reviewed_studies"] if r["id"] == document_id)
        entry.update(field=field, document_id=document_id, previous=row.get(field), corrected=value)
        row[field] = value
    result["reviews"].append(entry)
