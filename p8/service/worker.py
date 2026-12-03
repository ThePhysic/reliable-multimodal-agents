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
    while not stop.is_set():
        try:
            if not engine.work_once(worker):
                stop.wait(float(os.getenv("P8_POLL_SECONDS", "0.3")))
        except psycopg.Error as error:
            logging.warning("Database temporarily unavailable (%s)", type(error).__name__)
            stop.wait(1)
    logging.info("Worker %s drained", worker)
    if readiness is not None:
        readiness.unlink(missing_ok=True)
    engine.close()


if __name__ == "__main__":
    main()
