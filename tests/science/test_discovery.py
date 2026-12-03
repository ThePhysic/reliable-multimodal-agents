from copy import deepcopy

import pytest

from p8.science.discovery import (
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
