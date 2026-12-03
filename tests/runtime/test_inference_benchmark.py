import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace

from benchmarks.inference.admission import CASES, MODEL, run


def test_streamed_benchmark_observes_successes_and_admission_retries():
    attempts = []

    class Peer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            assert self.path == "/ready"
            self.reply(200, {"model": MODEL, "device": "cpu"})

        def do_POST(self):
            assert self.path == "/choose"
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            attempts.append(request["objective"])
            if len(attempts) == 1:
                self.reply(429, {})
            else:
                self.reply(200, {"model": MODEL, "index": 0, "input_tokens": 8, "latency_ms": 2.25})

        def reply(self, status, value):
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for part in (body[:1], body[1:]):
                self.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Peer) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = run(SimpleNamespace(endpoint=f"http://127.0.0.1:{server.server_port}",
                                         repeats=1, gpu=False))
        finally:
            server.shutdown()
            thread.join()
    warmup = result["warmups_excluded"]
    assert [a["status"] for a in warmup[0]["attempts"]] == [429, 200]
    for group in result["summary"].values():
        assert group["http_attempts"] == group["model_calls"] == group["n"] == len(CASES)
        assert group["server"] == {"p50_ms": 2.25, "p95_ms": 2.25}
    measured = sum(g["http_attempts"] for g in result["summary"].values())
    assert measured + sum(len(row["attempts"]) for row in warmup) == len(attempts)
