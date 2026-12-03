import hashlib
import os
import secrets
from fastapi import HTTPException, Request


def metrics(engine, request: Request):
    digest = os.getenv("P8_METRICS_DIGEST", "")
    if not digest:
        raise HTTPException(404, "Observer unavailable")
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        hashlib.sha256(token.encode()).hexdigest(), digest
    ):
        raise HTTPException(401, "Observer credentials required")
    with engine.connect() as db:
        tasks = db.execute("SELECT status,count(*) AS n FROM p8_task GROUP BY status").fetchall()
        operations = db.execute(
            "SELECT status,sum(attempts) AS n FROM p8_operation GROUP BY status"
        ).fetchall()
        models = db.execute("""SELECT output->>'backend' AS backend,count(*) AS calls,
                sum((output->>'latency_ms')::float)/1000 AS seconds,
                sum(coalesce((output->>'input_tokens')::numeric,0)) AS tokens,
                count(*) FILTER (WHERE output->>'input_tokens' IS NULL
                                 AND output->>'backend' <> 'lexical') AS unmetered
                FROM p8_operation WHERE tool='model.choose' AND status='completed'
                GROUP BY output->>'backend'""").fetchall()
    result = [
        "# TYPE p8_tasks gauge",
        *(f'p8_tasks{{status="{r["status"]}"}} {r["n"]}' for r in tasks),
        "# TYPE p8_operation_attempts gauge",
        *(f'p8_operation_attempts{{status="{r["status"]}"}} {r["n"]}' for r in operations),
    ]
    for name, field in [
        ("p8_model_calls", "calls"),
        ("p8_model_input_tokens", "tokens"),
        ("p8_model_unmetered_calls", "unmetered"),
        ("p8_model_seconds", "seconds"),
    ]:
        result.append(f"# TYPE {name} gauge")
        for row in models:
            if row["backend"] in {"lexical", "transformers", "chat"}:
                result.append(f'{name}{{backend="{row["backend"]}"}} {row[field]}')
    return "\n".join(result) + "\n"
