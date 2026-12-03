"""Freeze minimal primary-study evidence from Europe PMC MED and ClinicalTrials.gov v2."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CORPUS = Path(__file__).with_name("data") / "corpus.json"
# Curator-authored descriptions identify the population and endpoint to which each
# excerpt belongs. ClinicalTrials.gov enrollment describes the entire registration.
PAPERS = {
    "26551272": {
        "study": "SPRINT",
        "registry": "NCT01206062",
        "sample": 9361,
        "population": "Adults at elevated cardiovascular risk without diabetes",
        "outcome": "Composite cardiovascular events including heart failure",
        "design": "Randomized parallel-group trial",
        "follow_up": "3.26 years (median)",
        "excerpt": "hazard ratio with intensive treatment, 0.75; 95% confidence interval [CI], 0.64 to 0.89",
    },
    "20228401": {
        "study": "ACCORD BP",
        "registry": "NCT00000620",
        "sample": 4733,
        "population": "Adults with type 2 diabetes and elevated cardiovascular risk",
        "outcome": "Nonfatal myocardial infarction, nonfatal stroke or cardiovascular death",
        "design": "Randomized comparison within a factorial trial",
        "follow_up": "4.7 years (mean)",
        "excerpt": "hazard ratio with intensive therapy, 0.88; 95% confidence interval [CI], 0.73 to 1.06",
    },
    "27195814": {
        "study": "SPRINT age 75 and older",
        "registry": "NCT01206062",
        "sample": 2636,
        "population": "Adults aged 75 years and older without diabetes",
        "outcome": "Composite cardiovascular events including heart failure",
        "design": "Prespecified age subgroup of SPRINT",
        "follow_up": "3.14 years (median)",
        "excerpt": "hazard ratio [HR], 0.66 [95% CI, 0.51-0.85]",
    },
}


class AbstractText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def get(url):
    request = Request(url, headers={"User-Agent": "P8-scientific-workspace/1 (public metadata)"})
    with urlopen(request, timeout=30) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Source record exceeds 2 MB")
    return json.loads(raw)


def paper(pmid, config):
    query = urlencode(
        {"query": f"EXT_ID:{pmid} AND SRC:MED", "format": "json", "resultType": "core"}
    )
    record = get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + query)["resultList"][
        "result"
    ][0]
    if record["pmid"] != pmid:
        raise ValueError("Retrieved identifier does not match the request")
    parser = AbstractText()
    parser.feed(record["abstractText"])
    abstract = " ".join(" ".join(parser.parts).split())
    if config["excerpt"] not in abstract or not re.search(rf"\b{config['sample']}\b", abstract):
        raise ValueError(f"Evidence changed in PMID {pmid}. Inspect before updating the corpus.")
    flags = [
        {"type": item["type"], "pmid": item.get("id")}
        for item in record.get("commentCorrectionList", {}).get("commentCorrection", [])
        if re.search(r"erratum|retract|correct|concern", item["type"], re.IGNORECASE)
    ]
    if any("retract" in flag["type"].lower() for flag in flags):
        raise ValueError(f"Retraction link found for PMID {pmid}")
    return {
        **config,
        "id": f"PMID:{pmid}",
        "kind": "publication",
        "title": record["title"],
        "authors": record["authorString"],
        "date": record["firstPublicationDate"],
        "doi": record["doi"],
        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        "section": "Abstract / Results",
        "abstract_sha256": digest(abstract),
        "publication_notices": flags,
        "intervention": "Systolic target below 120 mm Hg",
        "comparator": "Systolic target below 140 mm Hg",
        "rights": "Bibliographic metadata, original factual annotations and a short evidence excerpt. Publisher retains rights.",
    }


def registry(nct, study):
    fields = "NCTId,BriefTitle,EnrollmentCount,OverallStatus,LastUpdatePostDate,StartDate,Condition"
    data = get(f"https://clinicaltrials.gov/api/v2/studies/{nct}?" + urlencode({"fields": fields}))[
        "protocolSection"
    ]
    ident, design, status = data["identificationModule"], data["designModule"], data["statusModule"]
    if ident["nctId"] != nct:
        raise ValueError("Registry returned an unexpected study")
    count = design["enrollmentInfo"]["count"]
    return {
        "id": nct,
        "study": study,
        "kind": "registration",
        "registry": nct,
        "title": ident["briefTitle"],
        "url": f"https://clinicaltrials.gov/study/{nct}",
        "date": status["lastUpdatePostDateStruct"]["date"],
        "start_date": status["startDateStruct"]["date"],
        "status": status["overallStatus"],
        "conditions": data["conditionsModule"]["conditions"],
        "sample": count,
        "excerpt": str(count),
        "section": "protocolSection.designModule.enrollmentInfo.count",
        "raw_fields_sha256": digest(data),
        "rights": "Selected factual registration fields from ClinicalTrials.gov. https://clinicaltrials.gov/terms-conditions",
    }


def refresh(destination):
    docs = [paper(key, cfg) for key, cfg in PAPERS.items()]
    docs += [registry("NCT01206062", "SPRINT"), registry("NCT00000620", "ACCORD")]
    snapshot = {"schema": 1, "retrieved": datetime.now(UTC).isoformat(), "documents": docs}
    snapshot["version"] = digest(docs)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=destination.parent, delete=False
    ) as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(f.name, destination)
    return snapshot["version"]


def load_corpus():
    data = json.loads(CORPUS.read_text(encoding="utf8"))
    if digest(data["documents"]) != data["version"]:
        raise ValueError("Corpus checksum mismatch")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    print(refresh(parser.parse_args().output))
