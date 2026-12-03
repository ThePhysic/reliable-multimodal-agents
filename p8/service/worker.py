import logging
import os
import signal
import socket
import threading
from pathlib import Path
from uuid import uuid4
import psycopg
from .bootstrap import runtime, initialize


def main():
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    path = os.getenv("P8_WORKER_READY_FILE")
    readiness = Path(path) if path else None
    if readiness is not None:
        readiness.unlink(missing_ok=True)
    engine = runtime()
    initialize(engine)
    if readiness is not None:
        readiness.touch()
    worker = socket.gethostname() + "-" + str(uuid4())
    logging.info("Worker %s started", worker)
    ready = True
    try:
        while not stop.is_set():
            try:
                worked = engine.work_once(worker)
                if not ready and readiness is not None:
                    readiness.touch()
                ready = True
                if not worked:
                    stop.wait(float(os.getenv("P8_POLL_SECONDS", "0.3")))
            except psycopg.Error as error:
                if ready and readiness is not None:
                    readiness.unlink(missing_ok=True)
                ready = False
                logging.warning("Database temporarily unavailable (%s)", type(error).__name__)
                stop.wait(1)
    finally:
        if readiness is not None:
            readiness.unlink(missing_ok=True)
        engine.close()
    logging.info("Worker %s drained", worker)


if __name__ == "__main__":
    main()
