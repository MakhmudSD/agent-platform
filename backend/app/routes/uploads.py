"""
Authenticated attachment downloads at /uploads/{run_id}/{filename}.

Replaces the old public StaticFiles mount, which served every uploaded file
to anyone holding the URL. The URL shape is unchanged (it is what
routes/runs.py stores in each attachment_uploaded event), so existing links
keep working -- for signed-in users who may view the run.

Same visibility rule as GET /runs/{id} (core.deps.can_view_run). Anything the
caller isn't allowed to see answers 404, identical to "no such run/file".
Files are always sent as downloads, never rendered: uploads are untrusted,
and an inline HTML/SVG page would run on the API origin with the user's
cookie.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.deps import can_view_run, get_current_user
from app.db.models import Run, User
from app.db.session import get_db
from app.routes.runs import UPLOAD_ROOT

router = APIRouter(tags=["uploads"])

# runs.py stores files as "<uuid4>_<original name>"; the prefix keeps names
# unique and is dropped from the download name.
_STORED_NAME_PREFIX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_", re.IGNORECASE)

_DOWNLOAD_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, no-store",
    # Defense in depth if a browser ever tries to render the response.
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Not found")


def _resolve_attachment(run_id: str, filename: str) -> Path | None:
    """The file's path if it is a regular, non-symlink file directly inside
    this run's upload directory; None for anything else (traversal, absolute
    or nested names, symlinks, directories, missing files)."""
    if filename in ("", ".", "..") or any(c in filename for c in ("/", "\\", "\x00")):
        return None
    # UPLOAD_ROOT is resolved first, so any difference after resolving the
    # target means a symlink (in the file or in the run directory) or an escape.
    target = UPLOAD_ROOT.resolve() / run_id / filename
    if target.is_symlink() or target.resolve() != target or not target.is_file():
        return None
    return target


@router.get("/uploads/{run_id}/{filename}")
def download_attachment(
    run_id: str, filename: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    try:
        run_id = str(uuid.UUID(run_id))  # canonical form; also keeps non-UUID ids away from the DB
    except ValueError:
        raise _not_found()
    run = db.get(Run, run_id)
    if run is None or not can_view_run(run, user):
        raise _not_found()
    path = _resolve_attachment(run_id, filename)
    if path is None:
        raise _not_found()
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=_STORED_NAME_PREFIX.sub("", filename, count=1) or filename,  # sent as Content-Disposition: attachment
        headers=_DOWNLOAD_HEADERS,
    )
