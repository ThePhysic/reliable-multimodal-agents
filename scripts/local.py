"""Start the loopback demo with an isolated journal and a stable local identity."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess


ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ROOT / ".work" / "compose-identity.json"


def credentials():
    IDENTITY.parent.mkdir(exist_ok=True)
    try:
        with open(os.open(IDENTITY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump({key: secrets.token_urlsafe(32) for key in ("admin", "password", "token")}, stream)
    except FileExistsError:
        pass
    return json.loads(IDENTITY.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "down", "logs", "token"))
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port between 1024 and 65535")
    identity = credentials()
    if args.action == "token":
        print(identity["token"])
        return
    principal = {
        "sha256": hashlib.sha256(identity["token"].encode()).hexdigest(),
        "workspace": "local-demo",
        "subject": "demo-reviewer",
        "capabilities": ["research", "simulation", "inspection", "review"],
    }
    commands = {"up": ["up", "--build", "--wait"], "down": ["down"], "logs": ["logs", "--tail", "100"]}
    subprocess.run(
        ["docker", "compose", "-f", str(ROOT / "deployment/local.compose.yaml"), *commands[args.action]],
        cwd=ROOT,
        env={
            **os.environ,
            "LOCAL_DB_PASSWORD": identity["password"],
            "LOCAL_DB_ADMIN_PASSWORD": identity["admin"],
            "LOCAL_IDENTITIES": json.dumps([principal]),
            "LOCAL_PORT": str(args.port),
        },
        check=True,
    )
    if args.action == "up":
        print(f"Workspace ready at http://127.0.0.1:{args.port}")
        print("Show the local workspace token with python scripts/local.py token")


if __name__ == "__main__":
    main()
