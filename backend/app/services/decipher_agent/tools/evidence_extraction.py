"""
Evidence extractor tool -- takes document text and extracts structured
evidence relevant to a research question.
"""

from __future__ import annotations

import json

from app.services.llm import call_nova_pro


def evidence_extractor(tool_input: dict) -> str:
    """Extract structured evidence from document text."""
    text = tool_input.get("text", "")
    research_question = tool_input.get("research_question", "")

    if not text:
        return json.dumps({"error": "'text' is required"})
    if not research_question:
        return json.dumps({"error": "'research_question' is required"})

    if len(text) > 200_000:
        text = text[:200_000]

    prompt = f"""Extract structured evidence from the following text that is relevant to the research question.

Research Question: {research_question}

Text to analyze:
{text}

For each piece of evidence found, extract:
1. **Finding**: The specific claim or result
2. **Evidence Type**: Quantitative / Qualitative / Mixed
3. **Strength**: Strong (RCT, systematic review) / Moderate (quasi-experimental, large-N) / Weak (case study, anecdotal)
4. **Data Points**: Specific numbers, percentages, or statistics
5. **Context**: Geographic, temporal, and demographic context
6. **Limitations**: Caveats or methodological concerns

Return a JSON array of evidence objects:
[
  {{
    "finding": "...",
    "evidence_type": "quantitative|qualitative|mixed",
    "strength": "strong|moderate|weak",
    "data_points": ["..."],
    "context": "...",
    "limitations": "..."
  }}
]

If no relevant evidence is found, return an empty array: []"""

    try:
        result = call_nova_pro(
            prompt,
            system_prompt=(
                "You are a rigorous evidence extraction specialist. Extract only "
                "evidence that is directly relevant to the research question. "
                "Be precise about evidence strength and always note limitations."
            ),
            max_tokens=3000,
            temperature=0.2,
        )
    except Exception as e:
        return json.dumps({"error": f"Evidence extraction failed: {e}"})

    try:
        from app.services.llm import parse_json_response
        evidence_list = parse_json_response(result)
        if not isinstance(evidence_list, list):
            evidence_list = [evidence_list]
    except (json.JSONDecodeError, Exception):
        return json.dumps({
            "research_question": research_question,
            "raw_analysis": result,
            "note": "Could not parse as structured evidence; raw analysis provided.",
        })

    return json.dumps({
        "research_question": research_question,
        "evidence_count": len(evidence_list),
        "evidence": evidence_list,
    })
