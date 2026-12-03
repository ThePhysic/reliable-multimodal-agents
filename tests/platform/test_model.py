import httpx
import json
import pytest
from pydantic import ValidationError
from p8.model.contracts import Decision
from p8.model.gateway import Gateway, InferenceTimeout, InferenceUnavailable, InvalidModelResponse
from p8.runtime import LeaseLost


def peer(monkeypatch, payload, headers=None):
    real_client = httpx.Client
    content = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200, headers=headers, stream=httpx.ByteStream(content)))
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs))


def menu():
    return {
        "objective": "Search exact medical identifier NCT00000111",
        "choices": [
            {"key": "keyword", "description": "Search exact identifier"},
            {"key": "concept", "description": "Match clinical synonyms"},
            {"key": "hybrid", "description": "Combine rankings"},
        ],
    }


def test_routing_preserves_menu_and_records_identity():
    choice = Gateway("routed").choose(Decision(**menu()))
    assert (choice.backend, choice.choice) == ("lexical", "keyword")
    with pytest.raises(ValidationError):
        Decision(**{**menu(), "choices": [menu()["choices"][0]] * 2})


@pytest.mark.parametrize(
    "reply",
    [
        {"model": "wrong", "index": 0, "input_tokens": 12},
        {"model": "expected", "index": -1, "input_tokens": 12},
        {"model": "expected", "index": True, "input_tokens": 12},
        {"model": "expected", "index": 1, "input_tokens": False},
        {"model": "expected", "index": 1, "input_tokens": None},
        {"model": "expected", "index": 1, "input_tokens": "2"},
        {"model": "expected", "index": 1, "input_tokens": -1},
    ],
)
def test_untrusted_model_response_cannot_extend_menu(monkeypatch, reply):
    peer(monkeypatch, reply)
    with pytest.raises(InferenceUnavailable):
        Gateway("transformers", "http://local", "expected").choose(Decision(**menu()))


def test_chat_decision_is_bound_to_deployed_model(monkeypatch):
    reply = {"model": "different", "choices": [{"message": {"content": "A"}}]}
    peer(monkeypatch, reply)
    with pytest.raises(InferenceUnavailable):
        Gateway("chat", "http://local", "expected").choose(Decision(**menu()))


def chat_reply():
    return {"model": "fixture", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": " B "}}], "usage": {"completion_tokens": 1}}


def test_completed_chat_receipt(monkeypatch):
    peer(monkeypatch, chat_reply())
    result = Gateway("chat", "http://local", "fixture").choose(Decision(**menu()))
    assert result.choice == "concept" and result.output_tokens == 1 and result.input_tokens is None


@pytest.mark.parametrize("change", ["truncated", "refusal", "tool_calls", "role", "ambiguous", "usage"])
def test_incomplete_or_ambiguous_chat_decisions_are_rejected(monkeypatch, change):
    reply = chat_reply()
    option = reply["choices"][0]
    if change == "truncated":
        option["finish_reason"] = "length"
    elif change == "ambiguous":
        reply["choices"].append(option.copy())
    elif change == "usage":
        reply["usage"] = []
    else:
        option["message"][change] = {"refusal": "declined", "tool_calls": [{}], "role": "user"}[change]
    peer(monkeypatch, reply)
    with pytest.raises(InvalidModelResponse):
        Gateway("chat", "http://local", "fixture").choose(Decision(**menu()))


@pytest.mark.parametrize("payload,headers", [(b" " * 65537, {}), (b"unused", {"Content-Encoding": "gzip"})])
def test_model_receipt_has_a_bounded_wire_representation(monkeypatch, payload, headers):
    peer(monkeypatch, payload, headers)
    with pytest.raises(InvalidModelResponse):
        Gateway("transformers", "http://local", "fixture").choose(Decision(**menu()))


def test_model_does_not_submit_after_task_deadline(monkeypatch):
    peer(monkeypatch, chat_reply())
    with pytest.raises(InferenceTimeout):
        Gateway("chat", "http://local", "fixture").choose(Decision(**menu()), timeout=0)


def test_model_admission_rechecks_workflow_authority_before_retry(monkeypatch):
    calls = []
    def busy(request):
        calls.append(request.url.path)
        return httpx.Response(429)
    def canceled():
        raise LeaseLost("canceled")
    real_client = httpx.Client
    transport = httpx.MockTransport(busy)
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs))
    monkeypatch.setattr("p8.model.gateway.time.sleep", lambda delay: None)
    with pytest.raises(LeaseLost):
        Gateway("chat", "http://local", "fixture").choose(Decision(**menu()), check_active=canceled)
    assert calls == ["/v1/chat/completions"]
