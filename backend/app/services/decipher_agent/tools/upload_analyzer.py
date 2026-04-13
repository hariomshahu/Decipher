"""
Upload analyzer tool -- processes user-uploaded documents and extracts
key findings relevant to the user's question.
"""

from __future__ import annotations

import json

from app.services.file_processing import fetch_upload_from_s3
from app.services.llm import call_nova_pro, estimate_tokens


def upload_analyzer(tool_input: dict) -> str:
    """Analyze a user-uploaded document."""
    file_id = tool_input.get("file_id", "")
    question = tool_input.get("question", "Summarize the key findings")
    user_id = tool_input.get("user_id", "anonymous")

    if not file_id:
        return json.dumps({"error": "'file_id' is required"})

    upload_data = fetch_upload_from_s3(user_id, file_id)
    if not upload_data:
        return json.dumps({
            "error": f"Could not find uploaded file: {file_id}",
            "file_id": file_id,
        })

    filename = upload_data.get("filename", "unknown")
    text_content = upload_data.get("text_content", "")
    num_pages = upload_data.get("num_pages", 0)

    if not text_content:
        return json.dumps({
            "error": "Uploaded file has no extractable text content",
            "file_id": file_id,
            "filename": filename,
        })

    token_est = estimate_tokens(text_content)
    if token_est > 60_000:
        text_content = text_content[:240_000]

    prompt = f"""Analyze this uploaded document and answer the following question:

**Question:** {question}

**Document:** {filename} ({num_pages} pages)

**Content:**
{text_content}

Provide:
1. **Document Summary**: Brief overview of what this document is about
2. **Answer to Question**: Direct response to the user's question
3. **Key Findings**: The most important findings relevant to the question
4. **Data & Evidence**: Specific data points, statistics, or evidence
5. **Recommendations**: Any actionable recommendations from the document"""

    try:
        analysis = call_nova_pro(
            prompt,
            system_prompt=(
                "You are an expert document analyst. Provide thorough, accurate "
                "analysis directly from the document content. Cite specific sections."
            ),
            max_tokens=3000,
            temperature=0.3,
        )
    except Exception as e:
        return json.dumps({
            "error": f"Upload analysis failed: {e}",
            "file_id": file_id,
            "filename": filename,
        })

    return json.dumps({
        "file_id": file_id,
        "filename": filename,
        "num_pages": num_pages,
        "analysis": analysis,
    })
