"""Worker subprocess used to kill a process between an external commit and its checkpoint."""

import os
import sys

import psycopg
from pydantic import BaseModel

from p8.runtime import Plan, Registry, Runtime, Step, Tool


class Value(BaseModel):
    value: int


class Verification(BaseModel):
    verified: bool


def registry(dsn, crash=False, reconcile=True):
    def dispatch(ctx, args):
        # A separate connection represents a remote controller's independent transaction.
        # It deliberately permits duplicate logical effects to make replay bugs observable.
        with psycopg.connect(dsn) as db:
            db.execute("INSERT INTO p8_test_receipt(operation_id,value) VALUES (%s,%s)",
                       (ctx.operation_id, args.value))
        if crash:
            os._exit(77)
        return args

    def receipt(ctx, args):
        with psycopg.connect(dsn) as db:
            rows = db.execute("SELECT value FROM p8_test_receipt WHERE operation_id=%s",
                              (ctx.operation_id,)).fetchall()
        return Value(value=rows[0][0]) if len(rows) == 1 else None

    result = Registry()
    result.register(Tool("send", Value, Value, dispatch, "dispatch", effect="external",
                         reconcile=receipt if reconcile else None))
    result.register(Tool("verify", Value, Verification, lambda ctx, args: Verification(verified=args.value==42),
                         "verify", effect="pure"))
    return result


def plan():
    return Plan((Step("send", "send", {"value":42}), Step("check", "verify",
                 {"value":{"$ref":"send.value"}}, ("send",))), "verify")


if __name__ == "__main__":
    dsn = os.environ["P8_TEST_DATABASE_URL"]
    Runtime(dsn, registry(dsn, crash=True), lease_seconds=1).work_once("doomed", workspace=sys.argv[1])
