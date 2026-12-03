import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field

import httpx

from .contracts import Decision, Selection, messages


class InferenceUnavailable(RuntimeError):
    """Model service could not return an admissible choice."""


def lexical_rank(request: Decision) -> int:
    """Local TF-IDF cosine ranker fit to the capability descriptions in this menu."""
    def terms(text):
        return Counter(re.findall(r"[a-z0-9]+", text.lower()))
    documents = [terms(c.description + " " + c.key.replace("_", " ")) for c in request.choices]
    query = terms(request.objective + " " + request.context)
    idf = {term: 1 + math.log((1 + len(documents))/(1 + sum(term in d for d in documents)))
           for term in set().union(*documents)}
    def score(document):
        product = sum(n * query[t] * idf[t]**2 for t, n in document.items())
        length = math.sqrt(sum((n * idf[t])**2 for t, n in document.items()))
        return product / max(length, 1)
    return max(range(len(documents)), key=lambda i: score(documents[i]))


@dataclass(frozen=True)
class Gateway:
    backend: str
    endpoint: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    timeout: float = 25.0

    @classmethod
    def configured(cls):
        return cls(os.getenv("P8_MODEL_BACKEND", "lexical"), os.getenv("P8_MODEL_URL", "").rstrip("/"),
                   os.getenv("P8_MODEL_ID", ""), os.getenv("P8_MODEL_KEY", ""))

    def choose(self, request: Decision) -> Selection:
        start = time.perf_counter()
        backend = self.backend
        if backend == "routed":
            backend = "lexical" if request.role in {"retrieval", "retrieval_planner"} and not request.context else "transformers"
        inputs = outputs = None
        if backend == "lexical":
            index = lexical_rank(request)
            model = "menu-tfidf-v1"
        elif backend in {"transformers", "chat"}:
            headers = {"Authorization": "Bearer " + self.api_key} if self.api_key else {}
            if not self.endpoint or not self.model:
                raise InferenceUnavailable("Model deployment is unconfigured")
            try:
                with httpx.Client(timeout=self.timeout, trust_env=False, follow_redirects=False) as client:
                    if backend == "transformers":
                        response = client.post(self.endpoint + "/choose", json=request.model_dump(), headers=headers)
                        response.raise_for_status()
                        reply = response.json()
                        index = reply["index"]
                        if reply["model"] != self.model:
                            raise ValueError("Unexpected model identity")
                        inputs, outputs = reply["input_tokens"], 1
                    else:
                        response = client.post(self.endpoint + "/v1/chat/completions", headers=headers, json={
                            "model": self.model, "messages": messages(request), "temperature": 0, "max_tokens": 4,
                        })
                        response.raise_for_status()
                        reply = response.json()
                        letter = reply["choices"][0]["message"]["content"].strip()
                        if not re.fullmatch(r"[A-L]", letter):
                            raise ValueError("Model did not return one offered label")
                        index = ord(letter) - 65
                        usage = reply.get("usage") or {}
                        inputs, outputs = usage.get("prompt_tokens"), usage.get("completion_tokens")
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as error:
                raise InferenceUnavailable("Model service failed: " + type(error).__name__) from None
            if type(index) is not int or not 0 <= index < len(request.choices):
                raise InferenceUnavailable("Model selected an unavailable option")
            model = self.model
        else:
            raise ValueError("Unknown configured model backend")
        return Selection(choice=request.choices[index].key, model=model, backend=backend,
                         input_tokens=inputs, output_tokens=outputs, latency_ms=(time.perf_counter()-start)*1000)
