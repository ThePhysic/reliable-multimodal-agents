"""Bounded public-source discovery; each task freezes the exact records it consumed."""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

from .sources import AbstractText, digest, get

SNAPSHOT = Path(__file__).with_name("data") / "activity.json"
TOPICS = {
    "exercise_hypertension": ("hypertension", "exercise", "exercise"),
    "sleep_activity": ("insomnia", "exercise", "exercise"),
    "fall_prevention": ("falls", "exercise", "exercise"),
}
NUMBER = r"[−-]?\d+(?:\.\d+)?"
EFFECT = re.compile(
    r"\b(hazard ratio|odds ratio|risk ratio|mean difference)\s*"
    rf"(?:was\s+|of\s+|[=:]\s*)?({NUMBER})(?:\s*(mm\s*Hg|kg|minutes))?\b",
    re.IGNORECASE,
)
LICENSES = {"cc by", "cc0", "cc by-sa", "cc-by", "cc-by-sa"}
FIELDS = (
    "NCTId,BriefTitle,EnrollmentCount,OverallStatus,LastUpdatePostDate,StartDate,Condition,"
    "StudyType,DesignAllocation,PrimaryOutcomeMeasure"
)


def visible(text):
    parser = AbstractText()
    parser.feed(text)
    return " ".join(" ".join(parser.parts).split())


def paragraph(text):
    """Take a short verbatim extract around a named estimate, otherwise a sentence."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    chosen = next((s for s in sentences if EFFECT.search(s)), sentences[0])
    found = EFFECT.search(chosen)
    start = max(0, found.start() - 50) if found else 0
    if start and " " in chosen[start:]:
        start += chosen[start:].index(" ") + 1
    return " ".join(chosen[start:].split()[:25])


def normalize_article(item):
    license_name = (item.get("license") or "").lower()
    pmid = item.get("pmid", "")
    if license_name not in LICENSES or not re.fullmatch(r"\d{1,10}", pmid):
        return None
    if any(
        re.search(r"retract|concern", c.get("type", ""), re.IGNORECASE)
        for c in item.get("commentCorrectionList", {}).get("commentCorrection", [])
    ):
        return None
    abstract = visible(item.get("abstractText", ""))
    if not abstract:
        return None
    # Restrict the snippet to the Results section when headings are provided.
    results = re.search(r"\bResults\b[:.]?\s+(.+?)(?=\s+Conclusions?\b|$)", abstract, re.IGNORECASE)
    chosen = paragraph(results.group(1) if results else abstract)
    notices = [
        {"type": c["type"], "pmid": c.get("id")}
        for c in item.get("commentCorrectionList", {}).get("commentCorrection", [])
        if re.search(r"erratum|correct", c.get("type", ""), re.IGNORECASE)
    ]
    return {
        "id": "PMID:" + pmid,
        "kind": "publication",
        "origin": "discovery",
        "study": item["title"],
        "title": item["title"],
        "authors": item.get("authorString", ""),
        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        "doi": item.get("doi"),
        "date": item.get("firstPublicationDate") or item.get("pubYear"),
        "section": "Abstract / Results" if results else "Abstract",
        "excerpt": chosen,
        "abstract_sha256": digest(abstract),
        "rights": license_name,
        "publication_notices": notices,
        "sample": None,
        "population": None,
        "outcome": None,
        "registry": None,
        "design": None,
        "intervention": None,
        "comparator": None,
        "follow_up": None,
    }


def normalize_registry(item):
    protocol = item["protocolSection"]
    ident = protocol["identificationModule"]
    nct = ident["nctId"]
    if not re.fullmatch(r"NCT\d{8}", nct):
        raise ValueError("Malformed study identifier in registry response")
    title = ident["briefTitle"]
    status = protocol["statusModule"]
    design = protocol.get("designModule", {})
    sample = design.get("enrollmentInfo", {}).get("count")
    outcomes = protocol.get("outcomesModule", {}).get("primaryOutcomes", [])
    primary = outcomes[0].get("measure") if outcomes else None
    if primary:
        primary = " ".join(primary.split()[:16])
    if sample is None:
        section = "protocolSection.statusModule.overallStatus"
        excerpt = status["overallStatus"]
    else:
        section = "protocolSection.designModule.enrollmentInfo.count"
        excerpt = str(sample)
    return {
        "id": nct,
        "kind": "registration",
        "origin": "discovery",
        "registry": nct,
        "study": title,
        "title": title,
        "url": f"https://clinicaltrials.gov/study/{nct}",
        "date": status["lastUpdatePostDateStruct"]["date"],
        "section": section,
        "excerpt": excerpt,
        "sample": sample,
        "status": status["overallStatus"],
        "conditions": protocol.get("conditionsModule", {}).get("conditions", []),
        "outcome": primary,
        "population": None,
        "design": design.get("studyType"),
        "intervention": None,
        "comparator": None,
        "follow_up": None,
        "raw_fields_sha256": digest(protocol),
        "rights": "Selected factual registry fields from ClinicalTrials.gov. https://clinicaltrials.gov/terms-conditions",
    }


def new_claim(doc):
    passage = doc["excerpt"]
    if doc["kind"] == "registration":
        if doc["sample"] is None:
            text, quantity = (
                f"The registry lists this study as {passage}.",
                {"measure": "registration status", "value": None},
            )
        else:
            text, quantity = (
                f"The registry enrollment field reports {int(passage)} participants.",
                {"measure": "registered enrollment", "value": int(passage)},
            )
    else:
        found = EFFECT.search(passage)
        if found:
            value = float(found[2].replace("−", "-"))
            unit = found[3]
            text = (
                f"The abstract reports {found[1].lower()} {found[2]}"
                + (f" {unit}" if unit else "")
                + "."
            )
            quantity = {"measure": found[1].lower(), "value": value, "unit": unit}
        else:
            text, quantity = (
                f"The {doc['section'].lower()} includes this passage: “{passage}”",
                {"measure": "source excerpt", "value": None},
            )
    return {
        "id": doc["id"] + ":primary",
        "document_id": doc["id"],
        "section": doc["section"],
        "passage": passage,
        "text": text,
        "quantities": quantity,
        "population": doc["population"],
        "outcome": doc["outcome"],
    }


def bounded_search(url):
    for attempt in range(2):
        try:
            return get(url), None
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504}:
                raise
            error = "HTTP " + str(exc.code)
        except (URLError, TimeoutError):
            error = "Connection or timeout"
        if attempt == 0:
            time.sleep(0.5)
    return {}, error


def discover(topic, keywords=""):
    if topic not in TOPICS or not re.fullmatch(r"[A-Za-z0-9 -]{0,80}", keywords):
        raise ValueError(
            "Select a supported topic and use up to 80 letters, digits, spaces or hyphens"
        )
    condition, intervention, concept = TOPICS[topic]
    # Only explicitly supplied public search terms leave the worker. Free-text
    # objectives, notes, credentials and other documents stay in their workspace.
    terms = {"query.cond": condition, "query.intr": intervention, "pageSize": 3, "fields": FIELDS}
    if keywords.strip():
        terms["query.term"] = keywords.strip()
    registry_url = "https://clinicaltrials.gov/api/v2/studies?" + urlencode(terms)
    reg, reg_error = bounded_search(registry_url)
    docs = [normalize_registry(r) for r in reg.get("studies", [])]
    q = f"TITLE:{condition} AND TITLE:{concept} AND OPEN_ACCESS:Y AND SRC:MED"
    if keywords.strip():
        q += ' AND TITLE_ABS:"' + keywords.strip() + '"'
    publication_url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urlencode(
        {"query": q, "resultType": "core", "format": "json", "pageSize": 4}
    )
    papers, pub_error = bounded_search(publication_url)
    errors = {k: v for k, v in (("ClinicalTrials.gov", reg_error), ("Europe PMC", pub_error)) if v}
    if len(errors) == 2:
        raise ValueError("Both public evidence sources were unavailable")
    for item in papers.get("resultList", {}).get("result", []):
        d = normalize_article(item)
        if d:
            docs.append(d)
    return {
        "version": digest(docs),
        "documents": docs,
        "retrieved": datetime.now(UTC).isoformat(),
        "origin": "public_discovery",
        "source_errors": errors,
        "topic": topic,
        "keywords": keywords.strip(),
        "requests": [registry_url, publication_url],
    }


def snapshot(source, topic="exercise_hypertension", keywords=""):
    if source == "live":
        return discover(topic, keywords)
    if source == "activity" and topic == "exercise_hypertension" and not keywords:
        stored = json.loads(SNAPSHOT.read_text(encoding="utf8"))
        if digest(stored["documents"]) != stored["version"]:
            raise ValueError("Activity corpus checksum mismatch")
        return stored
    raise ValueError("Offline activity collection has a fixed topic and no external search terms")


if __name__ == "__main__":
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--topic", choices=TOPICS, default="exercise_hypertension")
    cmd.add_argument("--keywords", default="")
    cmd.add_argument("--output", type=Path, required=True)
    args = cmd.parse_args()
    result = discover(args.topic, args.keywords)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(result["version"], len(result["documents"]))
