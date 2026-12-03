"""Generate and validate a staged plan with a configured chat-completions service."""

import hashlib
import json
import math
import time
from urllib.parse import urlsplit

import httpx

from p8.runtime import InvalidPlan
from .inspection import MAX_STEPS, PERMISSIONS, Mission, compile_proposal, distinct_keys


INSTRUCTIONS = (
    "You are an indoor inspection planner. Generate a JSON object with stages and verifier. "
    "Each stage is an array of operations that can run concurrently; successive stages are barriers. "
    "For EACH requested location navigate to it, optionally recover using another route, observe the room, "
    "then perceive the visual target. Execute these four operations in distinct ordered stages for a location. "
    "Movement follows the user's requested order. Capture the preceding room before moving onward. "
    "Use each operation at most once. Include recovery if an obstacle could block a direct route. "
    "Do not call the verifier as a stage. The verifier field names the independent verifier. "
    "Use only the authorized operation strings. Return a complete JSON plan."
)


def request_plan(gateway, mission, feedback, deadline):
    url = urlsplit(gateway.endpoint)
    if (gateway.backend != "chat" or not gateway.model or url.username or url.password or url.query or url.fragment
            or not url.hostname or (url.scheme != "https" and
            (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}))):
        raise ValueError("Use a configured HTTPS chat service or a local loopback chat endpoint")
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Planning deadline exceeded")
    payload = {"objective": mission.objective, "requested_waypoints": list(mission.locations),
               "authorized_operations": list(mission.vocabulary), "verifier": "embodied.verify"}
    if feedback:
        payload["previous_proposal_validation"] = feedback
        payload["retry_policy"] = "Propose a serial schedule. Use one operation per stage, visit each waypoint once, and end immediately after the final perception step."
    messages = [{"role": "system", "content": INSTRUCTIONS},
                {"role": "user", "content": json.dumps(payload)}]
    request = {"model": gateway.model, "messages": messages, "temperature": 0, "max_tokens": 350,
               "response_format": {"type": "json_schema", "json_schema": {
                   "name": "indoor_plan", "strict": True, "schema": mission.schema(serial=bool(feedback))}}}
    headers = {"Accept-Encoding": "identity"}
    if gateway.api_key:
        headers["Authorization"] = "Bearer " + gateway.api_key
    started = time.monotonic()
    data = bytearray()
    with httpx.Client(timeout=min(seconds, gateway.timeout), follow_redirects=False, trust_env=False) as client:
        with client.stream("POST", gateway.endpoint.rstrip("/") + "/v1/chat/completions",
                           json=request, headers=headers) as response:
            response.raise_for_status()
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Unexpected model response encoding")
            for chunk in response.iter_raw():
                if time.monotonic() >= deadline or len(chunk) + len(data) > 16384:
                    raise ValueError("Model response exceeded planning limits")
                data.extend(chunk)
    try:
        reply = json.loads(data, object_pairs_hook=distinct_keys)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid model response JSON") from exc
    if not isinstance(reply, dict) or reply.get("model") != gateway.model:
        raise ValueError("Planner model identity mismatch")
    choices = reply.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError("Expected one plan proposal")
    message = choices[0].get("message")
    if not isinstance(message, dict) or message.get("tool_calls") or message.get("refusal"):
        raise ValueError("Invalid planner message envelope")
    text = message.get("content")
    if not isinstance(text, str):
        raise ValueError("Expected textual JSON proposal")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise ValueError("Planner response contains invalid Unicode")
    usage = reply.get("usage", {})
    if usage is None:
        usage = {}
    if not isinstance(usage, dict) or any(type(usage[key]) is not int or not 0 <= usage[key] <= 1000000
                                          for key in ("prompt_tokens", "completion_tokens") if key in usage):
        raise ValueError("Invalid planner usage record")
    return text, {"model": gateway.model, "backend": gateway.backend,
                  "request_sha256": hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest(),
                  "finish_reason": str(choices[0].get("finish_reason", "unknown"))[:64],
                  "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                  "latency_ms": round(1000*(time.monotonic()-started), 2)}


def propose_and_submit(engine, workspace, gateway, mission, *, timeout=90, step_budget=MAX_STEPS,
                       attempts=2, proposer=request_plan):
    if not (type(timeout) is int and 1 <= timeout <= 120 and type(attempts) is int and 1 <= attempts <= 3
            and type(step_budget) is int and 5 <= step_budget <= MAX_STEPS):
        raise ValueError("Planning budgets outside operator limits")
    if Mission.parse(mission.objective, mission.scenario) != mission:
        raise InvalidPlan("Mission scope differs from the original objective")
    deadline = time.monotonic() + timeout
    audit = {"planner_version": 1, "objective": mission.objective, "scenario": mission.scenario,
             "step_budget": step_budget, "timeout_seconds": timeout, "attempt_budget": attempts, "proposals": []}
    previous_error = None
    for _ in range(attempts):
        if time.monotonic() >= deadline:
            break
        try:
            text, metadata = proposer(gateway, mission, previous_error, deadline)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, TimeoutError) as exc:
            audit["provider_failure"] = type(exc).__name__
            break
        entry = {**metadata, "raw": text[:2200], "truncated": len(text) > 2200,
                 "response_sha256": hashlib.sha256(text.encode()).hexdigest()}
        audit["proposals"].append(entry)
        try:
            if metadata["finish_reason"] != "stop":
                raise InvalidPlan("Generation ended before a complete response")
            plan = compile_proposal(mission, text, engine.registry, step_budget, serial=bool(previous_error))
        except InvalidPlan as exc:
            previous_error = str(exc)
            entry["rejection"] = previous_error
            continue
        remaining = math.floor(deadline - time.monotonic())
        if remaining < 1:
            break
        # Preserve the accepted response bytes and provenance in the same transaction as the executable plan.
        # Earlier attempts retain digests and validation reasons in the DB. CLI evidence retains their replies.
        provenance = {"planner": {"attempt_budget": attempts, "timeout_seconds": timeout, "step_budget":step_budget,
                      "accepted": {**metadata, "raw": text, "response_sha256":entry["response_sha256"]},
                      "prior": [{"response_sha256": a["response_sha256"], "rejection": a["rejection"]}
                                for a in audit["proposals"][:-1]]}}
        task = engine.submit(workspace, mission.objective, plan, PERMISSIONS, max_steps=step_budget,
                             timeout_seconds=remaining, application_context=provenance)
        audit.update(task_id=task, status="accepted", executable_plan=plan.to_dict())
        return audit
    audit["status"] = "rejected"
    if deadline - time.monotonic() < 1:
        audit["deadline_exhausted"] = True
    return audit
