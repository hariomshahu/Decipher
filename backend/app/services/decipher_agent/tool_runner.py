"""
Tool runner: per-turn cache + timeout + bounded retry wrapper around
`TOOL_REGISTRY[name](input)` calls.

This is the sole execution path for tool calls in the Decipher Agent. All
paths in ``tool_executor.py`` (the main dispatch loop, ``_auto_deep_read``,
and ``_auto_web_page_read``) go through :func:`run_tool` so that every
tool invocation picks up three guarantees:

  1. **Cross-iteration dedup / cache.** A refinement cycle or a follow-up
     iteration that emits the same ``(tool_name, normalized_input)`` pair
     is served from a per-turn in-process cache. ``0ms`` latency, ``$0``
     cost. The prompt already *tells* the LLM not to repeat calls
     (see ``prompts.SYSTEM_PROMPT``), but the cache is the hard floor.
  2. **Per-tool deadline.** Every invocation runs on a shared
     ``ThreadPoolExecutor`` with a per-tool timeout. A hung SearXNG,
     stalled S3 ``GetObject``, or unresponsive Nova ``converse`` cannot
     freeze the whole graph. On timeout we synthesize a structured
     ``{"error": "...timed out..."}`` JSON so downstream accumulation
     stays well-typed.
  3. **One bounded retry with jittered backoff.** Applied to
     *transient-looking* failures only: raised exceptions OR structured
     ``{"error": ...}`` outputs whose message matches
     :data:`_TRANSIENT_RE` (DNS, connection reset, 502/503/504, rate-
     limit, etc.). Non-transient errors (bad input, 4xx, auth) are not
     retried.

The cache is in-process only and strictly per-turn (keyed on
``turn_id`` stamped in :func:`app.services.decipher_agent.graph.prepare_node`).
Cross-turn persistence is *deliberately* not implemented — stale KB/web
results would fool the refinement loop into "finding" evidence that is
no longer current.

Public surface
--------------

- :func:`run_tool` — the one entry point.
- :func:`clear_turn_cache` — called by ``stream.py`` when a turn ends.
- :func:`canonical_input_hash` — exported so callers that want to log
  cache keys can compute them without importing private helpers.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from typing import Callable


DEFAULT_TIMEOUT_S: float = 60.0


# Nova Pro per-1K-token pricing (on-demand, us-east-1). Overridable via
# env for A/B pricing tests without a deploy.
NOVA_PRO_INPUT_PER_1K: float = float(
    __import__("os").environ.get("DECIPHER_NOVA_PRO_IN_PER_1K", "0.0008")
)
NOVA_PRO_OUTPUT_PER_1K: float = float(
    __import__("os").environ.get("DECIPHER_NOVA_PRO_OUT_PER_1K", "0.0032")
)

# Tools that invoke Nova Pro internally. Used by `estimate_cost` to
# apply Bedrock pricing; for non-Nova tools the cost is $0 and we only
# track token_in/token_out so the prompt-trimmer can budget context.
_NOVA_TOOLS: frozenset[str] = frozenset({
    "document_deep_read",
    "web_page_read",
    "upload_analyzer",
    "theory_of_change",
    "intervention_finder",
    "evidence_extractor",
    "batch_document_analysis",
})


def estimate_cost(
    tool_name: str,
    tool_input: dict,
    tool_output: str,
) -> tuple[int, int, float]:
    """Best-effort ``(token_in, token_out, cost_usd)`` for a tool call.

    We don't have the true Bedrock usage stats without plumbing them
    back through ``call_nova_pro`` (the Bedrock ``converse`` response
    carries ``usage.inputTokens`` / ``usage.outputTokens``, today thrown
    away). These estimates are good enough for the prompt-trimmer and
    for a cost dashboard; for exact accounting, wire real usage later.

    Approximations:
      * ``token_out`` = ``estimate_tokens(tool_output)`` (the tool's
        JSON blob, which for Nova-using tools contains the model's
        natural-language analysis).
      * ``token_in`` for Nova tools = ``3 * token_out`` clamped to at
        least the size of ``tool_input`` — the 3x multiplier empirically
        accounts for the document/page text the tool fed Nova that
        never appears in our inputs here.
      * Non-Nova tools: ``token_in`` is the serialized ``tool_input``
        (the user-visible query) so the trimmer sees a non-zero size.
      * ``cost_usd`` = Nova pricing applied only to ``_NOVA_TOOLS``.
    """
    from app.services.llm import estimate_tokens

    try:
        input_text = json.dumps(tool_input, default=str)
    except (TypeError, ValueError):
        input_text = str(tool_input)

    base_in = estimate_tokens(input_text)
    token_out = estimate_tokens(tool_output or "")

    if tool_name in _NOVA_TOOLS:
        token_in = max(base_in, token_out * 3)
        cost = (
            (token_in / 1000.0) * NOVA_PRO_INPUT_PER_1K
            + (token_out / 1000.0) * NOVA_PRO_OUTPUT_PER_1K
        )
    else:
        token_in = base_in
        cost = 0.0

    return token_in, token_out, round(cost, 6)

# Per-tool outer-deadline overrides. Individual tools have their own
# inner timeouts (SearXNG 15s, Nova converse ~90s, etc.); this is the
# last-ditch outer deadline enforced by the shared executor.
_PER_TOOL_TIMEOUT_S: dict[str, float] = {
    "knowledge_base_search": 60.0,
    "web_search": 25.0,
    "web_page_read": 45.0,
    "document_deep_read": 60.0,
    "batch_document_analysis": 120.0,
    "theory_of_change": 90.0,
    "intervention_finder": 120.0,
    "evidence_extractor": 90.0,
    "upload_analyzer": 45.0,
}

_TURN_CACHE_CAP: int = 64

_RETRY_BACKOFF_MIN: float = 0.25
_RETRY_BACKOFF_MAX: float = 1.25

# Transient-error regex applied to the `error` field of structured tool
# output JSON or to ``str(exc)`` for exceptions raised out of the tool.
_TRANSIENT_RE = re.compile(
    r"(?i)"
    r"(timed\s*out|timeout|"
    r"name\s*or\s*service\s*not\s*known|"
    r"temporary\s*failure\s*in\s*name\s*resolution|"
    r"connection\s*(refused|reset|aborted)|"
    r"no\s*route\s*to\s*host|"
    r"throttl|rate\s*limit|too\s*many\s*requests|"
    r"service\s*unavailable|"
    r"\b50[234]\b|"
    r"remote\s*end\s*closed|"
    r"broken\s*pipe)"
)


# turn_id -> {(tool_name, input_hash): (output_json_str, duration_ms)}
# Python dicts preserve insertion order; eviction is FIFO when we exceed
# _TURN_CACHE_CAP.
_TURN_CACHE: dict[str, dict[tuple[str, str], tuple[str, int]]] = {}
_CACHE_LOCK = threading.Lock()

# Shared executor used solely for deadline enforcement. Thread workers
# run the synchronous tool functions. max_workers covers the typical
# fan-out from a single tool_executor_node tick (KB + web + auto deep-
# read + auto web_page_read x3 ~= 6 concurrent) with headroom.
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool-runner")


@dataclass(frozen=True)
class RunResult:
    output: str
    duration_ms: int
    cache_hit: bool = False
    retried: bool = False
    timed_out: bool = False


def canonical_input_hash(tool_input: dict) -> str:
    """Return a stable SHA-1 hex of ``tool_input`` with sorted keys.

    String leaves are whitespace-normalized ("foo  bar" -> "foo bar") so
    trivially different phrasings collide on the same cache entry. Non-
    JSON-serializable leaves fall back to ``str()``.
    """
    try:
        canon = _canonicalize(tool_input)
        payload = json.dumps(canon, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        payload = str(tool_input)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def run_tool(
    tool_name: str,
    tool_fn: Callable[[dict], str],
    tool_input: dict,
    turn_id: str | None,
    timeout_s: float | None = None,
) -> RunResult:
    """Execute ``tool_fn(tool_input)`` with cache + timeout + one retry.

    Returns a :class:`RunResult`. ``output`` is always a JSON string
    (either what the tool returned, or a synthesized ``{"error": "..."}``
    blob on timeout/exception) so downstream ``json.loads`` is safe.
    """
    input_hash = canonical_input_hash(tool_input)
    deadline = (
        timeout_s
        if timeout_s is not None
        else _PER_TOOL_TIMEOUT_S.get(tool_name, DEFAULT_TIMEOUT_S)
    )

    cached = _cache_get(turn_id, tool_name, input_hash)
    if cached is not None:
        output, cached_duration = cached
        sys.stderr.write(
            f"[tool_runner] CACHE HIT {tool_name} "
            f"(saved ~{cached_duration}ms, hash={input_hash[:8]})\n"
        )
        sys.stderr.flush()
        return RunResult(output=output, duration_ms=0, cache_hit=True)

    output, duration_ms, retried, timed_out = _run_with_timeout_and_retry(
        tool_name, tool_fn, tool_input, deadline
    )

    if not timed_out and not _is_transient_output(output):
        _cache_put(turn_id, tool_name, input_hash, output, duration_ms)

    return RunResult(
        output=output,
        duration_ms=duration_ms,
        cache_hit=False,
        retried=retried,
        timed_out=timed_out,
    )


def clear_turn_cache(turn_id: str | None) -> None:
    """Drop cached entries for a finished turn. Safe with ``None``."""
    if not turn_id:
        return
    with _CACHE_LOCK:
        _TURN_CACHE.pop(turn_id, None)


def _canonicalize(value):
    if isinstance(value, str):
        return " ".join(value.split()).strip()
    if isinstance(value, dict):
        return {
            k: _canonicalize(v)
            for k, v in sorted(value.items(), key=lambda kv: kv[0])
        }
    if isinstance(value, (list, tuple)):
        return [_canonicalize(x) for x in value]
    return value


def _cache_get(
    turn_id: str | None, tool_name: str, input_hash: str
) -> tuple[str, int] | None:
    if not turn_id:
        return None
    with _CACHE_LOCK:
        bucket = _TURN_CACHE.get(turn_id)
        if not bucket:
            return None
        return bucket.get((tool_name, input_hash))


def _cache_put(
    turn_id: str | None,
    tool_name: str,
    input_hash: str,
    output: str,
    duration_ms: int,
) -> None:
    if not turn_id:
        return
    with _CACHE_LOCK:
        bucket = _TURN_CACHE.setdefault(turn_id, {})
        key = (tool_name, input_hash)
        if len(bucket) >= _TURN_CACHE_CAP and key not in bucket:
            try:
                oldest = next(iter(bucket))
                bucket.pop(oldest, None)
            except StopIteration:
                pass
        bucket[key] = (output, duration_ms)


def _run_with_timeout_and_retry(
    tool_name: str,
    tool_fn: Callable[[dict], str],
    tool_input: dict,
    deadline: float,
) -> tuple[str, int, bool, bool]:
    start = time.time()
    output, timed_out, exc_msg = _run_once(tool_name, tool_fn, tool_input, deadline)

    retried = False
    if _should_retry(output, timed_out, exc_msg):
        retried = True
        backoff = random.uniform(_RETRY_BACKOFF_MIN, _RETRY_BACKOFF_MAX)
        sys.stderr.write(
            f"[tool_runner] transient failure in {tool_name}; retrying in "
            f"{backoff:.2f}s (timed_out={timed_out}, "
            f"err={(exc_msg or '')[:80]})\n"
        )
        sys.stderr.flush()
        time.sleep(backoff)
        output2, timed_out2, _exc2 = _run_once(
            tool_name, tool_fn, tool_input, deadline
        )
        output = output2
        timed_out = timed_out2

    duration_ms = int((time.time() - start) * 1000)
    return output, duration_ms, retried, timed_out


def _run_once(
    tool_name: str,
    tool_fn: Callable[[dict], str],
    tool_input: dict,
    deadline: float,
) -> tuple[str, bool, str]:
    """Run ``tool_fn`` once on the shared pool. Returns
    ``(output_json_str, timed_out, exception_msg)``."""
    try:
        fut = _POOL.submit(tool_fn, tool_input)
    except Exception as e:
        sys.stderr.write(f"[tool_runner] {tool_name} submit failed: {e!r}\n")
        sys.stderr.flush()
        return json.dumps({"error": str(e)}), False, str(e)

    try:
        output = fut.result(timeout=deadline)
    except FuturesTimeoutError:
        # The worker thread may still finish; Python threads cannot be
        # forcibly cancelled without OS tricks. We drop the future and
        # surface a structured timeout error.
        return (
            json.dumps({
                "error": f"{tool_name} timed out after {deadline:.0f}s"
            }),
            True,
            f"timeout {deadline:.0f}s",
        )
    except Exception as e:
        sys.stderr.write(f"[tool_runner] {tool_name} raised: {e!r}\n")
        sys.stderr.flush()
        return json.dumps({"error": str(e)}), False, str(e)

    if not isinstance(output, str):
        try:
            output = json.dumps(output)
        except (TypeError, ValueError):
            output = str(output)
    return output, False, ""


def _should_retry(output: str, timed_out: bool, exc_msg: str) -> bool:
    if timed_out:
        return True
    if exc_msg and _TRANSIENT_RE.search(exc_msg):
        return True
    if isinstance(output, str) and _is_transient_output(output):
        return True
    return False


def _is_transient_output(output: str) -> bool:
    """True if structured tool output JSON carries a transient-looking
    ``error`` field (e.g. DNS failure, 5xx, rate limit)."""
    if not isinstance(output, str):
        return False
    try:
        data = json.loads(output)
    except (json.JSONDecodeError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    err = data.get("error", "")
    if not isinstance(err, str) or not err:
        return False
    return bool(_TRANSIENT_RE.search(err))
