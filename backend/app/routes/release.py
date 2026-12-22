"""Public deployment identity; independent of database and model providers."""
import os
import re

from fastapi import APIRouter, Response

router = APIRouter()


@router.get("/release.json", include_in_schema=False)
def release(response: Response):
    response.headers["Cache-Control"] = "no-store"
    sha = os.environ.get("RENDER_GIT_COMMIT", os.environ.get("AX_RELEASE_SHA", ""))
    return {"component": "backend", "revision": sha.lower() if re.fullmatch(r"[0-9a-fA-F]{40}", sha) else None}
