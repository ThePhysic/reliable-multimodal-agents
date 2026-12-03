"""Optional zero-shot RGB interpretation with P3's pinned CLIP/TinyCLIP encoder."""

import os
from functools import lru_cache
from pathlib import Path

from .camera import HEIGHT, WIDTH, decode_frame
from .environment import MAX_SENSOR_AGE_MS, TARGETS

PROMPTS = ("a small red rectangular crate in an indoor room",
           "a small blue cylinder in an indoor room", "an empty indoor room with bare walls")


@lru_cache(maxsize=1)
def _encoder(directory):
    from p3.vision_models import Encoder
    path = Path(directory)
    if path.name not in {"3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268", "a2a8c6eaa2549ad66eb7c31b85022bf58273a26c"}:
        raise ValueError("Use a P3-verified CLIP or TinyCLIP revision")
    model = Encoder(path, "cpu")
    return model, model.text(list(PROMPTS))


def infer(frame, target):
    if target not in TARGETS:
        raise ValueError("Unknown visual target")
    if frame.get("status") != "available" or not frame.get("png_base64") or frame.get("capture_ms") is None:
        return {"decision": "unknown", "reason": "missing_frame", "pixels": 0}
    if not 0 <= frame["delivered_ms"] - frame["capture_ms"] <= MAX_SENSOR_AGE_MS:
        return {"decision": "unknown", "reason": "stale_frame", "pixels": 0}
    rgb = decode_frame(frame)
    if sum(rgb) / len(rgb) < 15:
        return {"decision": "unknown", "reason": "underexposure", "pixels": 0}
    import torch
    directory = os.environ.get("P8_P3_ENCODER")
    if not directory:
        raise ValueError("Set P8_P3_ENCODER to the locally installed P3 encoder snapshot")
    model, text = _encoder(directory)
    batch = torch.frombuffer(bytearray(rgb), dtype=torch.uint8).reshape(1, 1, HEIGHT, WIDTH, 3)
    with torch.inference_mode():
        features = model.frames(batch)
        scores = features[0, 0] @ text.T
    prediction = int(scores.argmax().item())
    labels = (*TARGETS, "empty room")
    return {"decision": "present" if labels[prediction] == target else "absent",
            "reason": f"P3 zero-shot RGB classification: {labels[prediction]}", "pixels": len(rgb) // 3}
