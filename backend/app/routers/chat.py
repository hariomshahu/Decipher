"""
Chat router: /api/chat/* endpoints.
"""

from __future__ import annotations

import json
import sys
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.dependencies.auth import optional_auth
from app.schemas.chat import ChatStreamRequest, HealthResponse, UploadResponse, FileInfo
from app.services.file_processing import (
    allowed_file,
    diagnose_extracted_text,
    extract_text_from_file,
    store_upload_in_s3,
)
from app.services.answer_generation import generate_chat_events

import os as _os
_USE_AGENT = _os.environ.get("USE_AGENT_CHAT", "false").lower() == "true"
if _USE_AGENT:
    from app.services.decipher_agent import run_decipher_agent

limiter = Limiter(key_func=get_remote_address)
router = APIRouter(prefix="/api/chat", tags=["chat"])

_SOURCE_PERSIST_KEYS = {"id", "title", "s3_key", "url", "doc_title"}


def _clean_sources_for_storage(sources: list[dict]) -> list[dict]:
    """Keep only durable fields; drop presigned URLs and internal metadata."""
    cleaned = []
    for s in sources:
        entry: dict = {}
        for k in _SOURCE_PERSIST_KEYS:
            v = s.get(k)
            if v:
                entry[k] = v
        if not entry.get("title") and entry.get("doc_title"):
            entry["title"] = entry.pop("doc_title")
        elif "doc_title" in entry:
            del entry["doc_title"]
        url = entry.get("url", "")
        if url and entry.get("s3_key"):
            del entry["url"]
        if entry.get("id"):
            entry["id"] = str(entry["id"])
        cleaned.append(entry)
    return cleaned


@router.get("/health", response_model=HealthResponse)
async def health():
    return {"success": True, "status": "healthy", "service": "Chat API"}


@router.post("/upload")
@limiter.limit("10/minute")
async def upload(
    request: Request,
    file: UploadFile = File(...),
    user: dict | None = Depends(optional_auth),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file selected")

    if not allowed_file(file.filename):
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Allowed types: {', '.join(settings.allowed_extensions)}",
        )

    file_bytes = await file.read()
    file_size = len(file_bytes)

    if file_size > settings.max_file_size:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Maximum size: {settings.max_file_size / 1024 / 1024}MB",
        )

    # secure_filename equivalent
    filename = file.filename.replace("/", "_").replace("\\", "_")

    try:
        text_content, num_pages = extract_text_from_file(file_bytes, filename)
    except Exception as e:
        sys.stderr.write(f"[upload] text extraction error: {e}\n")
        raise HTTPException(status_code=500, detail="Failed to process the uploaded file")

    ext = filename.rsplit(".", 1)[1].lower() if "." in filename else ""
    rejected, reason_code, user_message = diagnose_extracted_text(
        text_content, num_pages, ext,
    )
    if rejected:
        sys.stderr.write(
            f"[upload] rejected filename={filename} reason={reason_code} "
            f"chars={len(text_content or '')} pages={num_pages}\n"
        )
        sys.stderr.flush()
        raise HTTPException(
            status_code=400,
            detail=user_message,
            headers={"X-Upload-Reject-Reason": reason_code or "unknown"},
        )

    file_id = uuid.uuid4().hex
    user_id = (user or {}).get("user_id") or "anonymous"

    s3_key = store_upload_in_s3(user_id, file_id, filename, text_content, num_pages, file_size)
    sys.stderr.write(
        f"[upload] stored {filename} -> s3://{settings.upload_bucket}/{s3_key}  "
        f"({len(text_content)} chars, {num_pages} pages)\n"
    )
    sys.stderr.flush()

    return {
        "success": True,
        "file": {
            "id": file_id,
            "filename": filename,
            "size": file_size,
            "num_pages": num_pages,
            "full_text_length": len(text_content),
            "user_id": user_id,
        },
    }


@router.post("/stream")
@limiter.limit("20/minute")
async def stream(
    request: Request,
    body: ChatStreamRequest,
    user: dict | None = Depends(optional_auth),
):
    user_id = (user or {}).get("user_id")
    req_query = body.query
    req_conv_id = body.conversation_id

    # Server-side history: load from DynamoDB when possible
    if user_id and req_conv_id and not body.history:
        try:
            from app.routers.conversations import load_conversation_messages
            history = load_conversation_messages(user_id, req_conv_id)
            sys.stderr.write(
                f"[stream] loaded {len(history)} messages from DynamoDB "
                f"for {req_conv_id}\n"
            )
            sys.stderr.flush()
        except Exception as _e:
            sys.stderr.write(f"[stream] DynamoDB history load failed: {_e}\n")
            sys.stderr.flush()
            history = body.history
    else:
        history = body.history

    def event_generator():
        try:
            uploaded_files_raw = [uf.model_dump() for uf in body.uploaded_files]

            if user_id and not req_conv_id:
                try:
                    from app.routers.conversations import create_conversation_for_stream
                    title = req_query[:100] if req_query else "New Chat"
                    new_id = create_conversation_for_stream(user_id, title)
                    if new_id:
                        yield f"data: {json.dumps({'type': 'conversation_id', 'conversation_id': new_id})}\n\n"
                except Exception as _e:
                    sys.stderr.write(f"[stream] conversation create failed: {_e}\n")
                    sys.stderr.flush()

            chat_fn = run_decipher_agent if _USE_AGENT else generate_chat_events
            kwargs = dict(
                query=body.query,
                history=history,
                uploaded_files_raw=uploaded_files_raw,
            )
            for event in chat_fn(**kwargs):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            sys.stderr.write(f"[stream] error: {e}\n")
            yield f"data: {json.dumps({'type': 'error', 'message': 'An internal error occurred'})}\n\n"

    def _generate_and_save():
        captured_answer = None
        captured_sources = []
        captured_followups = []
        conv_id = req_conv_id

        for chunk in event_generator():
            yield chunk
            try:
                if not chunk.startswith("data: "):
                    continue
                evt = json.loads(chunk[6:].strip())
                etype = evt.get("type")
                if etype == "conversation_id":
                    conv_id = evt.get("conversation_id")
                elif etype == "answer":
                    captured_answer = evt.get("content", "")
                    captured_sources = evt.get("sources", [])
                elif etype == "followup_questions":
                    captured_followups = evt.get("questions", [])
                elif etype == "done":
                    if not conv_id or not user_id:
                        continue
                    if captured_answer is not None:
                        try:
                            from app.routers.conversations import save_conversation_exchange
                            assistant_msg = {
                                "role": "assistant",
                                "content": captured_answer,
                                "sources": _clean_sources_for_storage(captured_sources),
                            }
                            if captured_followups:
                                assistant_msg["followup_questions"] = captured_followups
                            save_conversation_exchange(
                                user_id=user_id,
                                conversation_id=conv_id,
                                user_message={"role": "user", "content": req_query},
                                assistant_message=assistant_msg,
                            )
                        except Exception as save_err:
                            sys.stderr.write(f"[stream] conversation save failed: {save_err}\n")
                            sys.stderr.flush()
            except (json.JSONDecodeError, KeyError):
                pass

    return StreamingResponse(_generate_and_save(), media_type="text/event-stream")
