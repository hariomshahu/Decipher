"""
Document access router: /api/documents/* endpoints.

Provides a redirect-based download for S3 knowledge base documents,
avoiding presigned URL corruption by browser extensions that append
extra query parameters.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse

from app.services.file_processing import generate_presigned_url

router = APIRouter(prefix="/api/documents", tags=["documents"])

_SAFE_KEY_RE = re.compile(r"^[\w\-/\.]+$")


@router.get("/view")
async def view_document(key: str = Query(..., description="S3 key of the document")):
    if not key or not _SAFE_KEY_RE.match(key):
        raise HTTPException(status_code=400, detail="Invalid document key")

    url = generate_presigned_url(key, expiration=3600)
    if not url:
        raise HTTPException(status_code=404, detail="Document not found")

    return RedirectResponse(url=url, status_code=302)
