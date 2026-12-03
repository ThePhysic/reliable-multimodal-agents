import httpx
import pytest
from pydantic import ValidationError
from p8.model.contracts import Decision
from p8.model.gateway import Gateway, InferenceUnavailable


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
    ],
)
def test_untrusted_model_response_cannot_extend_menu(monkeypatch, reply):
    response = httpx.Response(200, json=reply, request=httpx.Request("POST", "http://local/choose"))
    monkeypatch.setattr(httpx.Client, "post", lambda *args, **kwargs: response)
    with pytest.raises(InferenceUnavailable):
        Gateway("transformers", "http://local", "expected").choose(Decision(**menu()))
