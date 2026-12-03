from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Thread

import pytest

from p8.model.contracts import Decision
from p8.model.gateway import Gateway, InferenceUnavailable


def test_admission_retries_are_bounded_and_independent():
    first_rejection, unrelated_completed = Event(), Event()
    attempts = Counter()
    class Peer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            row = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            key = row["objective"]
            attempts[key] += 1
            status = 200
            if key == "blocked" and attempts[key] <= 2:
                status = 429 if attempts[key] == 1 else 503
                first_rejection.set()
            elif key == "blocked" and not unrelated_completed.wait(timeout=5):
                status = 500
            elif key == "invalid":
                status = 422
            elif key == "down":
                status = 503
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"index":0,"model":"peer","input_tokens":9}).encode())

    def prompt(name):
        return Decision(objective=name,choices=[{"key":"a","description":"One"},{"key":"b","description":"Two"}])

    with ThreadingHTTPServer(("127.0.0.1",0),Peer) as server:
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            gateway = Gateway("transformers",f"http://127.0.0.1:{server.server_port}","peer",timeout=8)
            with ThreadPoolExecutor(max_workers=2) as workers:
                blocked = workers.submit(gateway.choose,prompt("blocked"))
                assert first_rejection.wait(timeout=5)
                assert workers.submit(gateway.choose,prompt("unrelated")).result(timeout=5).choice == "a"
                unrelated_completed.set()
                assert blocked.result(timeout=5).choice == "a"
            for key, code in [("invalid",422),("down",503)]:
                with pytest.raises(InferenceUnavailable, match=f"HTTP {code}"):
                    gateway.choose(prompt(key))
            assert attempts == {"blocked":3,"unrelated":1,"invalid":1,"down":4}
        finally:
            server.shutdown()
            thread.join()
