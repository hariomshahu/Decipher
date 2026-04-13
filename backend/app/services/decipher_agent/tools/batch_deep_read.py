"""
Batch document deep-read: fetches multiple documents from S3 in parallel
and analyzes them together in a single LLM call.

Much faster than N individual deep-reads (~8s vs ~55s for 10 docs).
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.services.file_processing import fetch_full_document_from_s3
from app.services.llm import call_nova_pro, estimate_tokens

MAX_DOCS = 10
MAX_CHARS_PER_DOC = 25_000
TOTAL_BUDGET_CHARS = 200_000


def _fetch_one(s3_key: str) -> tuple[str, str | None]:
    """Fetch a single document from S3. Returns (s3_key, text_or_None)."""
    try:
        text = fetch_full_document_from_s3(s3_key)
        return s3_key, text
    except Exception as e:
        sys.stderr.write(f"[batch_deep_read] Failed to fetch {s3_key}: {e}\n")
        return s3_key, None


def batch_deep_read(s3_keys: list[str], focus: str) -> str:
    """
    Fetch up to MAX_DOCS documents from S3 in parallel, then analyze
    all of them together in a single LLM call.

    Args:
        s3_keys: List of S3 keys to fetch (will take first MAX_DOCS unique)
        focus: The user's query / analysis focus

    Returns:
        JSON string with per-document analyses
    """
    unique_keys = list(dict.fromkeys(s3_keys))[:MAX_DOCS]

    if not unique_keys:
        return json.dumps({"error": "No documents to analyze"})

    fetched: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_one, key): key for key in unique_keys}
        for future in as_completed(futures):
            s3_key, text = future.result()
            if text:
                fetched[s3_key] = text

    if not fetched:
        return json.dumps({
            "error": "Could not retrieve any documents",
            "attempted": len(unique_keys),
        })

    doc_sections = []
    chars_used = 0
    for s3_key, text in fetched.items():
        remaining = TOTAL_BUDGET_CHARS - chars_used
        if remaining <= 0:
            break
        truncated = text[:min(MAX_CHARS_PER_DOC, remaining)]
        chars_used += len(truncated)
        doc_sections.append(
            f"--- DOCUMENT: {s3_key} ---\n{truncated}\n--- END ---"
        )

    combined_text = "\n\n".join(doc_sections)
    token_est = estimate_tokens(combined_text)

    analysis_prompt = f"""You are analyzing {len(doc_sections)} documents from the USAID knowledge base.
Focus area: {focus}

{combined_text}

For EACH document, provide:
1. **Title & Type**: Document title, type (evaluation, report, assessment, etc.)
2. **Key Findings**: The 3-5 most relevant findings related to "{focus}"
3. **Evidence & Data**: Specific statistics, outcomes, and data points
4. **Recommendations**: Concrete action items or policy recommendations
5. **Context**: Countries, regions, implementing organizations, time period

After all individual analyses, provide a **Cross-Document Synthesis** section that identifies:
- Common themes across documents
- Strongest evidence-backed interventions
- Evidence gaps or contradictions

Be specific and data-driven. Cite document names when referencing findings."""

    try:
        analysis = call_nova_pro(
            analysis_prompt,
            system_prompt=(
                "You are an expert document analyst specializing in international "
                "development. Extract and structure the most relevant information "
                "from multiple documents efficiently. Be thorough but concise."
            ),
            max_tokens=6000,
            temperature=0.3,
        )
    except Exception as e:
        sys.stderr.write(f"[batch_deep_read] LLM analysis failed: {e}\n")
        return json.dumps({
            "error": f"Batch analysis failed: {e}",
            "documents_fetched": len(fetched),
        })

    return json.dumps({
        "documents_analyzed": len(doc_sections),
        "documents_requested": len(unique_keys),
        "documents_fetched": len(fetched),
        "total_chars": chars_used,
        "estimated_tokens": token_est,
        "focus": focus,
        "analysis": analysis,
        "s3_keys_analyzed": list(fetched.keys()),
    })
