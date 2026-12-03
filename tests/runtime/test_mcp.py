from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Thread
from uuid import uuid4

import pytest
from pydantic import BaseModel, Field

from p8.runtime import Context, InvalidPlan, Plan, Registry, Runtime, Step, Tool
from p8.runtime.mcp import PROTOCOL, mcp_tool
from crash_worker import Value, Verification


class AliasedValue(BaseModel):
    quantity: int = Field(alias="value")


@contextmanager
def live_peer(encoding):
    calls = []

    class Peer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = request["method"]
            calls.append(method)
            if method == "initialize":
                result = {"protocolVersion":PROTOCOL, "capabilities":{"tools":{}},
                          "serverInfo":{"name":"reference","version":"1"}}
            else:
                assert self.headers["MCP-Protocol-Version"] == PROTOCOL
                assert self.headers["Mcp-Session-Id"] == "test-session"
                if method == "notifications/initialized":
                    self.send_response(202)
                    self.end_headers()
                    return
                assert request["params"]["name"] == "read.number"
                result = {"structuredContent":{"value":request["params"]["arguments"]["value"]}}
            payload = json.dumps({"jsonrpc":"2.0","id":request["id"],"result":result}).encode()
            if encoding == "text/event-stream":
                payload = b"event: message\ndata: " + payload + b"\n\n"
            self.send_response(200)
            self.send_header("Content-Type",encoding)
            self.send_header("Mcp-Session-Id","test-session")
            self.end_headers()
            self.wfile.write(payload)

        def do_DELETE(self):
            calls.append("delete")
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1",0),Peer) as peer:
        thread = Thread(target=peer.serve_forever,daemon=True)
        thread.start()
        try:
            port = peer.server_address[1]
            tool = mcp_tool("mcp.number",AliasedValue,Value,endpoint=f"http://127.0.0.1:{port}/mcp",
                            remote_name="read.number",permission="external.read",effect="read")
            reg = Registry()
            reg.register(tool)
            reg.register(Tool("verify",Value,Verification,lambda ctx,a:{"verified":a.value==42},"verify",effect="pure"))
            plan = Plan((Step("number",tool.name,{"value":42}),Step("check","verify",{"value":{"$ref":"number.value"}},
                         ("number",))), "verify")
            yield reg,plan,tool,calls
        finally:
            peer.shutdown()
            thread.join()


@pytest.mark.parametrize("encoding", ["application/json","text/event-stream"])
def test_live_http_session_with_pinned_tool_and_scope(encoding):
    with live_peer(encoding) as (reg,plan,tool,calls):
        with pytest.raises(InvalidPlan):
            reg.validate(plan,{"verify"})
        assert not calls
        reg.validate(plan,{"external.read","verify"})
        ctx = Context("workspace","task","op","reader",lambda:None,
                      datetime.now(timezone.utc)+timedelta(seconds=10),1)
        assert tool.function(ctx,AliasedValue(value=42)) == {"value":42}
        assert calls == ["initialize","notifications/initialized","tools/call","delete"]


def test_postgres_verifies_and_replays_mcp():
    dsn = os.getenv("P8_TEST_DSN") or os.getenv("P8_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("P8_TEST_DSN enables the PostgreSQL integration suite")
    workspace = uuid4().hex
    with live_peer("text/event-stream") as (reg,plan,tool,calls):
        rt = Runtime(dsn,reg)
        rt.initialize()
        task = rt.submit(workspace,"read number from pinned MCP server and verify",plan,{"external.read","verify"})
        assert calls == []
        assert rt.work_once("mcp-read",workspace=workspace)
        assert rt.work_once("verifier",workspace=workspace)
        assert not rt.work_once("idle",workspace=workspace)
        assert calls == ["initialize","notifications/initialized","tools/call","delete"]
    # The service has stopped. Inspection requires neither an endpoint nor a registry.
    snapshot = Runtime(dsn,Registry()).replay(workspace,task)
    assert snapshot["status"] == "completed"
    assert [o["output"] for o in snapshot["operations"]] == [{"value":42},{"verified":True}]
