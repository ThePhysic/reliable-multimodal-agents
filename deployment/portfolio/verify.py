"""Verify pinned models and fixtures through the independent products' HTTP APIs."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
from urllib.request import Request, urlopen

import numpy as np


VIDEO_INPUT = ("work/frames/006c962db135d07ed528aeaea0a3aaa361d46ab339966e51f54416141da45b60/"
               "person18_walking_d4_0001_0080.npy")
VIDEO_SHA = "2dfe70584c4328e49d8a752bc7419a7ef8e100b534803bcd6d65464a60e7d646"
VIDEO_MODEL = "d4e5d6775ade8b26380c3777674c432524b3d3182f1e315920902aa3ae5619d0"
PCB_INPUT = "tests/fixtures/pcb-ind/5810_t_007.jpg"
PCB_SHA = "683c337a42c5c99d4b7c2d3de92343984eb8c2c95bb75743161988d5e4a73214"
PCB_MODEL = "9037234654bcc190f6f5dd8cda07e70a119ba19b139b2b99118f4d9f27d7e05e"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def call(url, binary=None, content_type=None):
    request = Request(url, data=binary, headers={"Content-Type":content_type} if content_type else {})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def iou(a, b):
    iw = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return iw*ih / ((a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - iw*ih)


def probe(args):
    video = args.application == "video"
    base = "http://127.0.0.1:" + str(args.port or (18781 if video else 18782))
    fixture = args.repository / (VIDEO_INPUT if video else PCB_INPUT)
    payload = fixture.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    require(digest == (VIDEO_SHA if video else PCB_SHA), "fixture differs from pinned input")
    ready = call(base+"/ready")
    require(ready["ready"] is True, "model is unavailable")
    extra = {}
    started = time.perf_counter()
    if video:
        require(ready["model_version"] == VIDEO_MODEL and ready["backend"] == "onnx", "wrong video release")
        frames = np.load(fixture, allow_pickle=False)
        require(frames.shape == (8,64,64,3) and frames.dtype == np.uint8, "invalid clip shape")
        result = call(base+"/predict", frames.tobytes(), "application/octet-stream")
        require(result["model_version"] == VIDEO_MODEL and result["runtime_id"] == ready["runtime_id"],
                "serving identity changed")
        require(math.isclose(sum(result["probabilities"]),1,abs_tol=1e-5), "invalid probability vector")
        extra["publisher_label"] = "walking"
        extra["label_match"] = result["label"] == "walking"
    else:
        require(ready["simulated"] is False and ready["backend"] == "trained", "trained service required")
        result = call(base+"/v1/predict", payload, "image/jpeg")
        require(result["artifact_digest"] == PCB_MODEL and result["simulated"] is False, "wrong PCB release")
        require(result["image"] == {"width":300,"height":300}, "ROI dimensions differ")
        truth = json.loads(fixture.with_name("fixture.json").read_text(encoding="utf-8"))
        label = truth["labels"][0]
        coordinates = ("x_min","y_min","x_max","y_max")
        matches = [iou([d["box"][k] for k in coordinates],truth["boxes"][0])
                   for d in result["detections"] if d["class_id"] == label]
        extra["best_annotated_class_iou"] = max(matches,default=0)
        extra["fixture_split"] = "training-set serving fixture"
    return {"application":args.application,"observed_at":datetime.now(timezone.utc).isoformat(),
            "fixture":fixture.name,"fixture_sha256":digest,"verified_model_identity":True,
            "ready":ready,"prediction":result,"roundtrip_and_check_ms":round((time.perf_counter()-started)*1000,3),
            **extra}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("application",choices=["video","pcb"])
    parser.add_argument("repository",type=Path)
    parser.add_argument("--port",type=int)
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    record = json.dumps(probe(args),indent=2,allow_nan=False)
    if args.output:
        args.output.write_text(record+"\n",encoding="utf-8")
    else:
        print(record)
