import hashlib
import json
import os
from dataclasses import dataclass

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi import Depends
from typing import Annotated


@dataclass(frozen=True)
class Principal:
    workspace: str
    subject: str
    capabilities: frozenset[str]


def load_principals():
    principals = {}
    for item in json.loads(os.environ["P8_IDENTITIES"]):
        digest = item["sha256"]
        capabilities = frozenset(item["capabilities"])
        if (
            len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in digest)
            or digest in principals
            or not item["workspace"]
            or not item["subject"]
            or capabilities - {"research", "simulation", "inspection", "review"}
        ):
            raise ValueError("Invalid identity configuration")
        principals[digest] = Principal(item["workspace"], item["subject"], capabilities)
    if not principals:
        raise ValueError("At least one authenticated workspace member is required")
    return principals


bearer = HTTPBearer(auto_error=False)


def authenticator(principals):
    def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if credentials is not None:
            digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
            if digest in principals:
                return principals[digest]
        raise HTTPException(
            401, "Valid workspace credentials required", headers={"WWW-Authenticate": "Bearer"}
        )

    return authenticate
