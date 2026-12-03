"""Run the live browser case against an isolated schema on a local test PostgreSQL instance."""

from __future__ import annotations

import hashlib
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

import psycopg
import uvicorn
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from p8.service.api import api
from p8.service.auth import Principal
from p8.service.bootstrap import runtime


def main():
    root = Path(__file__).resolve().parents[2]
    pg = os.environ["P8_TEST_DSN"]
    if conninfo_to_dict(pg).get("host") not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError(
            "Use a loopback test database or run the Playwright deployed test directly"
        )
    schema = "p8_browser_" + uuid4().hex
    token = secrets.token_urlsafe(32)
    workspace = "browser-" + uuid4().hex
    with psycopg.connect(pg, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            os.environ["P8_DSN"] = make_conninfo(pg, options="-csearch_path=" + schema)
            os.environ["P8_STATIC"] = str(root / "frontend" / "dist")
            engine = runtime()
            with engine.connect() as session:
                if session.execute("SELECT current_schema() AS active").fetchone()["active"] != schema:
                    raise RuntimeError("Browser fixture failed to isolate its PostgreSQL schema")
            user = Principal(
                workspace,
                "browser-reviewer",
                frozenset({"research", "simulation", "review", "inspection"}),
            )
            principals = {hashlib.sha256(token.encode()).hexdigest(): user}
            service = uvicorn.Server(
                uvicorn.Config(api(engine=engine, principals=principals), log_level="warning")
            )
            stop = threading.Event()
            failures = []

            def work():
                try:
                    while not stop.is_set():
                        if not engine.work_once("browser-worker", workspace=workspace):
                            stop.wait(0.05)
                except Exception as exc:  # noqa: BLE001 - forward background worker failures to the test runner
                    failures.append(type(exc).__name__)

            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
                server = threading.Thread(
                    target=lambda: service.run(sockets=[listener]), daemon=True
                )
                server.start()
                worker = threading.Thread(target=work, daemon=True)
                try:
                    for _ in range(200):
                        if service.started:
                            break
                        if not server.is_alive():
                            raise RuntimeError("Local API stopped during startup")
                        time.sleep(0.05)
                    if not service.started:
                        raise RuntimeError("Local API startup timed out")
                    worker.start()
                    test = subprocess.run(
                        [
                            "node",
                            "node_modules/@playwright/test/cli.js",
                            "test",
                            "--grep",
                            "live scientific",
                        ],
                        cwd=root / "frontend",
                        env={
                            **os.environ,
                            "P8_BASE_URL": f"http://127.0.0.1:{port}",
                            "P8_BROWSER_TOKEN": token,
                        },
                        timeout=100,
                        check=False,
                    )
                    if test.returncode or failures:
                        raise RuntimeError(
                            f"Browser test returned {test.returncode}; worker errors {failures}"
                        )
                finally:
                    stop.set()
                    if worker.is_alive():
                        worker.join(10)
                    service.should_exit = True
                    server.join(10)
                    engine.close()
        finally:
            # Only the unique schema created by this invocation is removed.
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    main()
