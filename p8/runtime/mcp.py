"""Bind one operator-selected MCP tool to a local, versioned runtime contract."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from .contracts import Context, Tool


PROTOCOL = "2025-06-18"


class MCPError(RuntimeError):
    pass


def _consume(response, request_id, ctx):
    response.raise_for_status()
    kind = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if request_id is None:
        if response.status_code != 202:
            raise MCPError("notification was not accepted")
        return None
    if (kind not in {"application/json", "text/event-stream"}
            or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
        raise MCPError("unsupported response encoding")
    body = bytearray()
    total = 0
    data = []
    for chunk in response.iter_raw():
        total += len(chunk)
        if total > 1048576 or datetime.now(timezone.utc) >= ctx.deadline:
            raise MCPError("response budget exceeded")
        body.extend(chunk)
        if kind == "text/event-stream":
            while b"\n" in body:
                line, _, tail = body.partition(b"\n")
                body = bytearray(tail)
                line = line.rstrip(b"\r")
                if line.startswith(b"data:"):
                    data.append(bytes(line[5:]).lstrip(b" "))
                elif not line and data:
                    message = json.loads(b"\n".join(data))
                    data.clear()
                    if message.get("id") == request_id:
                        return _result(message, request_id)
    if kind == "text/event-stream":
        raise MCPError("stream ended before matching reply")
    return _result(json.loads(body), request_id)


def _result(value, request_id):
    if (not isinstance(value, dict) or value.get("jsonrpc") != "2.0" or value.get("id") != request_id
            or "error" in value or not isinstance(value.get("result"), dict)):
        raise MCPError("invalid JSON-RPC reply")
    return value["result"]


def mcp_tool(name, input_model, output_model, *, endpoint, remote_name, permission,
             effect="external", version="1", bearer=None):
    """Create a structured-output binding. Endpoint, credentials, and effect come from trusted config."""
    address = urlsplit(endpoint)
    if (address.scheme not in {"https","http"} or not address.hostname or address.username
            or address.password or address.fragment or address.query):
        raise ValueError("invalid MCP endpoint")
    if address.scheme == "http" and address.hostname not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("remote MCP endpoints require TLS")
    if effect not in {"read","pure","external"}:
        raise ValueError("MCP side effects require an external-operation recovery policy")

    def invoke(ctx: Context, args):
        headers = {"Accept": "application/json, text/event-stream", "Accept-Encoding": "identity"}
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        with httpx.Client(follow_redirects=False, trust_env=False) as client:
            def rpc(method, params=None, notify=False):
                ctx.check_active()
                left = (ctx.deadline - datetime.now(timezone.utc)).total_seconds()
                if left <= 0:
                    raise TimeoutError("MCP deadline reached")
                request_id = None if notify else uuid4().hex
                message = {"jsonrpc":"2.0", "method":method}
                if request_id is not None:
                    message["id"] = request_id
                if params is not None:
                    message["params"] = params
                with client.stream("POST", endpoint, json=message, headers=headers,
                                   timeout=min(left, 10)) as response:
                    if method == "initialize" and "mcp-session-id" in response.headers:
                        headers["Mcp-Session-Id"] = response.headers["mcp-session-id"]
                    return _consume(response, request_id, ctx)

            try:
                hello = rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                           "clientInfo":{"name":"p8-runtime","version":"1"}})
                if hello.get("protocolVersion") != PROTOCOL or "tools" not in hello.get("capabilities", {}):
                    raise MCPError("incompatible peer")
                headers["MCP-Protocol-Version"] = PROTOCOL
                rpc("notifications/initialized", notify=True)
                reply = rpc("tools/call", {"name": remote_name, "arguments": args.model_dump(mode="json", by_alias=True)})
                if reply.get("isError") or not isinstance(reply.get("structuredContent"), dict):
                    raise MCPError("tool failed or returned unstructured output")
                return reply["structuredContent"]
            finally:
                if "Mcp-Session-Id" in headers:
                    try:
                        with client.stream("DELETE", endpoint, headers=headers, timeout=2):
                            pass
                    except httpx.HTTPError:
                        pass

    return Tool(name, input_model, output_model, invoke, permission, effect, version)
