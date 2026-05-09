"""
Intervention finder tool -- searches the knowledge base for evidence
on what interventions work in a given area, cross-referencing sources.
"""

from __future__ import annotations

import json

from app.services.decipher_agent.retrieval_utils import cached_hybrid_search
from app.services.llm import call_nova_pro


def intervention_finder(tool_input: dict) -> str:
    """Find evidence-backed interventions for a given area and context."""
    area = tool_input.get("area", "")
    if not area:
        return json.dumps({"error": "'area' is required"})

    context = tool_input.get("context", "")
    outcome = tool_input.get("outcome", "")

    search_queries = [
        f"effective interventions {area} {context}",
        f"what works {area} {outcome}" if outcome else f"evidence {area} impact",
        f"best practices {area} program evaluation",
    ]

    all_chunks: list[dict] = []
    for q in search_queries:
        # cached_hybrid_search shares results with knowledge_base_search
        # for identical (query, filters) pairs within the same conversation
        # window, so the three-pass strategy here doesn't redo work the
        # agent already paid for.
        results = cached_hybrid_search(q, top_k=30)
        all_chunks.extend(results)

    seen: set[str] = set()
    unique_chunks: list[dict] = []
    for chunk in all_chunks:
        cid = chunk.get("id", chunk.get("text", "")[:150])
        if cid not in seen:
            seen.add(cid)
            unique_chunks.append(chunk)

    top_chunks = unique_chunks[:20]

    if not top_chunks:
        return json.dumps({
            "area": area,
            "interventions": [],
            "note": "No relevant documents found in the knowledge base.",
        })

    evidence_text = ""
    for i, chunk in enumerate(top_chunks):
        meta = chunk.get("metadata", {})
        title = meta.get("title", meta.get("doc_name", "Unknown"))
        text = meta.get("text", chunk.get("text", ""))
        evidence_text += f"\n[Source {i+1}: {title}]\n{text[:500]}\n"

    analysis_prompt = f"""Based on the following evidence from USAID and development documents, identify what interventions work for:

Area: {area}
Context: {context or 'General'}
Desired Outcome: {outcome or 'Improved development outcomes'}

Evidence from knowledge base:
{evidence_text}

Provide a structured analysis:

1. **Effective Interventions** (ranked by evidence strength):
   For each intervention, provide:
   - Name/description
   - Evidence strength (Strong/Moderate/Emerging)
   - Key findings from the evidence
   - Context factors that affect success
   - Source documents

2. **Cross-cutting Findings**: Common themes across the evidence

3. **Context Dependencies**: When/where interventions work best

4. **Evidence Gaps**: Areas where more research is needed

Return your analysis as structured text."""

    try:
        analysis = call_nova_pro(
            analysis_prompt,
            system_prompt=(
                "You are an evidence synthesis expert specializing in international "
                "development interventions. Analyze source material critically and "
                "distinguish between strong and weak evidence."
            ),
            max_tokens=3500,
            temperature=0.3,
        )
    except Exception as e:
        return json.dumps({"error": f"Intervention analysis failed: {e}"})

    source_titles = []
    for chunk in top_chunks[:10]:
        meta = chunk.get("metadata", {})
        title = meta.get("title", meta.get("doc_name", "Unknown"))
        if title not in source_titles:
            source_titles.append(title)

    return json.dumps({
        "area": area,
        "context": context,
        "outcome": outcome,
        "analysis": analysis,
        "sources_consulted": source_titles[:8],
        "total_evidence_chunks": len(unique_chunks),
    })
