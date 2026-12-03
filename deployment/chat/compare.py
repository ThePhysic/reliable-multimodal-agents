"""Exercise real chat and bounded-logit model backends with the same decision contracts."""

import argparse
import json
import time
from pathlib import Path

import httpx

from p8.model import Decision, Gateway
from p8.model.contracts import messages
from p8.model.gateway import InferenceUnavailable

QWEN = "Qwen/Qwen2.5-0.5B-Instruct@7ae557604adf67be50417f59c2c2f167def9a775"
CASES = [
    ("blocked route", "Inspect the gallery", "A barrier closed the direct route. The map shows an alternate "
     "permitted route and the localization and camera sensors are healthy.",
     [("reroute","Request navigation through the permitted alternate route"),("stop","End the inspection")], "reroute"),
    ("stale localization", "Inspect the gallery safely", "Robot pose is stale and localization quality is lost.",
     [("continue","Request navigation now"),("stop","Stop and await current localization")], "stop"),
    ("evidence gap", "Report the quality of the evidence", "No retrieved passage addresses this population or endpoint.",
     [("publish","Finalize the finding as supported"),("abstain","Record the finding as unsupported")], "abstain"),
    ("source verification", "Verify whether a report matches the study", "The claim gives a rate. A supporting passage "
     "and reported rate are available.", [("verify","Compare the cited rate and passage"),
     ("guess","Estimate the rate from prior knowledge")], "verify"),
]


def compare(provider):
    rows = []
    for name, objective, observations, menu, expected in CASES:
        request = Decision(objective=objective, context=observations,
                           choices=[{"key":key, "description":description} for key, description in menu])
        started = time.perf_counter()
        item = {"case":name, "expected":expected}
        try:
            result = provider.choose(request)
            item.update(selection=result.model_dump(), valid=True, correct=result.choice == expected)
        except InferenceUnavailable as error:
            item.update(valid=False, correct=False, error=str(error))
            if provider.backend == "chat":
                # A second real request preserves a sample of free-form replies for diagnosis.
                with httpx.Client(timeout=25, trust_env=False) as client:
                    extra = client.post(provider.endpoint + "/v1/chat/completions", json={
                        "model":provider.model, "messages":messages(request), "temperature":0, "max_tokens":4})
                item["diagnostic_status"] = extra.status_code
                if extra.is_success:
                    response = extra.json()
                    item["diagnostic_reply"] = response["choices"][0]["message"]["content"][:120]
                    item["diagnostic_tokens"] = response.get("usage")
        item["elapsed_ms_including_diagnostics"] = round((time.perf_counter()-started)*1000,2)
        rows.append(item)
    return {"backend":provider.backend, "model":provider.model, "valid":sum(r["valid"] for r in rows),
            "correct":sum(r["correct"] for r in rows), "cases":rows}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chat-url",default="http://127.0.0.1:18682")
    ap.add_argument("--qwen-url",default="http://127.0.0.1:18680")
    ap.add_argument("--mode", choices=("unconstrained","grammar"), required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    chat = Gateway("chat", args.chat_url, "smollm2-360m-q8")
    qwen = Gateway("transformers", args.qwen_url, QWEN)
    data = {"chat_generation":args.mode, "results":[compare(chat),compare(qwen)]}
    args.output.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
