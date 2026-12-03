"""Consume P4's timestamped camera and estimated pose contract from a finalized recording."""

import argparse
import hashlib
import json
from pathlib import Path

from .environment import MAX_SENSOR_AGE_MS


def recorded_observation(run: Path, query_ns: int):
    from integrations.agent import observe
    from evaluation.data import image_path

    result = observe(run, query_ns)
    camera, pose, tracking = result["camera"], result["pose"], result["tracking"]
    usable = False
    image = None
    if camera and camera["rgb"]:
        captured = int(camera["capture_ns"])
        file = image_path(run / "observations", camera["rgb"])
        delivered = int(camera["delivery_ns"])
        image = {"relative_path": camera["rgb"], "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                 "capture_ns": captured, "delivery_ns": delivered, "frame_id": "camera_optical"}
        usable = (captured <= delivered <= query_ns and query_ns - captured <= MAX_SENSOR_AGE_MS * 10**6
                  and pose is not None and int(pose["capture_ns"]) == captured
                  and tracking is not None and int(tracking["capture_ns"]) == captured
                  and tracking["state"] in {"tracking", "relocalized"})
    return {"source": "P4 estimated camera/pose recording", "query_ns": query_ns, "image": image,
            "pose": pose, "tracking_state": tracking["state"] if tracking else None,
            "usable_observation": usable}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("query_ns", nargs="+", type=int)
    args = parser.parse_args()
    print(json.dumps([recorded_observation(args.recording, t) for t in args.query_ns], indent=2))
