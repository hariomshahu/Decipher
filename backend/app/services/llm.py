"""
LLM service: Amazon Nova Pro calls via Bedrock.
"""

from __future__ import annotations

import json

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
