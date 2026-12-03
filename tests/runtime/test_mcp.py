from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest

from p8.runtime import Context, InvalidPlan, Plan, Registry, Step, Tool
from p8.runtime.mcp import PROTOCOL, mcp_tool
from crash_worker import Value, Verification


@pytest.mark.parametrize("encoding", ["application/json","text/event-stream"])
def test_live_http_session_with_pinned_tool_and_scope(encoding):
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
            tool = mcp_tool("mcp.number",Value,Value,endpoint=f"http://127.0.0.1:{port}/mcp",
                            remote_name="read.number",permission="external.read",effect="read")
            reg = Registry()
            reg.register(tool)
            reg.register(Tool("verify",Value,Verification,lambda ctx,a:{"verified":True},"verify",effect="pure"))
            plan = Plan((Step("number",tool.name,{"value":42}),Step("check","verify",{"value":{"$ref":"number.value"}},
                         ("number",))), "verify")
            with pytest.raises(InvalidPlan):
                reg.validate(plan,{"verify"})
            assert not calls
            reg.validate(plan,{"external.read","verify"})
            ctx = Context("workspace","task","op","reader",lambda:None,
                          datetime.now(timezone.utc)+timedelta(seconds=10),1)
            assert tool.function(ctx,Value(value=42)) == {"value":42}
            assert calls == ["initialize","notifications/initialized","tools/call","delete"]
        finally:
            peer.shutdown()
            thread.join()
