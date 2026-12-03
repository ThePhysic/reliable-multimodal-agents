"""Create an independent observer credential without printing or storing the token locally."""

import argparse
import hashlib
import json
import secrets
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--kubeconfig", required=True)
parser.add_argument("--namespace", default="p8")
args = parser.parse_args()
token = secrets.token_urlsafe(32)
resource = {
    "apiVersion": "v1",
    "kind": "Secret",
    "metadata": {"name": "p8-monitor-auth", "namespace": args.namespace},
    "stringData": {"token": token, "digest": hashlib.sha256(token.encode()).hexdigest()},
}
result = subprocess.run(
    ["kubectl", "--kubeconfig", args.kubeconfig, "create", "-f", "-"],
    input=json.dumps(resource),
    capture_output=True,
    text=True,
)
if result.returncode:
    raise SystemExit(
        "Observer secret creation failed. Check the namespace or reuse the existing observer secret."
    )
print("Created p8-monitor-auth")
