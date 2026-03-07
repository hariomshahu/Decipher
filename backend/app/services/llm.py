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


def parse_json_response(text: str) -> dict | list:
    return json.loads(strip_code_fences(text))
