import os
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
import pytest
from p8.runtime.migrations import migrate
from p8.runtime.store import DDL, CONTEXT_MIGRATION


def test_upgrade_preserves_existing_work_and_rejects_future_schema():
    dsn = os.getenv("P8_TEST_DSN") or os.getenv("P8_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Isolated PostgreSQL required")
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        schema = sql.Identifier("migration_test_" + uuid4().hex)
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        db.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
        db.execute(DDL)
        db.execute("""INSERT INTO p8_task(task_id,workspace,objective,fingerprint,status,plan,permissions,max_steps,deadline)
                      VALUES ('old','workspace','old task','example','pending','{}','[]',2,now()+interval '1 hour')""")
        migrate(db, "runtime", 1007, (DDL, CONTEXT_MIGRATION))
        migrate(db, "runtime", 1007, (DDL, CONTEXT_MIGRATION))
        row = db.execute(
            "SELECT objective,application_context FROM p8_task WHERE task_id='old'"
        ).fetchone()
        assert row == {"objective": "old task", "application_context": {}}
        assert db.execute("SELECT count(*) AS n FROM p8_schema_history").fetchone()["n"] == 2
        with pytest.raises(RuntimeError, match="Unsupported schema history"):
            migrate(db, "runtime", 1007, (DDL,))
        db.rollback()
