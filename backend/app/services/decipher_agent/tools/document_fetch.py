"""
Document deep-read tool -- fetches a full document from S3 and extracts
sections relevant to the user's focus area.
"""

from __future__ import annotations

import json

from app.services.file_processing import fetch_full_document_from_s3
from app.services.llm import call_nova_pro, estimate_tokens


def document_deep_read(tool_input: dict) -> str:
    """Fetch a full document from S3 and analyze it with a specific focus."""
    s3_key = tool_input.get("s3_key", "")
    if not s3_key:
        return json.dumps({"error": "s3_key is required"})

    focus = tool_input.get("focus", "key findings and recommendations")

    full_text = fetch_full_document_from_s3(s3_key)
    if not full_text:
        return json.dumps({
            "error": f"Could not retrieve document: {s3_key}",
            "s3_key": s3_key,
        })

    token_est = estimate_tokens(full_text)
    if token_est > 80_000:
        full_text = full_text[:300_000]

    analysis_prompt = f"""Analyze this document with focus on: {focus}

Document content:
{full_text}

Provide a structured analysis:
1. **Document Overview**: Type, purpose, date, implementing organization
2. **Key Findings** relevant to "{focus}"
3. **Evidence & Data**: Specific data points, statistics, outcomes
4. **Recommendations**: Action items or policy recommendations
5. **Limitations**: Caveats or gaps in the evidence

Be specific and cite sections where possible."""

    try:
        analysis = call_nova_pro(
            analysis_prompt,
            system_prompt=(
                "You are an expert document analyst specializing in international "
                "development. Extract and structure the most relevant information."
            ),
            max_tokens=3000,
            temperature=0.3,
        )
    except Exception as e:
        return json.dumps({
            "error": f"Analysis failed: {e}",
            "s3_key": s3_key,
            "document_length": len(full_text),
        })

    return json.dumps({
        "s3_key": s3_key,
        "document_length": len(full_text),
        "estimated_tokens": token_est,
        "analysis": analysis,
    })
