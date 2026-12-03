"""Exercise inter-process DDS navigation, optical evidence, pose, and outcome verification."""

import json
import os
import subprocess
import sys
import time

from p8.embodied.camera import perceive
from p8.embodied.environment import initial
from p8.embodied.ros_transport import exchange
from p8.embodied.verification import verify


def run():
    server = subprocess.Popen([sys.executable, "-m", "p8.embodied.ros_transport"])
    start = time.monotonic()
    try:
        args = {"scenario": "detour", "previous": initial(), "destination": "gallery"}
        blocked = exchange("navigate", args)
        nav = exchange("recover", {"scenario": "detour", "navigation": blocked, "decision": "reroute"})
        frame = exchange("observe", {"scenario": "detour", "navigation": nav})
        reading = perceive(frame, "red crate")
        verdict = verify({"locations": ["gallery"], "target": "red crate", "scenario": "detour"},
                         [{"navigation": nav, "observation": frame, "reading": reading}])
        if not verdict["verified"] or blocked["status"] != "blocked":
            raise RuntimeError("Transported inspection failed independent verification")
        return {"ros_distro": os.environ.get("ROS_DISTRO"), "elapsed_seconds": round(time.monotonic() - start, 3),
                "transport": "DDS across two processes", "first_attempt": blocked["status"],
                "route": nav["state"]["path"], "capture_ms": frame["capture_ms"],
                "image_sha256": frame["sha256"], "matched_pixels": reading["pixels"],
                "verified": verdict["verified"]}
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
