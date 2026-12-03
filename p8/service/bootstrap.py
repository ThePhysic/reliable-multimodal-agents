import os
import logging
import time
from pathlib import Path
from psycopg import OperationalError
from p8.model import register_tools as register_model
from p8.runtime import Registry, Runtime
from p8.runtime.migrations import migrate


def runtime():
    from p8 import science, embodied

    registry = Registry()
    register_model(registry)
    science.register_tools(registry)
    embodied.register_tools(registry)
    if os.getenv("P8_RECOVERY_PROBE") == "1":
        from .probe import register

        register(registry)
    return Runtime(
        os.environ["P8_DSN"],
        registry,
        lease_seconds=int(os.getenv("P8_LEASE_SECONDS", "15")),
        parallelism=int(os.getenv("P8_PARALLELISM", "4")),
        pool_size=int(os.getenv("P8_POOL_SIZE", "8")),
    )


def initialize(engine):
    from .projects import DDL as projects_schema

    deadline = time.monotonic() + 90
    while True:
        try:
            engine.initialize()
            break
        except OperationalError as error:
            if time.monotonic() >= deadline:
                raise
            logging.warning("Waiting for PostgreSQL initialization (%s)", type(error).__name__)
            time.sleep(2)
    with engine.connect() as db:
        reviews_schema = """
            CREATE TABLE IF NOT EXISTS p8_review (
                task_id text NOT NULL REFERENCES p8_task(task_id) ON DELETE CASCADE,
                revision integer NOT NULL CHECK (revision>0), subject text NOT NULL,
                artifact jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                PRIMARY KEY (task_id, revision));
            CREATE TABLE IF NOT EXISTS p8_export (
                task_id text NOT NULL REFERENCES p8_task(task_id) ON DELETE CASCADE,
                revision integer NOT NULL, sha256 text NOT NULL, size_bytes bigint NOT NULL,
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(task_id,revision));
        """
        lineage_schema = Path(__file__).with_name("artifact_lineage.sql").read_text(encoding="utf-8")
        migrate(db, "applications", 703871244017, (reviews_schema, projects_schema, lineage_schema))
