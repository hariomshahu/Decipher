"""
MEL Agent router: /api/mel/* endpoints.

  POST /generate/stream             — full plan generation (SSE)
  POST /section/regenerate/stream   — single-section regenerate (SSE)
  POST /chat/stream                 — free-form chat follow-up (SSE)
  GET  /plans                       — list user plans
  GET  /plans/{plan_id}             — load plan
  DELETE /plans/{plan_id}           — delete plan
  POST /format                      — render plan as plain text
  GET  /health                      — health check
"""

from __future__ import annotations

import json
import sys
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.dependencies.auth import optional_auth, require_auth
from app.schemas.mel import (
    FollowupRequest,
    FormatRequest,
    GenerateRequest,
    HealthResponse,
    RegenerateSectionRequest,
)
from app.services.mel_agent import run_mel_agent
from app.services.mel_storage import (
    append_chat_message,
    delete_plan,
    format_plan_as_text,
    get_plan,
    list_plans,
    save_plan,
)


limiter = Limiter(key_func=get_remote_address)
router = APIRouter(prefix="/api/mel", tags=["mel"])


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health", response_model=HealthResponse)
async def health() -> dict:
    return {"success": True, "status": "healthy", "service": "MEL Agent API"}


# ---------------------------------------------------------------------------
# Generation streams
# ---------------------------------------------------------------------------

def _sse_wrap(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _stream_and_persist(
    *,
    user_id: str | None,
    plan_id_in: str | None,
    program_info: dict,
    mode: str,
    existing_plan: dict | None = None,
    target_section: str | None = None,
    feedback: str | None = None,
    user_message: str | None = None,
    chat_message_to_log: dict | None = None,
):
    """Yield SSE chunks from the MEL agent, capturing the final plan + sources
    so we can persist them to DynamoDB just before the final `done` event."""
    captured_mel_plan: dict | None = None
    captured_sources: list[dict] | None = None
    captured_extracted: dict | None = None
    persisted_id: str | None = plan_id_in
    final_payload: dict | None = None

    try:
        for event in run_mel_agent(
            program_info=program_info,
            mode=mode,
            existing_plan=existing_plan,
            target_section=target_section,
            feedback=feedback,
            user_message=user_message,
        ):
            etype = event.get("type")
            if etype == "mel_plan":
                captured_mel_plan = event.get("mel_plan") or {}
                captured_sources = event.get("source_registry") or []
                captured_extracted = event.get("extracted_data") or {}
            elif etype == "sources":
                # Mirror sources back into a flat list captured separately so
                # we can persist even if we don't get a sources block.
                pass
            elif etype == "done":
                # Persist and *enrich* the done event with the saved id.
                if user_id and captured_mel_plan:
                    try:
                        info = save_plan(
                            user_id=user_id,
                            plan_id=persisted_id,
                            program_info=program_info,
                            mel_plan=captured_mel_plan,
                            source_registry=captured_sources or [],
                            extracted_data=captured_extracted or {},
                        )
                        persisted_id = info["id"]
                        final_payload = {
                            "type": "saved",
                            "plan_id": persisted_id,
                            "version": info["version"],
                            "updated_at": info.get("updated_at"),
                        }
                        if chat_message_to_log:
                            assistant_log = dict(chat_message_to_log)
                            assistant_log["plan_version_after"] = info["version"]
                            append_chat_message(user_id, persisted_id, assistant_log)
                    except Exception as e:
                        sys.stderr.write(f"[mel.router] persist error: {e}\n")
                        sys.stderr.flush()
                if final_payload:
                    yield _sse_wrap(final_payload)
                yield _sse_wrap({"type": "done"})
                return
            yield _sse_wrap(event)
        # If the generator exited without a `done` event (shouldn't happen,
        # but be defensive), emit one.
        yield _sse_wrap({"type": "done"})
    except Exception as e:
        sys.stderr.write(f"[mel.router] stream error: {e}\n")
        sys.stderr.flush()
        yield _sse_wrap({"type": "error", "message": "An internal error occurred."})
        yield _sse_wrap({"type": "done"})


@router.post("/generate/stream")
@limiter.limit("8/minute")
async def generate_stream(
    request: Request,
    body: GenerateRequest,
    user: dict | None = Depends(optional_auth),
):
    user_id = (user or {}).get("user_id")
    program_info = body.program_info.model_dump()
    plan_id = body.plan_id

    return StreamingResponse(
        _stream_and_persist(
            user_id=user_id,
            plan_id_in=plan_id,
            program_info=program_info,
            mode="generate",
        ),
        media_type="text/event-stream",
    )


@router.post("/section/regenerate/stream")
@limiter.limit("20/minute")
async def regenerate_section_stream(
    request: Request,
    body: RegenerateSectionRequest,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    plan = get_plan(user_id, body.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="MEL plan not found")

    section = (body.section_name or "").strip()
    if not section:
        raise HTTPException(status_code=400, detail="section_name is required")

    # Preserve source_registry & extracted_data across patches by stashing
    # them inside existing_plan so prepare_node can hydrate them.
    existing_plan = dict(plan["mel_plan"] or {})
    existing_plan["_source_registry"] = plan.get("source_registry", [])
    existing_plan["_extracted_data"] = plan.get("extracted_data", {})

    return StreamingResponse(
        _stream_and_persist(
            user_id=user_id,
            plan_id_in=body.plan_id,
            program_info=plan["program_info"],
            mode="patch_section",
            existing_plan=existing_plan,
            target_section=section,
            feedback=body.feedback,
            chat_message_to_log={
                "role": "system",
                "content": f"Regenerated section: {section}"
                + (f" (feedback: {body.feedback})" if body.feedback else ""),
            },
        ),
        media_type="text/event-stream",
    )


@router.post("/chat/stream")
@limiter.limit("20/minute")
async def chat_stream(
    request: Request,
    body: FollowupRequest,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    plan = get_plan(user_id, body.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="MEL plan not found")

    existing_plan = dict(plan["mel_plan"] or {})
    existing_plan["_source_registry"] = plan.get("source_registry", [])
    existing_plan["_extracted_data"] = plan.get("extracted_data", {})

    # Log the user message immediately so it survives even if streaming fails.
    append_chat_message(
        user_id,
        body.plan_id,
        {"role": "user", "content": body.message},
    )

    return StreamingResponse(
        _stream_and_persist(
            user_id=user_id,
            plan_id_in=body.plan_id,
            program_info=plan["program_info"],
            mode="chat_followup",
            existing_plan=existing_plan,
            user_message=body.message,
            chat_message_to_log={
                "role": "assistant",
                "content": f"Applied your follow-up: {body.message[:200]}",
            },
        ),
        media_type="text/event-stream",
    )


# ---------------------------------------------------------------------------
# Plans CRUD
# ---------------------------------------------------------------------------

@router.get("/plans")
async def list_user_plans(
    user: dict = Depends(require_auth),
    limit: int = Query(50, le=100),
    last_key: str | None = Query(None),
):
    return list_plans(user["user_id"], limit=limit, last_key=last_key)


@router.get("/plans/{plan_id}")
async def get_user_plan(
    plan_id: str,
    user: dict = Depends(require_auth),
):
    plan = get_plan(user["user_id"], plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="MEL plan not found")
    return {"success": True, "plan": plan}


@router.delete("/plans/{plan_id}")
async def delete_user_plan(
    plan_id: str,
    user: dict = Depends(require_auth),
):
    ok = delete_plan(user["user_id"], plan_id)
    if not ok:
        raise HTTPException(status_code=404, detail="MEL plan not found")
    return {"success": True}


# ---------------------------------------------------------------------------
# Plain-text format (used by the frontend Download action)
# ---------------------------------------------------------------------------

@router.post("/format")
async def format_plan(
    body: FormatRequest,
    user: dict | None = Depends(optional_auth),  # noqa: ARG001 — optional gate
):
    if not isinstance(body.mel_plan, dict):
        raise HTTPException(status_code=400, detail="mel_plan must be an object")
    text = format_plan_as_text(body.mel_plan)
    return {"success": True, "formatted_text": text}
