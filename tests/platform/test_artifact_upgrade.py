import hashlib
import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from p8 import science
from p8.service import bootstrap
from p8.service.api import api
from p8.service.artifacts import Artifacts
from p8.service.auth import Principal


def test_upgrade_keeps_valid_snapshots_and_isolates_unverified_review_history(monkeypatch, tmp_path):
    dsn = os.getenv("P8_TEST_DSN")
    if not dsn:
        pytest.skip("P8_TEST_DSN required")
    schema = "p8_lineage_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        engine = None
        try:
            monkeypatch.setenv("P8_DSN", make_conninfo(dsn, options="-csearch_path=" + schema))
            monkeypatch.setenv("P8_MODEL_BACKEND", "lexical")
            engine = bootstrap.runtime()
            original = bootstrap.migrate
            with monkeypatch.context() as patch:
                patch.setattr(bootstrap, "migrate", lambda db, app, lock, versions: original(db, app, lock, versions[:2]))
                bootstrap.initialize(engine)
            plan = science.build_plan("research", "Compare SPRINT and ACCORD.", {}, "deterministic")
            ids = [engine.submit("w", "Compare SPRINT and ACCORD.", plan, {s.tool for s in plan.steps}) for _ in range(2)]
            while engine.work_once("artifact-upgrade-test", workspace="w"):
                pass
            clean, stale = ids
            with engine.connect() as db:
                for task_id in ids:
                    db.execute("INSERT INTO p8_review(task_id,revision,subject,artifact) VALUES (%s,1,'reader',%s)",
                               (task_id, Jsonb({"old": task_id})))
                    db.execute("INSERT INTO p8_export(task_id,revision,sha256,size_bytes) VALUES (%s,1,'legacy',0)",
                               (task_id,))
                # In v0.1.1 a failed verifier could publish revision 1 before a successful replan.
                db.execute("UPDATE p8_review SET created_at=now()-interval '1 day' WHERE task_id=%s", (stale,))
                db.execute("UPDATE p8_export SET created_at=now()-interval '1 day' WHERE task_id=%s", (stale,))
                # A later revision inheriting that earlier review is also unbound.
                db.execute("INSERT INTO p8_review(task_id,revision,subject,artifact) VALUES (%s,2,'reader',%s)",
                           (stale, Jsonb({"old": stale})))
            principal = Principal("w", "reviewer", frozenset({"review"}))
            auth = {"Authorization": "Bearer reviewer"}
            with TestClient(api(engine, {hashlib.sha256(b"reviewer").hexdigest(): principal}, Artifacts(tmp_path))) as client:
                assert client.get("/api/tasks/" + clean, headers=auth).json()["artifact"] == {"old": clean}
                for _ in range(2):
                    assert client.get("/api/tasks/" + clean + "/export", headers=auth).status_code == 200
                with engine.connect() as db:
                    repairs = db.execute("SELECT id FROM p8_event WHERE task_id=%s AND kind='export_manifest_repaired'",
                                         (clean,)).fetchall()
                    assert len(repairs) == 1
                path = "/api/tasks/" + stale
                current = client.get(path, headers=auth).json()
                assert current["revision"] == 0 and current["artifact"]["claims"]
                review = {"revision": 0, "decision": "accept", "claim_id": current["artifact"]["claims"][0]["id"],
                          "note": "Checked after the successful verification."}
                assert client.post(path + "/reviews", headers=auth, json=review).json()["revision"] == 1
                exported = client.get(path + "/export", headers=auth)
                assert exported.status_code == 200
                with engine.connect() as db:
                    rows = db.execute("SELECT source_operation_id,sha256 FROM p8_export WHERE task_id=%s "
                                      "ORDER BY source_operation_id NULLS FIRST", (stale,)).fetchall()
                    assert [r["source_operation_id"] for r in rows] == [None, current["source_operation_id"]]
                    assert rows[1]["sha256"] == hashlib.sha256(exported.content).hexdigest()
        finally:
            if engine is not None:
                engine.close()
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
