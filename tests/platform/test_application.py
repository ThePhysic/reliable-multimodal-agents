import hashlib
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from p8.service.api import api
from p8.service.auth import Principal
from p8.service.artifacts import Artifacts
from p8.service.bootstrap import runtime


@pytest.fixture
def platform(tmp_path, monkeypatch):
    if not os.getenv("P8_TEST_DSN"):
        pytest.skip("P8_TEST_DSN required for PostgreSQL application integration")
    monkeypatch.setenv("P8_DSN", os.environ["P8_TEST_DSN"])
    monkeypatch.setenv("P8_MODEL_BACKEND", "lexical")
    engine = runtime()
    workspace = str(uuid4())
    permissions = frozenset({"research", "simulation", "inspection", "review"})
    members = {
        token: Principal(tenant, token, scopes)
        for token, tenant, scopes in [
            ("editor", workspace, permissions),
            ("viewer", workspace, frozenset()),
            ("other", str(uuid4()), permissions),
        ]
    }
    digests = {hashlib.sha256(t.encode()).hexdigest(): p for t, p in members.items()}
    with TestClient(api(engine, digests, Artifacts(tmp_path))) as client:
        yield client, engine, workspace


def headers(token):
    return {"Authorization": "Bearer " + token}


def test_study_review_replay_and_workspace_boundaries(platform):
    client, engine, ws = platform
    request = {
        "kind": "research",
        "objective": "Compare SPRINT and ACCORD blood pressure outcomes and populations.",
        "mode": "multi",
        "request_id": "same",
    }
    assert client.post("/api/tasks", json=request).status_code == 401
    assert client.post("/api/tasks", json=request, headers=headers("viewer")).status_code == 403
    created = client.post("/api/tasks", json=request, headers=headers("editor"))
    assert created.status_code == 202, created.text
    task_id = created.json()["task_id"]
    assert client.post("/api/tasks", json=request, headers=headers("editor")).json() == created.json()
    assert (
        client.post(
            "/api/tasks", json={**request, "mode": "single"}, headers=headers("editor")
        ).status_code
        == 409
    )
    path = "/api/tasks/" + task_id
    assert client.get(path, headers=headers("other")).status_code == 404
    assert client.get("/api/tasks", headers=headers("other")).json() == {"tasks": []}
    for _ in range(18):
        if not engine.work_once("test-worker", workspace=ws):
            break
    result = client.get(path, headers=headers("editor")).json()
    assert result["status"] == "completed", result["operations"]
    assert result["artifact"]["claims"]
    review = {
        "revision": 0,
        "claim_id": result["artifact"]["claims"][0]["id"],
        "decision": "reject",
        "note": "Retain the original record for independent adjudication.",
    }
    assert client.post(path + "/reviews", json=review, headers=headers("viewer")).status_code == 403
    revised = client.post(path + "/reviews", json=review, headers=headers("editor"))
    assert revised.status_code == 200, revised.text
    assert revised.json()["revision"] == 1
    assert client.post(path + "/reviews", json=review, headers=headers("editor")).status_code == 409
    exported = client.get(path + "/export", headers=headers("editor"))
    assert exported.json() == revised.json()["artifact"]
    assert exported.headers["etag"].strip('"') == hashlib.sha256(exported.content).hexdigest()
    assert client.get(path + "/export", headers=headers("other")).status_code == 404
    replay = client.get(path + "/replay", headers=headers("editor")).json()
    assert replay["operations"] == result["operations"]
    events = client.get(path + "/events", headers=headers("editor")).text
    assert "operation" in events
    ids = [int(line[4:]) for line in events.splitlines() if line.startswith("id: ")]
    resumed = client.get(path + "/events", headers={**headers("editor"), "Last-Event-ID": str(ids[-2])})
    assert [int(line[4:]) for line in resumed.text.splitlines() if line.startswith("id: ")] == ids[-1:]


def test_simulation_and_inspection(platform):
    client, engine, ws = platform
    bodies = [
        {
            "kind": "simulation",
            "objective": "Estimate hypothetical power",
            "parameters": {
                "outcome": "continuous",
                "seed": 17,
                "n_per_arm": 40,
                "alpha": 0.05,
                "dropout": 0.1,
                "replicates": 100,
                "baseline_mean": 0.0,
                "difference": 0.6,
                "standard_deviation": 1.0,
                "desired_power": 0.8,
            },
        },
        {"kind": "inspection", "objective": "Inspect the gallery for the red crate."},
    ]
    ids = []
    for body in bodies:
        res = client.post(
            "/api/tasks", json={**body, "mode": "deterministic"}, headers=headers("editor")
        )
        assert res.status_code == 202, res.text
        ids.append(res.json()["task_id"])
    for _ in range(24):
        if not engine.work_once("test-worker", workspace=ws):
            break
    for row in ids:
        result = client.get("/api/tasks/" + row, headers=headers("editor")).json()
        assert result["status"] == "completed", result["operations"]
        assert result["artifact"]
    rejection = client.post(
        "/api/tasks",
        json={
            "kind": "research",
            "objective": "Study",
            "parameters": {"tool": "embodied.navigate", "workspace": "elsewhere"},
        },
        headers=headers("editor"),
    )
    assert rejection.status_code == 422


def test_project_memory_has_workspace_source_and_expiration(platform):
    client, engine, ws = platform
    editor = headers("editor")
    created = client.post("/api/projects", headers=editor, json={"name": "Replication study"})
    assert created.status_code == 201, created.text
    pid = created.json()["project_id"]
    url = f"/api/projects/{pid}/memory"
    assert client.get(url, headers=headers("other")).status_code == 404
    task = {
        "kind": "research",
        "mode": "single",
        "objective": "Compare SPRINT and ACCORD.",
        "project_id": pid,
    }
    tid = client.post("/api/tasks", json=task, headers=editor).json()["task_id"]
    note = {
        "source_task_id": tid,
        "text": "Inspect whether the studies enrolled adults with diabetes.",
        "ttl_days": 3,
    }
    assert client.post(url, json=note, headers=editor).status_code == 422
    for _ in range(12):
        if not engine.work_once("project-test", workspace=ws):
            break
    item = client.post(url, json=note, headers=editor)
    assert item.status_code == 201, item.text
    note_id = item.json()["id"]
    assert (
        client.get("/api/tasks", params={"project_id": pid}, headers=editor).json()["tasks"][0][
            "task_id"
        ]
        == tid
    )

    def first_decision(request_id):
        row = client.post("/api/tasks", json={**task, "use_project_memory": True, "request_id": request_id}, headers=editor)
        assert row.status_code == 202, row.text
        plan = client.get("/api/tasks/" + row.json()["task_id"], headers=editor).json()["plan"]
        context = next(s for s in plan["steps"] if s["tool"] == "model.choose")["arguments"]["context"]
        return row.json()["task_id"], context

    original = first_decision("with-memory")
    assert note["text"] in original[1]
    with engine.connect() as db:
        db.execute("UPDATE p8_note SET expires_at=clock_timestamp() WHERE id=%s", (note_id,))
    assert first_decision("with-memory") == original
    assert first_decision("new-request")[1] == ""
    assert client.post("/api/tasks", json={**task, "request_id": "with-memory"}, headers=editor).status_code == 409
    assert client.delete(url + "/" + note_id, headers=editor).status_code == 200


def test_failed_inspection_keeps_diagnostics_out_of_the_verified_export(platform):
    client, engine, workspace = platform
    editor = headers("editor")
    submitted = client.post("/api/tasks", headers=editor, json={
        "kind": "inspection", "mode": "hybrid", "objective": "Inspect the library for the red crate.",
        "parameters": {"scenario": "camera_loss"},
    })
    assert submitted.status_code == 202, submitted.text
    task_id = submitted.json()["task_id"]
    for _ in range(16):
        if not engine.work_once("inspection-test", workspace=workspace):
            break
    path = "/api/tasks/" + task_id
    result = client.get(path, headers=editor).json()
    assert result["status"] == "failed"
    assert result["artifact"] is None
    assert result["diagnostic_artifact"]["unresolved"] == ["library"]
    assert client.get(path + "/export", headers=editor).status_code == 409
    row = engine.get(workspace, task_id)
    assert set(row["permissions"]) == {s["tool"] for s in row["plan"]["steps"]}


def test_export_repairs_damaged_cached_bytes(tmp_path):
    storage = Artifacts(tmp_path)
    artifact = {"result": "reviewed"}
    path, digest, size = storage.export("project", artifact)
    original = path.read_bytes()
    path.write_bytes(b"x" * size)
    assert storage.export("project", artifact) == (path, digest, size)
    assert path.read_bytes() == original
    assert hashlib.sha256(original).hexdigest() == digest


def test_project_and_note_cursors_stay_within_the_collection(platform):
    client, engine, workspace = platform
    editor = headers("editor")
    ids = [client.post("/api/projects", headers=editor, json={"name": name}).json()["project_id"]
           for name in ("First", "Second", "Third")]
    first = client.get("/api/projects?limit=2", headers=editor).json()
    assert [p["project_id"] for p in first["projects"]] == [ids[2], ids[1]]
    assert first["next_before"] == ids[1]
    page = client.get("/api/projects", headers=editor, params={"before": ids[1], "limit": 2}).json()
    assert [p["project_id"] for p in page["projects"]] == ids[:1]
    assert page["next_before"] is None
    assert client.get("/api/projects", headers=headers("other"), params={"before": ids[1]}).status_code == 404
    response = client.post("/api/tasks", headers=editor, json={
        "kind": "research", "mode": "deterministic", "objective": "Compare SPRINT and ACCORD.",
        "project_id": ids[0],
    })
    tid = response.json()["task_id"]
    assert client.get("/api/tasks", headers=editor, params={"project_id": ids[1], "before": tid}).status_code == 404
    for _ in range(12):
        if not engine.work_once("paging-test", workspace=workspace):
            break
    url = "/api/projects/" + ids[0] + "/memory"
    for note in ("Earlier", "Later"):
        assert client.post(url, headers=editor, json={"text": note, "source_task_id": tid}).status_code == 201
    page = client.get(url + "?limit=1", headers=editor).json()
    assert [n["text"] for n in page["records"]] == ["Later"]
    cursor = page["next_before"]
    rest = client.get(url, headers=editor, params={"before": cursor}).json()
    assert [n["text"] for n in rest["records"]] == ["Earlier"] and rest["next_before"] is None
    assert client.get("/api/projects/" + ids[1] + "/memory", headers=editor, params={"before": cursor}).status_code == 404


def test_pre_receipt_memory_task_matches_its_original_context(platform):
    from p8 import science
    from p8.service import projects

    client, engine, workspace = platform
    editor = headers("editor")
    pid = client.post("/api/projects", headers=editor, json={"name": "Legacy trial"}).json()["project_id"]
    request = {"kind": "research", "mode": "single", "objective": "Compare SPRINT and ACCORD.",
               "project_id": pid, "use_project_memory": True, "request_id": "older-client"}
    plan = science.build_plan("research", request["objective"], {}, "single")
    plan = projects.apply_memory(plan, [{"text": "Previously active note", "source_task_id": str(uuid4())}])
    scope = {tool.permission for name, tool in engine.registry.tools.items()
             if name.startswith("science.") or name == "model.choose"}
    original = engine.submit(workspace, request["objective"], plan, scope, request_id="older-client",
                             max_steps=64, application_context={"project_id": pid, "note_ids": [str(uuid4())]})
    result = client.post("/api/tasks", headers=editor, json=request)
    assert result.status_code == 202 and result.json()["task_id"] == original
    assert client.post("/api/tasks", headers=editor, json={**request, "objective": "Different trial"}).status_code == 409
