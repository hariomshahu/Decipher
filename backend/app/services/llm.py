"""
LLM service: Amazon Nova Pro calls via Bedrock.
"""

from __future__ import annotations

import json
import os
import sys

from app.config import settings
from app.dependencies.clients import get_bedrock


def call_nova_pro(
    prompt: str,
    system_prompt: str | None = None,
    max_tokens: int = 4096,
    temperature: float = 0.7,
) -> str:
    bedrock = get_bedrock()
    messages = [{"role": "user", "content": [{"text": prompt}]}]

    request_body: dict = {
        "messages": messages,
        "inferenceConfig": {
            "maxTokens": max_tokens,
            "temperature": temperature,
        },
    }

    if system_prompt:
        request_body["system"] = [{"text": system_prompt}]

    try:
        response = bedrock.converse(
            modelId=settings.nova_pro_model,
            **request_body,
        )
        try:
            return response["output"]["message"]["content"][0]["text"]
        except (KeyError, IndexError, TypeError) as e:
            raise Exception(f"Unexpected response structure from Nova Pro: {e}")
    except Exception:
        raise


def structured_outputs_enabled() -> bool:
    """Bedrock tool-calling JSON path for critics + verifier + fact_registry.

    Default ON. Set ``DECIPHER_STRUCTURED_OUTPUTS=0`` (or
    ``false``/``off``/``no``) to roll back to the legacy regex-parsed
    text path. Both paths return identical Python dicts so callers flip
    the flag without code changes."""
    return (os.environ.get("DECIPHER_STRUCTURED_OUTPUTS", "1") or "").strip().lower() not in (
        "0", "false", "off", "no",
    )


def call_nova_pro_structured(
    prompt: str,
    json_schema: dict,
    system_prompt: str | None = None,
    max_tokens: int = 1500,
    temperature: float = 0.1,
    tool_name: str = "respond_with_structured_data",
    tool_description: str = (
        "Return the requested data as a structured JSON object that "
        "exactly matches the input schema."
    ),
) -> dict:
    """Invoke Nova Pro and force the model to emit a JSON object that
    conforms to ``json_schema``.

    Implementation uses Bedrock's ``toolConfig`` with a single forced
    tool — the model's only legal output is a ``tool_use`` content
    block whose ``input`` is the structured payload. This eliminates
    the prose-around-JSON failure mode that ``parse_json_response``
    used to paper over.

    Returns the parsed dict (already deserialized by Bedrock).

    Falls back to ``call_nova_pro`` + :func:`parse_json_response` on
    any error so callers never lose the JSON-out path. Most callers
    should treat this as a strict drop-in: a dict on success, a dict
    or list from the fallback parser on degraded paths.
    """
    bedrock = get_bedrock()

    tool_spec = {
        "toolSpec": {
            "name": tool_name,
            "description": tool_description,
            "inputSchema": {"json": json_schema},
        }
    }

    request_body: dict = {
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        "inferenceConfig": {
            "maxTokens": max_tokens,
            "temperature": temperature,
        },
        "toolConfig": {
            "tools": [tool_spec],
            "toolChoice": {"tool": {"name": tool_name}},
        },
    }
    if system_prompt:
        request_body["system"] = [{"text": system_prompt}]

    try:
        response = bedrock.converse(
            modelId=settings.nova_pro_model,
            **request_body,
        )
        content = (
            response.get("output", {})
            .get("message", {})
            .get("content", [])
        )
        for block in content:
            if not isinstance(block, dict):
                continue
            tool_use = block.get("toolUse") or block.get("tool_use")
            if isinstance(tool_use, dict):
                payload = tool_use.get("input") or tool_use.get("inputJson")
                if isinstance(payload, dict):
                    return payload
                if isinstance(payload, str):
                    try:
                        return json.loads(payload)
                    except (json.JSONDecodeError, ValueError):
                        pass
        for block in content:
            if isinstance(block, dict) and "text" in block:
                return parse_json_response(block["text"])
    except Exception as e:
        sys.stderr.write(
            f"[llm.structured] tool-calling path failed "
            f"({type(e).__name__}): {e}; falling back to text+parse\n"
        )
        sys.stderr.flush()

    raw = call_nova_pro(
        prompt,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    parsed = parse_json_response(raw)
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        return {"items": parsed}
    return {}


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    words = len(text.split())
    chars = len(text)
    return int(max(words * 1.3, chars / 4))


def strip_code_fences(text: str) -> str:
    """Remove markdown code fences wrapping a JSON payload."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines)
    return cleaned


def _extract_json_object(text: str) -> str:
    """Find the outermost JSON object or array in text, handling
    leading/trailing prose the LLM may produce around the JSON."""
    cleaned = strip_code_fences(text)

    for start_char, end_char in [('{', '}'), ('[', ']')]:
        start = cleaned.find(start_char)
        if start == -1:
            continue
        depth = 0
        in_string = False
        escape_next = False
        for i in range(start, len(cleaned)):
            c = cleaned[i]
            if escape_next:
                escape_next = False
                continue
            if c == '\\' and in_string:
                escape_next = True
                continue
            if c == '"' and not escape_next:
                in_string = not in_string
                continue
            if in_string:
                continue
            if c == start_char:
                depth += 1
            elif c == end_char:
                depth -= 1
                if depth == 0:
                    return cleaned[start:i + 1]
    return cleaned


def parse_json_response(text: str) -> dict | list:
    try:
        return json.loads(strip_code_fences(text))
    except (json.JSONDecodeError, ValueError):
        extracted = _extract_json_object(text)
        return json.loads(extracted)
