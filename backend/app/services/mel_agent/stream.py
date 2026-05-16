"""
SSE stream wrapper for the MEL agent graph. Modeled after
decipher_agent/stream.py: the graph runs in a producer thread, and the
generator interleaves heartbeat events whenever no node update has arrived
in `heartbeat_s` seconds.

Event types emitted to the wire:
  - status            : human-readable progress message
  - tool_call         : MEL agent dispatched a tool
  - tool_result       : tool finished
  - section_complete  : one MEL plan section just finished writing
  - sources           : final source registry (KB + web)
  - mel_plan          : final assembled plan
  - heartbeat         : keep-alive (ignored by frontend if unknown)
  - error             : terminal failure
  - done              : end-of-stream sentinel
"""

from __future__ import annotations

import os
import queue as _queue
import sys
import threading
import time
import traceback
import uuid
from typing import Generator


SSE = dict


def run_mel_agent(
    *,
    program_info: dict,
    mode: str = "generate",
    existing_plan: dict | None = None,
    target_section: str | None = None,
    feedback: str | None = None,
    user_message: str | None = None,
) -> Generator[SSE, None, None]:
    """Drive the MEL graph and yield SSE-shaped dicts."""
    from app.services.mel_agent.graph import get_compiled_graph
    graph = get_compiled_graph()

    if not isinstance(program_info, dict):
        program_info = {}

    name = (program_info.get("program_name") or "").strip()
    desc = (program_info.get("description") or "").strip()
    if mode == "generate" and (not name or not desc):
        yield {"type": "error", "message": "Program name and description are required."}
        yield {"type": "done"}
        return

    turn_id = uuid.uuid4().hex
    initial_state: dict = {
        "program_info": program_info,
        "mode": mode,
        "existing_plan": existing_plan or {},
        "target_section": target_section or "",
        "feedback": feedback or "",
        "user_message": user_message or "",
        "turn_id": turn_id,
        "messages": [],
        "tool_calls_log": [],
        "iteration": 0,
        "kb_chunks": [],
        "web_results": [],
        "extracted_data": {},
        "mel_plan": dict(existing_plan or {}),
        "source_registry": [],
        "verification_report": {},
        "refinement_cycles": 0,
        "intent_plan": {},
        "_refine_queue": [],
        "_chat_queue": [],
        "_patch_done": False,
        "pending_events": [],
    }

    final_state: dict = {}
    mel_plan_emitted = False

    heartbeat_s = 10.0
    try:
        heartbeat_s = float(os.environ.get("MEL_SSE_HEARTBEAT_S", "10"))
    except (TypeError, ValueError):
        heartbeat_s = 10.0

    # LangGraph's recursion_limit gates total node visits. The MEL graph can
    # easily make 70+ in generate mode (planner + researcher loop + 13
    # sections * (writer + dispatcher + patch_marker) + verifier + finalize),
    # plus refinement cycles. 200 gives comfortable headroom.
    config = {"recursion_limit": 200}

    event_q: _queue.Queue = _queue.Queue()
    _GRAPH_DONE = object()
    _GRAPH_ERROR = object()

    def _producer() -> None:
        try:
            for ev in graph.stream(initial_state, config=config, stream_mode="updates"):
                event_q.put(("event", ev))
        except BaseException as e:
            event_q.put((_GRAPH_ERROR, e))
        else:
            event_q.put((_GRAPH_DONE, None))

    threading.Thread(
        target=_producer,
        name=f"mel-graph-{turn_id[:6]}",
        daemon=True,
    ).start()

    try:
        while True:
            try:
                kind, payload = event_q.get(timeout=heartbeat_s)
            except _queue.Empty:
                yield {"type": "heartbeat", "ts": int(time.time() * 1000)}
                continue

            if kind is _GRAPH_DONE:
                break
            if kind is _GRAPH_ERROR:
                tb = traceback.format_exc()
                sys.stderr.write(
                    f"[mel.stream] graph error: "
                    f"{type(payload).__name__}: {payload}\n{tb}\n"
                )
                sys.stderr.flush()
                yield {
                    "type": "error",
                    "message": _classify_error(payload),
                }
                yield {"type": "done"}
                return

            event = payload
            for node_name, state_update in event.items():
                if not isinstance(state_update, dict):
                    continue
                pending = state_update.get("pending_events", []) or []
                for evt in pending:
                    if evt.get("type") == "mel_plan":
                        mel_plan_emitted = True
                    yield evt
                # Track final state pieces so we can fall back if no
                # finalize event ever fires.
                for key in ("mel_plan", "source_registry", "verification_report"):
                    if key in state_update and state_update[key] not in (None, "", [], {}):
                        final_state[key] = state_update[key]

        # Safety net: if the graph exited without emitting a final mel_plan
        # event (e.g. chat_followup with no recognized sections), send
        # whatever we have so the client always has a final payload.
        if not mel_plan_emitted and final_state.get("mel_plan"):
            yield {
                "type": "mel_plan",
                "mel_plan": final_state["mel_plan"],
                "source_registry": final_state.get("source_registry", []),
            }

        yield {"type": "done"}
    except GeneratorExit:
        # Caller closed the stream early; nothing to clean up.
        return


def _classify_error(exc: BaseException) -> str:
    msg = str(exc) or ""
    low = msg.lower()
    if "recursion limit" in low:
        return (
            "The MEL agent took too many steps to complete. "
            "Try a more focused program description."
        )
    if "timeout" in low or "timed out" in low:
        return "The MEL agent timed out. Please try again."
    if "throttl" in low or "rate limit" in low or "too many requests" in low:
        return "The AI service is temporarily busy. Please retry in a few seconds."
    if "accessdenied" in low or "unauthorized" in low or "forbidden" in low:
        return "Access denied to a required resource."
    return (
        "Something went wrong while building your MEL plan. Please try again."
    )
