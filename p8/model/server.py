"""Serve pinned open-weight causal LM inference with a bounded decision menu."""

import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter

from fastapi import FastAPI, HTTPException
from .contracts import Decision, messages

MODEL_ID = "Qwen/Qwen2.5-0.5B-Instruct"
REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
MODEL = MODEL_ID + "@" + REVISION


@asynccontextmanager
async def lifespan(app):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    source = os.getenv("P8_MODEL_PATH", MODEL_ID)
    # For an operator-mounted snapshot require the exact pinned files.
    if source != MODEL_ID:
        import hashlib
        import json

        root = Path(source)
        manifest = json.loads(Path(__file__).with_name("qwen-manifest.json").read_text())
        for name, digest in manifest.items():
            with (root / name).open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                    raise RuntimeError("Model file digest mismatch: " + name)
    app.state.tokenizer = AutoTokenizer.from_pretrained(
        source, revision=REVISION, trust_remote_code=False
    )
    app.state.model = (
        AutoModelForCausalLM.from_pretrained(
            source,
            revision=REVISION,
            trust_remote_code=False,
            use_safetensors=True,
            torch_dtype=torch.float16 if device == "cuda" else torch.float32,
        )
        .to(device)
        .eval()
    )
    app.state.device = device
    app.state.gate = threading.BoundedSemaphore(1)
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/ready")
def ready():
    return {"model": MODEL, "device": app.state.device}


@app.post("/choose")
def choose(request: Decision):
    import torch

    if not app.state.gate.acquire(blocking=False):
        raise HTTPException(429, "Inference concurrency exceeded")
    try:
        start = perf_counter()
        tokenizer = app.state.tokenizer
        prompt = tokenizer.apply_chat_template(
            messages(request), tokenize=False, add_generation_prompt=True
        )
        inputs = tokenizer(prompt, return_tensors="pt").to(app.state.device)
        count = inputs.input_ids.shape[1]
        if count > 4096:
            raise HTTPException(422, "Input exceeds deployment context budget")
        labels = [
            tokenizer.encode(chr(65 + i), add_special_tokens=False) for i in range(len(request.choices))
        ]
        if any(len(tokens) != 1 for tokens in labels):
            raise RuntimeError("Model tokenizer does not support option labels")
        with torch.inference_mode():
            logits = app.state.model(**inputs, use_cache=False).logits[0, -1]
            index = int(logits[[tokens[0] for tokens in labels]].argmax().item())
        return {
            "index": index,
            "model": MODEL,
            "input_tokens": count,
            "latency_ms": 1000 * (perf_counter() - start),
        }
    finally:
        app.state.gate.release()
