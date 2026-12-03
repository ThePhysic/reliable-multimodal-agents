import hashlib
import json
import os
import tempfile
from pathlib import Path


class Artifacts:
    def __init__(self, root):
        self.root = Path(root)

    def export(self, workspace, artifact):
        """Immutable snapshots, isolated by the authenticated workspace."""
        payload = json.dumps(
            artifact, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode()
        digest = hashlib.sha256(payload).hexdigest()
        directory = self.root / hashlib.sha256(workspace.encode()).hexdigest()
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / (digest + ".json")
        try:
            with target.open("rb") as existing:
                if hashlib.file_digest(existing, "sha256").hexdigest() == digest:
                    return target, digest, len(payload)
        except FileNotFoundError:
            pass
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            try:
                temp.write(payload)
                temp.flush()
                os.fsync(temp.fileno())
            except BaseException:
                temp.close()
                Path(temp.name).unlink(missing_ok=True)
                raise
        try:
            os.replace(temp.name, target)
        finally:
            Path(temp.name).unlink(missing_ok=True)
        return target, digest, len(payload)
