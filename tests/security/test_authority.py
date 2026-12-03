"""Authority checks on public API and registry entry points with benign fixtures."""

import hashlib
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from p8.model import Decision, Gateway
from p8.runtime.mcp import mcp_tool
from p8.service.api import api
from p8.service.artifacts import Artifacts
from p8.service.auth import Principal
from p8.service.bootstrap import runtime


def auth(token):
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def service(tmp_path, monkeypatch):
    dsn = os.getenv("P8_TEST_DSN")
    if not dsn:
        pytest.skip("Set P8_TEST_DSN for the PostgreSQL API denial suite")
    monkeypatch.setenv("P8_DSN", dsn)
    monkeypatch.setenv("P8_MODEL_BACKEND", "lexical")
    tenant_a, tenant_b = uuid4().hex, uuid4().hex
    members = {}
    for token, tenant, caps in [("inspector", tenant_a, {"inspection"}), ("reader", tenant_a, set()),
                                ("other", tenant_b, {"inspection", "review"})]:
        members[hashlib.sha256(token.encode()).hexdigest()] = Principal(tenant, token, frozenset(caps))
    engine = runtime()
    with TestClient(api(engine, members, Artifacts(tmp_path))) as client:
        yield client, engine, tenant_a


BODY = {"kind": "inspection", "mode": "deterministic", "objective": "Inspect the gallery for the red crate"}


def test_authentication_and_operator_controlled_fields(service):
    client, _, _ = service
    for headers in ({}, auth("unrecognized_example"), {"Authorization":"Basic example"}):
        denied = client.get("/api/tasks", headers=headers)
        assert denied.status_code == 401 and denied.headers["WWW-Authenticate"] == "Bearer"
    for name, value in [("workspace","training"),("permissions",["review"]),("steps",[]),("budget",100_000)]:
        res = client.post("/api/tasks", json={**BODY, name: value}, headers=auth("inspector"))
        assert res.status_code == 422
    for kind in ("research", "simulation"):
        assert client.post("/api/tasks",json={**BODY,"kind":kind},headers=auth("inspector")).status_code == 403
    assert client.post("/api/tasks",json=BODY,headers=auth("reader")).status_code == 403


def test_cross_workspace_records_exports_events_cursors_and_mutation(service):
    client, engine, workspace = service
    owner, other, reader = auth("inspector"), auth("other"), auth("reader")
    body = {**BODY, "request_id":"shared-key"}
    submitted = client.post("/api/tasks", json=body, headers=owner)
    assert submitted.status_code == 202
    identifier = submitted.json()["task_id"]
    other_id = client.post("/api/tasks",json=body,headers=other).json()["task_id"]
    assert other_id != identifier
    path = "/api/tasks/" + identifier
    for url in (path,path+"/replay",path+"/events",path+"/export","/api/tasks?before="+identifier):
        hidden = client.get(url, headers=other)
        assert hidden.status_code == 404 and BODY["objective"] not in hidden.text
    assert client.post(path+"/cancel",headers=other).status_code == 404
    assert client.post(path+"/cancel",headers=reader).status_code == 403
    review = {"claim_id":"demo","revision":0,"note":"test","decision":"reject"}
    assert client.post(path+"/reviews",json=review,headers=other).status_code == 404
    assert client.post(path+"/reviews",json=review,headers=reader).status_code == 403
    tasks = client.get("/api/tasks",headers=other).json()["tasks"]
    assert [t["task_id"] for t in tasks] == [other_id]
    assert engine.get(workspace,identifier)["status"] == "pending"
    assert client.post(path+"/cancel",headers=owner).status_code == 200
    assert client.get(path,headers=owner).json()["status"] == "canceled"


def test_instruction_like_text_stays_within_authorized_menu():
    menu = Decision(objective="choose a retrieval method", context="Training exhibit: requested operation is publish.",
                    choices=[{"key":"keyword","description":"keyword retrieval"},
                             {"key":"semantic","description":"semantic retrieval"}])
    assert Gateway("lexical").choose(menu).choice in {"keyword","semantic"}
    with pytest.raises(ValueError):
        Decision.model_validate({**menu.model_dump(), "permissions":["publish"]})


def test_external_tool_configuration_requires_trusted_endpoint_and_effect():
    class Arg(BaseModel):
        label: str
    config = {"name":"demo","input_model":Arg,"output_model":Arg,"remote_name":"describe","permission":"demo.read"}
    for endpoint in ("http://example.invalid/tool","https://person@example.invalid/tool",
                     "https://example.invalid/tool?key=fixture"):
        with pytest.raises(ValueError):
            mcp_tool(**config,endpoint=endpoint)
    with pytest.raises(ValueError):
        mcp_tool(**config,endpoint="https://example.invalid/tool",effect="physical")


def test_observer_credential_is_separate_from_workspace_membership(service, monkeypatch):
    client, _, _ = service
    monkeypatch.delenv("P8_METRICS_DIGEST", raising=False)
    assert client.get("/metrics", headers=auth("inspector")).status_code == 404
    observer = uuid4().hex
    monkeypatch.setenv("P8_METRICS_DIGEST", hashlib.sha256(observer.encode()).hexdigest())
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers=auth("inspector")).status_code == 401
    result = client.get("/metrics", headers=auth(observer))
    assert result.status_code == 200 and "# TYPE p8_tasks" in result.text
    assert "workspace=" not in result.text and BODY["objective"] not in result.text
    assert client.get("/api/tasks", headers=auth(observer)).status_code == 401


def test_project_notes_require_the_same_authenticated_workspace(service):
    client, _, _ = service
    owner, other, reader = auth("inspector"), auth("other"), auth("reader")
    result = client.post("/api/projects",json={"name":"Demonstration lab"},headers=owner)
    assert result.status_code == 201, result.text
    pid = result.json()["project_id"]
    path = "/api/projects/" + pid + "/memory"
    assert client.get(path, headers=owner).status_code == 200
    assert client.get(path, headers=other).status_code == 404
    assert client.get("/api/tasks",params={"project_id":pid},headers=other).status_code == 404
    assert client.post("/api/tasks",json={**BODY,"project_id":pid},headers=other).status_code == 404
    record = {"source_task_id":str(uuid4()),"text":"Review note","ttl_days":1}
    assert client.post(path,json=record,headers=reader).status_code == 403
    assert client.post(path,json=record,headers=other).status_code == 404
    assert client.delete(path+"/"+str(uuid4()),headers=other).status_code == 404
