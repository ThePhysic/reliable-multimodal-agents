from copy import deepcopy
import json
from pathlib import Path

import pytest

from p8.science.discovery import (
    discover,
    new_claim,
    normalize_article,
    normalize_registry,
    snapshot,
)
from p8.science.evidence import make_claim, retrieve, synthesize, verify_artifact


def test_previously_unlisted_real_sources_have_independent_checkpoint():
    source = snapshot("activity")
    assert source["source_errors"] == {}
    assert {d["kind"] for d in source["documents"]} == {"registration", "publication"}
    r = retrieve("Exercise hypertension trial NCT03957746", limit=8, snapshot=source)
    assert any(d["id"] == "NCT03957746" for d in r["documents"])
    a = synthesize(r, [make_claim(d) for d in r["documents"]])
    assert verify_artifact(a, source)["verified"]
    assert not verify_artifact(a)["verified"]
    changed = deepcopy(a)
    changed["source_snapshot"]["documents"][0]["sample"] = 0
    assert not verify_artifact(changed, source)["verified"]


def test_missing_registry_enrollment_stays_unknown():
    protocol = {
        "identificationModule": {"nctId": "NCT00000001", "briefTitle": "Example"},
        "statusModule": {
            "overallStatus": "RECRUITING",
            "lastUpdatePostDateStruct": {"date": "2020-01-01"},
        },
    }
    doc = normalize_registry({"protocolSection": protocol})
    assert doc["sample"] is None and doc["outcome"] is None
    assert new_claim(doc)["quantities"] == {"measure": "registration status", "value": None}
    assert doc["section"] == "protocolSection.statusModule.overallStatus"


def test_mixed_measures_license_and_publication_status():
    item = {
        "pmid": "1",
        "title": "Fixture",
        "abstractText": "<h4>Results</h4>Mean difference was −4.1 mm Hg for intervention versus control. <h4>Conclusion</h4>Additional work is necessary.",
        "license": "cc by",
    }
    doc = normalize_article(item)
    assert doc["sample"] is None
    assert new_claim(doc)["quantities"] == {
        "measure": "mean difference",
        "value": -4.1,
        "unit": "mm Hg",
    }
    assert normalize_article({**item, "license": "cc by-nc"}) is None
    assert normalize_article({**item, "pubTypeList": {"pubType": ["Retracted Publication"]}}) is None
    assert (
        normalize_article(
            {**item, "commentCorrectionList": {"commentCorrection": [{"type": "Retraction in"}]}}
        )
        is None
    )
    doc = normalize_article({**item, "abstractText": "Results are preliminary."})
    assert new_claim(doc)["quantities"]["value"] is None


def test_empty_valid_registry_search_abstains():
    from p8.science.sources import digest

    empty = {
        "retrieved": "2026-01-01T00:00:00+00:00",
        "version": digest([]),
        "documents": [],
        "source_errors": {},
    }
    r = retrieve("no match", snapshot=empty)
    a = synthesize(r, [])
    assert a["finding"] == "insufficient_evidence"
    assert verify_artifact(a, empty)["verified"]


@pytest.mark.parametrize(
    "source,kwargs",
    [
        ("live", {"topic": "unknown"}),
        ("live", {"keywords": "https://example.com"}),
        ("activity", {"keywords": "private text"}),
    ],
)
def test_invalid_clinical_queries_fail_before_egress(source, kwargs):
    with pytest.raises(ValueError):
        snapshot(source, **kwargs)


@pytest.mark.parametrize(
    "estimate, expected, unit",
    [
        ("1,234 kg", 1234.0, "kg"), ("−1.4e-3", -0.0014, None), (".3%", 0.3, "%"),
        ("1,2 kg", None, None), ("2 × 10³", None, None), ("2–5", None, None),
        ("1e500", None, None),
    ],
)
def test_named_estimate_does_not_turn_partial_tokens_into_point_estimates(estimate, expected, unit):
    passage = f"The design assumed a mean difference of {estimate}."
    doc = normalize_article({"pmid": "1", "title": "Example", "license": "cc by", "abstractText": passage})
    claim = new_claim(doc)
    assert claim["quantities"]["value"] == expected
    assert claim["quantities"].get("unit") == unit
    assert passage in claim["text"] and doc["section"] == "Abstract"


def test_partial_failure_can_retain_other_sources_and_preserves_unknown_fields(monkeypatch):
    valid = {"pmid": "1", "title": "Exercise", "license": "cc by", "abstractText": "The results were inconclusive."}
    malformed = {key: value for key, value in valid.items() if key != "title"}
    replies = iter([({"unexpected": []}, None), ({"resultList": {"result": [malformed, valid]}}, None)])
    monkeypatch.setattr("p8.science.discovery.bounded_search", lambda url: next(replies))
    pinned = discover("exercise_hypertension")
    assert set(pinned["source_errors"]) == {"Europe PMC", "ClinicalTrials.gov"}
    assert [doc["id"] for doc in pinned["documents"]] == ["PMID:1"]
    assert pinned["documents"][0]["section"] == "Abstract"
    matches = retrieve("Exercise dementia", snapshot=pinned)
    result = synthesize(matches, [make_claim(d) for d in matches["documents"]])
    assert result["finding"] == "partial_evidence"
    assert verify_artifact(result, pinned)["verified"]
    assert retrieve("None", snapshot=pinned)["documents"] == []


def test_schema1_pinned_discovery_reproduces_legacy_retrieval_and_extraction():
    # The reference dossier was produced by the actual 4a775c9 adapters using synthetic passages.
    dossier = json.loads(
        Path(__file__).with_name("schema1-discovery.json").read_text(encoding="utf8")
    )
    source = dossier["source_snapshot"]
    assert verify_artifact(dossier, source)["verified"]
    assert [c["quantities"]["value"] for c in dossier["claims"]] == [None, 1]
    assert [make_claim(d)["quantities"]["value"] for d in dossier["documents"]] == [0.5, 1234]
    assert retrieve(dossier["question"], "keyword", snapshot=source)["documents"] == []
    dossier["claims"][0] = make_claim(dossier["documents"][0])
    assert not verify_artifact(dossier, source)["verified"]
