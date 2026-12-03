"""Verify or download the official pinned, CPU-quantized open-weight chat model."""

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen

REPOSITORY = "HuggingFaceTB/SmolLM2-360M-Instruct-GGUF"
REVISION = "593b5a2e04c8f3e4ee880263f93e0bd2901ad47f"
NAME = "smollm2-360m-instruct-q8_0.gguf"
DIGEST = "48ab3034d0dd401fbc721eb1df3217902fee7dab9078992d66431f09b7750201"
SIZE = 386404992
ROOT = Path(__file__).resolve().parents[2] / ".work" / "chat"


def valid(path):
    if not path.is_file() or path.stat().st_size != SIZE:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == DIGEST


def install(fetch):
    target = ROOT / NAME
    if valid(target):
        return target
    if not fetch:
        raise SystemExit("Weights missing or corrupt; use --download to fetch the pinned file")
    ROOT.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{NAME}"
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as tmp:
        partial = Path(tmp.name)
    try:
        with urlopen(url, timeout=60) as response, partial.open("wb") as out:
            received = 0
            while block := response.read(1024 * 1024):
                received += len(block)
                if received > SIZE:
                    raise ValueError("Download exceeded the manifest length")
                out.write(block)
        if not valid(partial):
            raise ValueError("Download failed pinned size or SHA-256 verification")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    print(install(parser.parse_args().download))
