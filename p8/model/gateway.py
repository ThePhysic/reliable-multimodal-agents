import json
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


class InferenceRateLimit(InferenceUnavailable):
    """The service rejected all bounded admission attempts."""


class InferenceTimeout(InferenceUnavailable):
    """The configured request deadline expired."""


class InferenceRejected(InferenceUnavailable):
    """The service rejected the request or its credentials."""


class InvalidModelResponse(InferenceUnavailable):
    """The response failed identity, schema or menu validation."""


def request_decision(client, url, payload, headers, deadline, check_active):
    for attempt in range(4):
        if attempt and check_active is not None:
            check_active()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise InferenceTimeout("Model decision deadline expired")
        with client.stream("POST", url, json=payload, headers=headers, timeout=remaining) as response:
            delay = 0.3 * 2**attempt
            if (response.status_code not in {429, 503} or attempt == 3
                    or time.monotonic() + delay >= deadline):
                response.raise_for_status()
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise InvalidModelResponse("Unexpected model response encoding")
                data = bytearray()
                for chunk in response.iter_raw():
                    if time.monotonic() >= deadline:
                        raise InferenceTimeout("Model decision deadline expired")
                    if len(data) + len(chunk) > 65536:
                        raise InvalidModelResponse("Model response exceeds the receipt size limit")
                    data.extend(chunk)
                if time.monotonic() >= deadline:
                    raise InferenceTimeout("Model decision deadline expired")
                return json.loads(data)
        time.sleep(delay)


def lexical_rank(request: Decision) -> int:
    """Local TF-IDF cosine ranker fit to the capability descriptions in this menu."""

    def terms(text):
        return Counter(re.findall(r"[a-z0-9]+", text.lower()))

    documents = [terms(c.description + " " + c.key.replace("_", " ")) for c in request.choices]
    query = terms(request.objective + " " + request.context)
    idf = {
        term: 1 + math.log((1 + len(documents)) / (1 + sum(term in d for d in documents)))
        for term in set().union(*documents)
    }

    def score(document):
        product = sum(n * query[t] * idf[t] ** 2 for t, n in document.items())
        length = math.sqrt(sum((n * idf[t]) ** 2 for t, n in document.items()))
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
        return cls(
            os.getenv("P8_MODEL_BACKEND", "lexical"),
            os.getenv("P8_MODEL_URL", "").rstrip("/"),
            os.getenv("P8_MODEL_ID", ""),
            os.getenv("P8_MODEL_KEY", ""),
        )

    def choose(self, request: Decision, *, timeout=None, check_active=None) -> Selection:
        start = time.perf_counter()
        budget = self.timeout if timeout is None else min(timeout, self.timeout)
        if not math.isfinite(budget) or budget <= 0:
            raise InferenceTimeout("Model decision requires a positive finite time budget")
        deadline = time.monotonic() + budget
        backend = self.backend
        if backend == "routed":
            retrieval_menu = {c.key for c in request.choices} == {"keyword", "concept", "hybrid"}
            exact_id = re.search(r"\b(?:PMID\s*\d+|NCT\d{8}|[A-Z]{3,})\b", request.objective)
            backend = (
                "lexical" if retrieval_menu and exact_id and not request.context else "transformers"
            )
        inputs = outputs = None
        if backend == "lexical":
            index = lexical_rank(request)
            model = "menu-tfidf-v1"
        elif backend in {"transformers", "chat"}:
            headers = {"Accept-Encoding": "identity"}
            if self.api_key:
                headers["Authorization"] = "Bearer " + self.api_key
            if not self.endpoint or not self.model:
                raise InferenceUnavailable("Model deployment is unconfigured")
            try:
                with httpx.Client(trust_env=False, follow_redirects=False) as client:
                    if backend == "transformers":
                        reply = request_decision(
                            client,
                            self.endpoint + "/choose",
                            request.model_dump(),
                            headers,
                            deadline,
                            check_active,
                        )
                        index = reply["index"]
                        if reply["model"] != self.model:
                            raise ValueError("Unexpected model identity")
                        inputs, outputs = reply["input_tokens"], 1
                    else:
                        reply = request_decision(
                            client,
                            self.endpoint + "/v1/chat/completions",
                            {
                                "model": self.model,
                                "messages": messages(request),
                                "temperature": 0,
                                "max_tokens": 4,
                            },
                            headers,
                            deadline,
                            check_active,
                        )
                        if reply.get("model") != self.model:
                            raise ValueError("Unexpected chat model identity")
                        choices = reply["choices"]
                        if not isinstance(choices, list) or len(choices) != 1:
                            raise ValueError("Expected one chat decision")
                        choice = choices[0]
                        message = choice["message"]
                        if (choice.get("finish_reason") != "stop" or message.get("role") != "assistant"
                                or message.get("refusal") or message.get("tool_calls") or message.get("function_call")):
                            raise ValueError("Chat response is not a completed decision")
                        letter = message["content"].strip()
                        if not re.fullmatch(r"[A-L]", letter):
                            raise ValueError("Model did not return one offered label")
                        index = ord(letter) - 65
                        usage = reply.get("usage")
                        if usage is None:
                            usage = {}
                        inputs, outputs = usage.get("prompt_tokens"), usage.get("completion_tokens")
                    if any(value is not None and (type(value) is not int or not 0 <= value <= 1_000_000)
                           for value in (inputs, outputs)) or (backend == "transformers" and inputs is None):
                        raise ValueError("Invalid model token counts")
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                failure = (
                    InferenceRateLimit
                    if status == 429
                    else InferenceRejected
                    if 400 <= status < 500
                    else InferenceUnavailable
                )
                raise failure(f"Model service returned HTTP {status}") from None
            except httpx.TimeoutException:
                raise InferenceTimeout("Model service timed out") from None
            except httpx.HTTPError as error:
                raise InferenceUnavailable("Model service failed: " + type(error).__name__) from None
            except (KeyError, IndexError, ValueError, TypeError, AttributeError, RecursionError) as error:
                raise InvalidModelResponse("Invalid model response: " + type(error).__name__) from None
            if type(index) is not int or not 0 <= index < len(request.choices):
                raise InvalidModelResponse("Model selected an unavailable option")
            model = self.model
        else:
            raise ValueError("Unknown configured model backend")
        return Selection(
            choice=request.choices[index].key,
            model=model,
            backend=backend,
            input_tokens=inputs,
            output_tokens=outputs,
            latency_ms=(time.perf_counter() - start) * 1000,
        )
