"""Small RGB8 camera, lossless evidence encoding, and a pixel-only perception baseline."""

import base64
import hashlib
import math
import struct
import zlib

from .environment import MAP, MAX_SENSOR_AGE_MS, PLACES, SCENES, TARGETS

WIDTH, HEIGHT = 104, 72


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def png(rgb):
    if len(rgb) != WIDTH * HEIGHT * 3:
        raise ValueError("Incomplete RGB8 exposure")
    scan = b"".join(b"\0" + rgb[i:i + WIDTH * 3] for i in range(0, len(rgb), WIDTH * 3))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(scan, 6)) + chunk(b"IEND", b""))


def decode_frame(frame):
    """Decode the simulator's canonical PNG; bound both serialized and inflated sizes."""
    encoded = frame["png_base64"]
    if not isinstance(encoded, str) or len(encoded) > 45000:
        raise ValueError("Camera payload exceeds its envelope")
    data = base64.b64decode(encoded, validate=True)
    if hashlib.sha256(data).hexdigest() != frame["sha256"] or data[:33] != png_header():
        raise ValueError("Invalid camera payload or header")
    size = int.from_bytes(data[33:37], "big")
    if data[37:41] != b"IDAT" or len(data) != 57 + size or data[-12:] != chunk(b"IEND", b""):
        raise ValueError("Invalid image framing")
    compressed = data[41:41+size]
    if data[41+size:45+size] != struct.pack(">I", zlib.crc32(b"IDAT" + compressed)):
        raise ValueError("Image checksum mismatch")
    stride = WIDTH * 3 + 1
    d = zlib.decompressobj()
    raw = d.decompress(compressed, HEIGHT * stride + 1)
    if not d.eof or d.unused_data or len(raw) != HEIGHT * stride or any(raw[::stride]):
        raise ValueError("Invalid scanlines in simulated RGB8 stream")
    return b"".join(raw[i + 1:i + stride] for i in range(0, len(raw), stride))


def png_header():
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))


def render(scenario, place):
    """Pinhole room view with floor grid, back wall and a projected marker."""
    scene = SCENES[scenario]
    item = scene.objects[PLACES.index(place)] if place in PLACES else ""
    x0 = 36 + (scene.seed * 7 + int(MAP[place][0]) * 11) % 30
    y0 = 43 + scene.seed % 5
    image = bytearray()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if y >= 41:
                distance = 230 / (y - 39)
                world_x = (x - WIDTH / 2) * distance / 75
                grid = abs(distance - round(distance)) < .04 or abs(world_x - round(world_x)) < .04
                tone = 90 if grid else 130 + (y - 41) // 3
                color = (tone, tone - 6, tone - 12)
            elif x < 20 - abs(y - 26) // 3 or x > WIDTH - 20 + abs(y - 26) // 3:
                color = (137, 128, 116)
            else:
                tone = 180 + (x + y) // 18
                color = (tone, tone - 5, tone - 15)
            dx, dy = x - x0, y - y0
            if item == "red crate" and -9 <= dx <= 9 and -10 <= dy <= 6:
                tone = 142 if abs(dx) == 8 or abs(dy) in (5, 9) else 208
                color = (tone, 48, 33)
            elif item == "blue cylinder" and abs(dx) <= 7 and -10 <= dy <= 6:
                if -7 <= dy <= 3 or (dx / 7) ** 2 + ((dy + 7 if dy < 0 else dy - 3) / 3) ** 2 <= 1:
                    color = (36, 83, int(190 + 28 * math.cos(dx / 5)))
            image.extend(round(v * scene.light) for v in color)
    return bytes(image)


def capture(scenario, nav):
    state = nav["state"]
    place = state["position"]
    delivered = state["time_ms"] + 100
    observation = {"location": place, "requested": nav["destination"], "delivered_ms": delivered,
                   "capture_ms": None, "frame_id": "camera_optical", "map_xy": list(MAP[place]),
                   "sha256": None, "png_base64": None, "status": "unavailable"}
    if state["halted"] or nav["status"] != "arrived" or place != nav["destination"]:
        return observation
    faulty = SCENES[scenario].camera_fault == place
    if faulty and scenario == "camera_loss":
        return observation
    captured = delivered - (1000 if faulty else 40)
    data = png(render(scenario, place))
    observation.update(capture_ms=captured, sha256=hashlib.sha256(data).hexdigest(),
                       png_base64=base64.b64encode(data).decode("ascii"), status="available")
    return observation


def perceive(frame, target):
    if target not in TARGETS:
        raise ValueError("Unsupported visual target")
    when = frame["capture_ms"]
    if frame["status"] != "available" or when is None:
        return {"decision": "unknown", "reason": "missing_frame", "pixels": 0}
    if not 0 <= frame["delivered_ms"] - when <= MAX_SENSOR_AGE_MS:
        return {"decision": "unknown", "reason": "stale_frame", "pixels": 0}
    image = decode_frame(frame)
    if sum(image) / len(image) < 15:
        return {"decision": "unknown", "reason": "underexposure", "pixels": 0}
    hits = []
    for offset in range(0, len(image), 3):
        r, g, b = image[offset:offset + 3]
        red = r > max(g, b) * 2 and r > 55
        blue = b > r * 2 and b > g * 1.7 and b > 55
        if red if target == "red crate" else blue:
            index = offset // 3
            hits.append((index % WIDTH, index // WIDTH))
    if not hits:
        return {"decision": "absent", "reason": "no_matching_marker", "pixels": 0}
    xs, ys = zip(*hits)
    width, height = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    fill = len(hits) / (width * height)
    rectangular = target == "red crate" and .95 <= fill <= 1 and .9 <= width / height <= 1.3
    cylindrical = target == "blue cylinder" and .75 <= fill < .98 and .7 < width / height < 1.1
    valid = len(hits) >= 80 and (rectangular or cylindrical)
    return {"decision": "present" if valid else "unknown",
            "reason": "matching_geometry" if valid else "ambiguous_geometry", "pixels": len(hits)}
