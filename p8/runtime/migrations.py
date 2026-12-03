"""Ordered, transactional PostgreSQL schema upgrades for independent components."""


def migrate(connection, component, advisory_key, versions):
    connection.execute("SELECT pg_advisory_xact_lock(%s)", (advisory_key,))
    # All callers take the runtime lock during initial setup before the application lock.
    connection.execute("""
        CREATE TABLE IF NOT EXISTS p8_schema_history(
            component text NOT NULL, version integer NOT NULL CHECK(version > 0),
            applied_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY(component,version))
    """)
    rows = connection.execute(
        "SELECT version FROM p8_schema_history WHERE component=%s ORDER BY version", (component,)
    ).fetchall()
    applied = [r["version"] for r in rows]
    if applied != list(range(1, len(applied) + 1)) or len(applied) > len(versions):
        raise RuntimeError("Unsupported schema history for " + component)
    for index, sql in enumerate(versions[len(applied) :], start=len(applied) + 1):
        connection.execute(sql)
        connection.execute(
            "INSERT INTO p8_schema_history(component,version) VALUES(%s,%s)", (component, index)
        )
