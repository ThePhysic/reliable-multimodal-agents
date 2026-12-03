"""Generate a local demonstration identity and pass credentials to kubectl over stdin."""

import argparse
import base64
import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kubeconfig", required=True)
    parser.add_argument("--namespace", default="p8")
    parser.add_argument("--token-file", type=Path, default=Path(".work/token"))
    args = parser.parse_args()
    if args.token_file.exists():
        raise SystemExit("A local token file already exists. Reuse the existing secret and token.")
    admin, password, token = (secrets.token_urlsafe(32) for _ in range(3))
    users = [
        {
            "sha256": hashlib.sha256(token.encode()).hexdigest(),
            "workspace": "research-lab",
            "subject": "demonstration-researcher",
            "capabilities": ["research", "simulation", "inspection", "review"],
        }
    ]
    values = {
        "POSTGRES_PASSWORD": admin,
        "APP_PASSWORD": password,
        "P8_DSN": f"postgresql://p8_app:{password}@p8-db:5432/p8",
        "P8_IDENTITIES": json.dumps(users),
    }
    manifest = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "p8-credentials", "namespace": args.namespace},
        "data": {k: base64.b64encode(v.encode()).decode() for k, v in values.items()},
    }
    args.token_file.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(args.token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    command = ["kubectl", "--kubeconfig", args.kubeconfig, "create", "-f", "-"]
    result = subprocess.run(command, input=json.dumps(manifest), text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(
            "Secret creation unconfirmed. Inspect the namespace before retrying. The token is retained locally."
        )
    print("Created p8-credentials. Workspace login token stored in the designated local token file.")


if __name__ == "__main__":
    main()
