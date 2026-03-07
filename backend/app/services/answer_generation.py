"""
Answer generation: three paths (conversational, general_knowledge, document_specific).

Each public function is a generator that yields dicts ready to be serialised as
SSE ``data: {...}`` events.
"""

from __future__ import annotations

import json
import re
import sys
import time
from typing import Generator

from app.config import settings
from app.services.llm import call_nova_pro, parse_json_response
from app.services.history import manage_conversation_history
from app.services.classification import (
    classify_query,
    detect_asking_for_more,
    detect_citation_exclusion,
    extract_geographic_context,
    expand_general_knowledge_query,
    expand_query_with_history,
    get_previously_shown_sources,
    is_follow_up_query,
)
from app.services.retrieval import extract_filters, hybrid_search, format_filters_info
from app.services.file_processing import (
    fetch_upload_from_s3,
    generate_presigned_url,
    fetch_full_document_from_s3,
    _upload_s3_key,
)

SSE = dict  # type alias for clarity


def _followup_questions(query: str, response: str, context_label: str = "") -> list[str]:
    """Generate 3 follow-up questions from a Q&A exchange."""
    prompt = f"""Based on the following question and answer{context_label}, generate 3 concise, relevant follow-up questions.

Original Question: {query}

Answer Provided:
{response}

Generate 3 follow-up questions that help explore the topic further. Return ONLY a JSON array: ["question 1", "question 2", "question 3"]"""
    try:
        parsed = parse_json_response(
            call_nova_pro(
                prompt,
                system_prompt="Return only valid JSON array with exactly 3 questions.",
                max_tokens=200,
                temperature=0.7,
            )
        )
        if isinstance(parsed, list) and len(parsed) >= 3:
            return parsed[:3]
    except Exception as e:
        sys.stderr.write(f"Error generating follow-up questions: {e}\n")
        sys.stderr.flush()
    return []


def _remap_citations(response: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Re-number citations in *response* to match filtered *sources* list."""
    cited_matches = re.findall(r"\[(\d+)\]", response)
    cited_nums = [int(n) for n in cited_matches] if cited_matches else []

    old_to_new: dict[int, int] = {}
    for i, src in enumerate(sources):
        old_to_new[src["id"]] = i + 1
        src["id"] = i + 1

    if old_to_new:
        def _replace(m: re.Match) -> str:
            old = int(m.group(1))
            return f"[{old_to_new[old]}]" if old in old_to_new else m.group(0)
        response = re.sub(r"\[(\d+)\]", _replace, response)

    return response, sources


# ---------------------------------------------------------------------------
# 1. Uploaded-file-only answer (RAG not helpful)
# ---------------------------------------------------------------------------

def _generate_uploaded_only(
    query: str,
    history: list[dict],
    uploaded_files: list[dict],
    uploaded_content: list[str],
) -> Generator[SSE, None, None]:
    yield {"type": "status", "message": "Knowledge base not relevant - using uploaded document only"}

    combined_content = "\n\n---\n\n".join(uploaded_content)
    _, _, history_text = manage_conversation_history(history, max_recent=5, max_tokens=1000)
    history_section = f"{history_text}\n\n" if history_text.strip() else ""

    yield {"type": "status", "message": "Generating answer from uploaded document..."}

    answer_prompt = f"""{history_section}User Question: {query}

Uploaded Document Content:
{combined_content}

Please answer the user's question based on the uploaded document content above. Provide a comprehensive answer using only the information from the uploaded document(s). If the question cannot be answered from the document, say so clearly.

Answer:"""

    response = call_nova_pro(
        answer_prompt,
        system_prompt="You are a helpful assistant. Answer questions based on the uploaded document content provided. Use only information from the uploaded documents.",
        max_tokens=2048,
        temperature=0.4,
    )

    sources = []
    for i, uf in enumerate(uploaded_files, 1):
        sources.append({
            "id": i,
            "title": uf.get("filename", "Uploaded Document"),
            "excerpt": uf.get("text_content", "")[:200] if "text_content" in uf else "",
            "score": 1.0,
            "s3_key": uf.get("s3_key"),
            "url": generate_presigned_url(uf.get("s3_key"), bucket=settings.upload_bucket) if uf.get("s3_key") else None,
        })

    yield {"type": "answer", "content": response, "sources": sources}

    yield {"type": "status", "message": "Generating follow-up questions..."}
    fqs = _followup_questions(query, response, " about an uploaded document")
    if fqs:
        yield {"type": "followup_questions", "questions": fqs}

    yield {"type": "done"}


# ---------------------------------------------------------------------------
# 2. Conversational answer
# ---------------------------------------------------------------------------

def generate_conversational(
    query: str,
    history: list[dict],
) -> Generator[SSE, None, None]:
    yield {"type": "status", "message": "Responding..."}

    _, _, history_context = manage_conversation_history(history, max_recent=3, max_tokens=500)
    history_section = f"{history_context}\n\n" if history_context else ""

    prompt = f"""{history_section}User: {query}

Respond naturally to this message. If it's a follow-up question or refers to previous conversation, use the conversation history above to understand the context. Keep responses brief and warm."""

    response = call_nova_pro(
        prompt,
        system_prompt="""You are a helpful, friendly assistant with access to comprehensive knowledge about USAID programs, projects, and development efforts worldwide.

When users ask what you can help with or what you know about, mention that you have extensive knowledge of USAID's work including:
- Development programs and projects across various countries
- Health, education, and humanitarian initiatives
- Reports, evaluations, and impact assessments
- Country-specific programs and interventions

Respond naturally to greetings and conversational messages. If the user asks a follow-up question, use the conversation history to understand what they're referring to.""",
        max_tokens=150,
        temperature=0.7,
    )

    yield {"type": "answer", "content": response, "sources": []}

    yield {"type": "status", "message": "Generating follow-up questions..."}
    fq_prompt = f"""Based on this conversational exchange, generate 3 helpful follow-up questions.

User Message: {query}
Assistant Response: {response}

Generate 3 questions that help the user explore USAID programs or get started. Return ONLY a JSON array: ["question 1", "question 2", "question 3"]"""
    try:
        parsed = parse_json_response(
            call_nova_pro(fq_prompt, system_prompt="Return only valid JSON array with exactly 3 questions.", max_tokens=200, temperature=0.7)
        )
        if isinstance(parsed, list) and len(parsed) >= 3:
            yield {"type": "followup_questions", "questions": parsed[:3]}
    except Exception as e:
        sys.stderr.write(f"Error generating follow-up questions: {e}\n")
        sys.stderr.flush()

    yield {"type": "done"}


# ---------------------------------------------------------------------------
# 3. General knowledge answer
# ---------------------------------------------------------------------------

def generate_general_knowledge(
    query: str,
    history: list[dict],
    exclude_citations: bool,
) -> Generator[SSE, None, None]:
    yield {"type": "status", "message": "Searching for relevant information..."}

    expanded_query = expand_general_knowledge_query(query, history)

    _, _, history_context = manage_conversation_history(
        history, max_recent=5, max_tokens=1000
    ) if history else (None, None, None)
    history_section = f"{history_context}\n\n" if history_context else ""

    filters = extract_filters(expanded_query)
    fi = format_filters_info(filters)
    if fi:
        yield {"type": "status", "message": f"Extracted filters: {fi}"}

    chunks = hybrid_search(expanded_query, filters=filters, top_k=20)
    yield {"type": "status", "message": f"Retrieved {len(chunks)} document chunks from RAG system"}
    yield {"type": "status", "message": "Generating answer..."}

    use_document_context = False
    num_sources = 0
    if chunks:
        top_score = chunks[0].get("score", 0)
        sys.stderr.write(f"GENERAL_KNOWLEDGE query '{query}': top_score={top_score}, threshold=0.45\n")
        sys.stderr.flush()
        if top_score > 0.45:
            use_document_context = True

    if chunks and use_document_context:
        context = "\n\n".join(c.get("text", "")[:500] for c in chunks[:10])

        unique_sources_temp: dict[str, dict] = {}
        for c in chunks[:15]:
            meta = c.get("metadata", {})
            s3_key = meta.get("s3_key")
            title = meta.get("title", "Unknown")
            dk = s3_key or title
            if dk not in unique_sources_temp:
                unique_sources_temp[dk] = {"id": len(unique_sources_temp) + 1, "title": title, "score": c.get("score", 0)}
            elif c.get("score", 0) > unique_sources_temp[dk]["score"]:
                unique_sources_temp[dk]["score"] = c.get("score", 0)

        sources_list = sorted(unique_sources_temp.values(), key=lambda x: x["score"], reverse=True)
        source_mapping = "\n".join(f"[{s['id']}] {s['title']}" for s in sources_list)
        num_sources = len(sources_list)
        query_to_use = expanded_query if expanded_query != query else query

        if exclude_citations:
            citation_rules = "- DO NOT include any source citations in your answer\n- Do NOT use [1], [2], [3] or any citation format\n- Answer naturally without any citations or references"
        else:
            citation_rules = (
                f"- ONLY cite sources [1] through [{num_sources}] if they contain highly relevant information\n"
                "- ONLY use the source numbers [1], [2], etc. that match the sources listed above\n"
                "- DO NOT invent source citations - only cite sources that exist in the list above\n"
                "- If the document context is not highly relevant, answer from general knowledge WITHOUT citations"
            )

        final_prompt = f"""{history_section}Current Question: {query_to_use}

IMPORTANT: This question may be a follow-up to the previous conversation. Use the conversation history above to understand the full context. If the question refers to topics from the previous conversation (like "explain X" where X was mentioned before, or mentions of "it", "its", "they", "this", "that"), use the conversation history to understand what is being referenced.

This is a GENERAL KNOWLEDGE question. Answer primarily from general knowledge. The document context below may contain some relevant information, but DO NOT force USAID or organization-specific context if the question is about general concepts.

Answer this question naturally and conversationally. If the question is a follow-up, make sure your answer connects to the previous conversation topics.

Optional Context from Documents (use only if highly relevant):
{context}

Available Sources:
{source_mapping}

CRITICAL RULES:
- This is a GENERAL KNOWLEDGE question - answer from general knowledge first
- DO NOT force USAID or organization-specific context for general concepts
- NEVER make up citations like "American Psychiatric Association (2013)" or other academic citations
- If the question is a follow-up, use the conversation history to understand the context
{citation_rules}

Provide a clear, natural answer that addresses the question. Focus on general knowledge unless the documents contain highly relevant information."""
    else:
        query_to_use = expanded_query if expanded_query != query else query
        citation_note = "Do NOT include any source citations. Answer from general knowledge only."

        final_prompt = f"""{history_section}Current Question: {query_to_use}

IMPORTANT: This question may be a follow-up to the previous conversation. Use the conversation history above to understand the full context.

Provide a COMPREHENSIVE, DETAILED, and WELL-STRUCTURED explanation from general knowledge. Your answer should:

1. **Direct Answer**: Start with a clear, concise definition or explanation (2-3 sentences)
2. **Core Concepts**: Explain the fundamental concepts, principles, and key components (3-5 paragraphs)
3. **How It Works**: Describe the mechanisms, processes, or underlying principles in detail (2-3 paragraphs)
4. **Types/Categories**: If applicable, explain different types, categories, or approaches (2-3 paragraphs)
5. **Real-World Applications**: Provide concrete examples and use cases (2-3 paragraphs)
6. **Key Benefits & Limitations**: Discuss advantages and potential drawbacks (1-2 paragraphs)
7. **Related Concepts**: Mention related topics or concepts that connect to this topic (1 paragraph)

If the question refers to previous conversation topics (using pronouns like "it", "its", "they", "this", "that" or phrases like "tell me more", "explain X more", "explain X"), use the conversation history above to understand what is being referenced and provide a contextual answer that connects to the previous discussion.

Use clear headings, bullet points, and structured formatting to make the answer easy to read. Be thorough and educational - aim for 800-1200 words of comprehensive content.

{citation_note}"""

    if exclude_citations:
        citation_system_rules = "- DO NOT include any source citations in your answer\n- Do NOT use [1], [2], [3] or any citation format\n- Answer naturally without any citations or references"
    else:
        citation_system_rules = (
            f"- ONLY cite sources [1] through [{num_sources if chunks else 0}] if they are listed in the prompt\n"
            '- NEVER make up academic citations like "American Psychiatric Association" or "National Institute of Mental Health"\n'
            "- NEVER invent source citations - only use source numbers that exist in the prompt\n"
            "- If no sources are provided or they're not relevant, answer from general knowledge without citations"
        )

    response = call_nova_pro(
        final_prompt,
        system_prompt=f"""You are an expert educator and explainer. Provide comprehensive, detailed, and well-structured explanations.

Your responses should be:
- **Comprehensive**: Cover all important aspects of the topic
- **Detailed**: Go deep into concepts, mechanisms, and applications
- **Well-Structured**: Use clear headings, sections, and formatting
- **Educational**: Help the user truly understand the topic
- **Practical**: Include real-world examples and applications

Formatting Guidelines:
- Use markdown headings (##, ###) for major sections
- Use bullet points for lists
- Use **bold** for emphasis on key terms
- Use clear paragraphs for explanations

Citation Rules:
{citation_system_rules}
- If the question refers to previous conversation, use the conversation history in the prompt to understand the context""",
        max_tokens=2000,
        temperature=0.7,
    )

    # Build filtered sources
    if use_document_context and chunks:
        unique_sources: dict[str, dict] = {}
        for c in chunks[:15]:
            meta = c.get("metadata", {})
            s3_key = meta.get("s3_key")
            title = meta.get("title", "Unknown")
            dk = s3_key or title
            if dk not in unique_sources:
                unique_sources[dk] = {
                    "id": len(unique_sources) + 1, "title": title,
                    "excerpt": c.get("text", "")[:200], "score": c.get("score", 0),
                    "s3_key": s3_key, "url": generate_presigned_url(s3_key) if s3_key else None,
                }
            elif c.get("score", 0) > unique_sources[dk]["score"]:
                unique_sources[dk]["score"] = c.get("score", 0)
                unique_sources[dk]["excerpt"] = c.get("text", "")[:200]

        sources = sorted(unique_sources.values(), key=lambda x: x["score"], reverse=True)
        for i, s in enumerate(sources):
            s["id"] = i + 1

        cited_nums = [int(n) for n in re.findall(r"\[(\d+)\]", response)]
        if cited_nums:
            cited = [s for s in sources if s["id"] in cited_nums]
            additional = [s for s in sources if s["id"] not in cited_nums and s["score"] > 0.4]
            filtered_sources = cited + additional
        else:
            if sources and sources[0]["score"] > 0.35:
                filtered_sources = [s for s in sources if s["score"] > 0.3]
            else:
                filtered_sources = []
    else:
        filtered_sources = []

    response, filtered_sources = _remap_citations(response, filtered_sources)
    yield {"type": "answer", "content": response, "sources": filtered_sources}

    yield {"type": "status", "message": "Generating follow-up questions..."}
    fqs = _followup_questions(query, response)
    if fqs:
        yield {"type": "followup_questions", "questions": fqs}

    yield {"type": "done"}


# ---------------------------------------------------------------------------
# 4. Document-specific (full RAG pipeline)
# ---------------------------------------------------------------------------

def generate_document_specific(
    query: str,
    history: list[dict],
    uploaded_files: list[dict],
    exclude_citations: bool,
) -> Generator[SSE, None, None]:
    expanded_query = query
    asking_for_more = detect_asking_for_more(query)
    previously_shown_sources: set[str] = set()
    uploaded_files_present = bool(uploaded_files)

    if asking_for_more and history:
        previously_shown_sources = get_previously_shown_sources(history)

    if history and is_follow_up_query(query, history):
        expanded_query = expand_query_with_history(query, history)

    # Step 1: Hybrid retrieval
    yield {"type": "status", "message": "Searching across 100K+ documents..."}
    time.sleep(0.1)

    enhanced_query = expanded_query
    if uploaded_files_present:
        previews = []
        for uf in uploaded_files:
            content = uf.get("text_content", "")
            if content:
                previews.append(content[:2000] + ("..." if len(content) > 2000 else ""))
        if previews:
            enhanced_query = f"{expanded_query}\n\n[Context from uploaded document: {' '.join(previews)[:1000]}...]"

    filters = extract_filters(expanded_query)
    fi = format_filters_info(filters)
    if fi:
        yield {"type": "status", "message": f"Extracted filters: {fi}"}
    else:
        yield {"type": "status", "message": "No specific filters extracted - searching all documents"}

    top_k_value = 200 if asking_for_more else 150
    chunks = hybrid_search(enhanced_query, filters=filters, top_k=top_k_value)
    yield {"type": "status", "message": f"Retrieved {len(chunks)} document chunks from RAG system"}

    if not chunks and filters:
        yield {"type": "status", "message": "Expanding search without filters..."}
        top_k_fb = 200 if asking_for_more else 150
        chunks = hybrid_search(query, filters=None, top_k=top_k_fb)

    yield {"type": "status", "message": f"Found {len(chunks)} documents - analyzing relevance..."}

    if not chunks:
        yield {
            "type": "answer",
            "content": (
                "I could not find any relevant documents for your query. This might be because:\n"
                "1. The topic is not covered in the USAID document database\n"
                "2. Try rephrasing your question\n"
                "3. Try using different keywords"
            ),
            "sources": [],
        }
        yield {"type": "done"}
        return

    # Step 2: AI relevance filtering
    yield {"type": "status", "message": "AI evaluating document relevance..."}

    _, _, history_context = manage_conversation_history(history, max_recent=5, max_tokens=1000)
    history_section = f"{history_context}\n\n" if history_context else ""

    chunks_summary = "\n\n".join(
        f"Chunk ID: {i}\nScore: {c.get('score', 0):.4f}\n"
        f"Title: {c.get('metadata', {}).get('title', 'N/A')}\n"
        f"Excerpt: {c.get('text', '')[:300]}..."
        for i, c in enumerate(chunks)
    )

    uploaded_context_section = ""
    if uploaded_files_present:
        upl_parts = []
        for uf in uploaded_files:
            content = uf.get("text_content", "")
            if content:
                preview = content[:1000] + ("..." if len(content) > 1000 else "")
                upl_parts.append(f"Uploaded: {uf.get('filename', 'uploaded file')}\n{preview}")
        if upl_parts:
            uploaded_context_section = "\n\nUploaded Document Context:\n" + "\n\n---\n\n".join(upl_parts) + "\n\n"

    geographic_context = extract_geographic_context(query, history) if asking_for_more else ""

    if asking_for_more:
        geo_filter = (
            f"\n- CRITICAL: Only include chunks about {geographic_context.upper()} if the original query was about {geographic_context}. Exclude chunks about other countries/regions."
            if geographic_context
            else "\n- Maintain the same geographic/regional context as the original query - do not include programs from other countries."
        )
        relevance_instructions = (
            "IMPORTANT: The user is asking for MORE/ADDITIONAL information. This means:\n"
            "- They want to see programs/information that were NOT mentioned in previous answers\n"
            "- Be MORE inclusive - select 50-70+ chunks to ensure comprehensive coverage\n"
            "- Prioritize chunks that might contain different programs, initiatives, or perspectives\n"
            "- Include chunks even if they have slightly lower relevance scores (they might contain unique information)\n"
            f"- The goal is to find NEW information, not repeat what was already covered{geo_filter}\n"
            "- DO NOT include programs from other countries/regions - maintain the same geographic context"
        )
    else:
        relevance_instructions = 'IMPORTANT: For broad topics (like "children in Africa" or "health and education programs in Kenya"), select 40-60+ chunks. Only exclude chunks that are clearly irrelevant.'

    relevance_prompt = f"""You are analyzing document chunks to determine which are relevant for answering the user's question.

{history_section}Current Question: {query}
Original Query: {query}
Expanded Query (if applicable): {expanded_query if expanded_query != query else 'N/A'}{uploaded_context_section}

Document Chunks (Total: {len(chunks)}):
{chunks_summary}

Task: Identify ALL chunks that contain useful information to comprehensively answer the question.
Be VERY inclusive - we have a large context window (300K tokens), so include any chunks that provide:
- Direct answers to the question
- Related context and background information
- Statistics, examples, or case studies
- Regional or country-specific details mentioned in the query
- Historical context or comparisons
- Program details, outcomes, or evaluations

{relevance_instructions}
The goal is comprehensive coverage - it's better to include too many than miss important information.

Return JSON with chunk IDs.
Format: {{"relevant_chunk_ids": [0, 1, 5, 7, ...]}}
"""

    relevance_response = call_nova_pro(
        relevance_prompt,
        system_prompt="You are an expert at document retrieval. Be VERY inclusive and comprehensive - select all potentially relevant chunks. We have ample context capacity. Return only valid JSON.",
        max_tokens=1000,
        temperature=0.1,
    )

    sys.stderr.write(f"\n=== RELEVANCE RESPONSE ===\nQuery: {query}\nResponse: {relevance_response[:500]}\n=========================\n")
    sys.stderr.flush()

    try:
        relevance_data = parse_json_response(relevance_response)
        relevant_ids = relevance_data.get("relevant_chunk_ids", []) if isinstance(relevance_data, dict) else []
        if not relevant_ids:
            relevant_ids = list(range(min(50, len(chunks))))
    except Exception:
        relevant_ids = list(range(min(50, len(chunks))))

    relevant_chunks = [chunks[i] for i in relevant_ids if i < len(chunks)]

    unique_docs: set[str] = set()
    for c in relevant_chunks:
        meta = c.get("metadata", {})
        unique_docs.add(meta.get("s3_key") or meta.get("title", "Unknown"))

    yield {"type": "status", "message": f"AI analyzed {len(chunks)} chunks and selected {len(relevant_chunks)} relevant chunks from {len(unique_docs)} unique documents"}

    # Step 3: Full document fetching decision
    yield {"type": "status", "message": "Analyzing if full documents needed..."}

    chunks_for_decision = "\n\n".join(
        f"Chunk {i}: {c.get('text', '')[:300]}...\nSource: {c.get('metadata', {}).get('s3_key', 'unknown')}"
        for i, c in enumerate(relevant_chunks[:5])
    )

    full_doc_prompt = f"""Given this query and these relevant chunks, determine if you need complete documents for any of them.

Query: {query}

Relevant Chunks:
{chunks_for_decision}

Return JSON with document s3_keys that need full retrieval for comprehensive answer.
Format: {{"full_doc_s3_keys": ["path/to/doc1.pdf", "path/to/doc2.pdf"]}}

Only request full documents if chunks lack critical context. Return empty array if chunks are sufficient.
"""

    full_documents: dict[str, str] = {}
    try:
        full_doc_data = parse_json_response(
            call_nova_pro(full_doc_prompt, system_prompt="You are an expert at determining when full document context is needed. Return only valid JSON.", temperature=0.2)
        )
        s3_keys_needed = full_doc_data.get("full_doc_s3_keys", []) if isinstance(full_doc_data, dict) else []
        if s3_keys_needed:
            yield {"type": "status", "message": f"Fetching {len(s3_keys_needed)} full documents..."}
            for sk in s3_keys_needed[:3]:
                doc_text = fetch_full_document_from_s3(sk)
                if doc_text:
                    full_documents[sk] = doc_text
    except Exception as e:
        sys.stderr.write(f"WARNING: Failed to parse full document request JSON: {e}\n")
        sys.stderr.flush()

    # Step 4: Build context
    yield {"type": "status", "message": "Building comprehensive context..."}

    MAX_CONTEXT_CHARS = 240000 * 4
    context_parts: list[str] = []
    current_chars = 0

    for uf in uploaded_files:
        if "text_content" in uf and current_chars < MAX_CONTEXT_CHARS:
            part = f"[Uploaded: {uf['filename']}]:\n{uf['text_content'][:10000]}"
            context_parts.append(part)
            current_chars += len(part)

    for i, c in enumerate(relevant_chunks):
        src_text = f"[Source {i + 1}]: {c.get('text', '')}"
        if current_chars + len(src_text) < MAX_CONTEXT_CHARS:
            context_parts.append(src_text)
            current_chars += len(src_text)
        else:
            break

    for sk, dt in full_documents.items():
        part = f"[Full Document - {sk}]:\n{dt[:20000]}"
        if current_chars + len(part) < MAX_CONTEXT_CHARS:
            context_parts.append(part)
            current_chars += len(part)

    context = "\n\n---\n\n".join(context_parts)
    approx_tokens = current_chars // 4
    yield {"type": "status", "message": f"Context ready (~{approx_tokens:,} tokens, {len(context_parts)} sources)"}

    # Build unique sources list
    unique_sources: dict[str, dict] = {}
    for c in relevant_chunks:
        meta = c.get("metadata", {})
        s3_key = meta.get("s3_key")
        title = meta.get("title", "Unknown")
        dk = s3_key or title
        if dk not in unique_sources:
            unique_sources[dk] = {
                "id": len(unique_sources) + 1, "title": title,
                "excerpt": c.get("text", "")[:200], "score": c.get("score", 0),
                "s3_key": s3_key,
                "url": generate_presigned_url(s3_key) if s3_key else None,
                "chunk_count": 1,
            }
        else:
            if c.get("score", 0) > unique_sources[dk]["score"]:
                unique_sources[dk]["score"] = c.get("score", 0)
                unique_sources[dk]["excerpt"] = c.get("text", "")[:200]
            unique_sources[dk]["chunk_count"] += 1

    sources = sorted(unique_sources.values(), key=lambda x: x["score"], reverse=True)
    for i, s in enumerate(sources):
        s["id"] = i + 1
        if s.get("chunk_count", 1) > 1:
            s["note"] = f"({s['chunk_count']} relevant sections from this document)"

    source_mapping = "\n".join(f"[Source {s['id']}] {s['title']}" for s in sources)
    num_unique_sources = len(sources)

    # Generate final answer
    recent_msgs, summary, history_text = manage_conversation_history(
        history, max_recent=8, max_tokens=settings.max_history_tokens
    )
    history_section = f"{history_text}\n\n" if history_text.strip() else ""

    if asking_for_more:
        geo_note = (
            f"\n- CRITICAL: Maintain geographic context - focus on programs in {geographic_context.upper()} only. Do NOT include programs from other countries."
            if geographic_context
            else "\n- CRITICAL: Maintain the same geographic/regional context as the original query. Do NOT include programs from other countries or regions."
        )
        more_instruction = (
            "\nCRITICAL: The user is asking for MORE/ADDITIONAL information. This means:\n"
            "- Focus on programs, initiatives, or information that were NOT already covered in the previous conversation\n"
            "- Prioritize NEW and DIFFERENT programs/information over repeating what was already mentioned\n"
            "- If the previous answer covered certain programs, now focus on OTHER programs or ADDITIONAL details\n"
            "- Be comprehensive and include as many different programs/initiatives as possible\n"
            f"- Cite many sources (15-25+) to show comprehensive coverage of different programs{geo_note}\n"
        )
    else:
        more_instruction = ""

    if exclude_citations:
        citation_instructions = (
            "CRITICAL: DO NOT include any source citations in your answer.\n"
            "- Do NOT use [1], [2], [3] or any citation format\n"
            "- Do NOT mention source numbers or document references\n"
            "- Answer naturally without any citations or references\n"
            "- Use the information from the sources but do not cite them"
        )
    else:
        citation_instructions = (
            f"5. ALWAYS cite sources using [X] format where X is the number from the list above (1 to {num_unique_sources})\n"
            "   - Use [1], [2], [3] etc. NOT [Source 1] or [Source 2]\n"
            "   - Keep citations short and inline: [1] [2] [3]\n"
            "   - Cite sources frequently throughout your answer - aim to cite 8-15+ different sources\n"
            f"6. ONLY cite sources that exist in the list above - do NOT use ranges like [1-10] or cite non-existent source numbers\n"
            f"9. NEVER make up source citations - only use [1], [2], etc. up to [{num_unique_sources}]\n"
            "11. DO NOT include source citations in your final summary/conclusion paragraph - only cite sources in the body paragraphs\n"
            f"\nIMPORTANT:\n"
            f"- You have {num_unique_sources} unique source documents. Only cite sources 1 through {num_unique_sources} using [1], [2], [3] format.\n"
            "- Do not use ranges or cite sources that don't exist.\n"
            "- Do not include citations in your final summary paragraph."
        )

    final_prompt = f"""Answer this question comprehensively and in DETAIL using the information from the provided context sources.

{history_section}Current Question: {query}
{more_instruction}
IMPORTANT: If the question contains pronouns (it, its, they, them, this, that) or references like "the program", "the report", "its achievements", etc., these refer to topics discussed in the previous conversation above. Use the previous conversation context to understand what is being referenced.

Context Sources ({len(context_parts)} document sections from {num_unique_sources} unique documents):
{context}

Available Source Documents:
{source_mapping}

INSTRUCTIONS FOR COMPREHENSIVE ANSWER:
1. You have information from {num_unique_sources} unique documents with {len(context_parts)} relevant sections - USE THEM ALL to provide a DETAILED, COMPREHENSIVE answer
2. Synthesize information from MULTIPLE sources to give a complete, well-rounded answer
3. Provide DETAILED explanations:
   - Include specific program names, dates, locations, and outcomes
   - Mention key statistics, metrics, and quantitative data when available
   - Describe program components, activities, and implementation details
   - Explain impacts, results, and achievements in detail
   - Include background context and historical information
   - Compare and contrast different programs or approaches when relevant
4. Structure your answer with clear sections when appropriate (e.g., "Health Programs", "Education Programs", "Key Achievements", etc.)
{citation_instructions}
7. Answer naturally and conversationally, synthesizing insights from the provided sources
8. ONLY use information from the context sources - DO NOT use external knowledge
10. DO NOT invent document names, reports, or organizations not present in the context

- BE COMPREHENSIVE: Use information from many different sources to provide a detailed, thorough answer.

Answer the question now with comprehensive detail:"""

    if exclude_citations:
        citation_sys = (
            "- CRITICAL: DO NOT include any source citations in your answer\n"
            "- Do NOT use [1], [2], [3] or any citation format\n"
            "- Do NOT mention source numbers or document references\n"
            "- Answer naturally without any citations or references\n"
            "- Use the information from the sources but do not cite them"
        )
    else:
        citation_sys = (
            f"- Aim to cite 8-15+ different sources throughout your answer to show comprehensive coverage\n"
            f"- Cite sources using [X] format where X is a number from 1 to {num_unique_sources} ONLY (e.g., [1], [2], [3])\n"
            "- NEVER use [Source X] format - always use short format [X]\n"
            "- NEVER use source ranges like [1-10] - always cite individual sources like [1] [2] [3]\n"
            f"- ONLY cite sources that exist (1 to {num_unique_sources}) - never make up source numbers\n"
            "- Do NOT include source citations in your final summary/conclusion paragraph"
        )

    if asking_for_more:
        geo_warn = (
            f"\n- CRITICAL GEOGRAPHIC CONTEXT: The original query was about {geographic_context.upper()}. ONLY include programs, initiatives, and information about {geographic_context.upper()}. DO NOT include programs from other countries (Egypt, Bangladesh, Mozambique, etc.) even if they are similar programs."
            if geographic_context
            else "\n- CRITICAL: Maintain the same geographic/regional context as the original query. Do NOT include programs from other countries or regions."
        )
        system_instruction = (
            f"You are a USAID document assistant with access to {num_unique_sources} unique document sources. The user is asking for MORE/ADDITIONAL information.\n\n"
            f"CRITICAL: Focus on NEW programs, initiatives, or information that were NOT already covered in previous answers. Prioritize DIFFERENT and ADDITIONAL content over repeating what was mentioned before.{geo_warn}\n\n"
            "Your role is to:\n"
            "- Synthesize information from MULTIPLE provided sources to give COMPREHENSIVE, DETAILED answers\n"
            "- Focus on NEW and DIFFERENT programs/information, not repeating previous answers\n"
            "- Use ALL available context sources to provide detailed, well-rounded responses with extensive information\n"
            "- Include specific details: program names, dates, locations, statistics, outcomes, and implementation details\n"
            "- Structure answers clearly with sections when appropriate\n"
            f"{citation_sys}\n"
            "- ONLY use information from the provided context - never use external knowledge\n"
            "- Never fabricate document names, organizations, or citations\n"
            "- Be confident in using the provided sources - they contain valuable information\n"
            f"- Provide DETAILED explanations, not brief summaries\n"
            f"- Prioritize NEW information over repeating what was already covered{geo_warn}"
        )
    else:
        system_instruction = (
            f"You are a USAID document assistant with access to {num_unique_sources} unique document sources. Your role is to:\n"
            "- Synthesize information from MULTIPLE provided sources to give COMPREHENSIVE, DETAILED answers\n"
            "- Use ALL available context sources to provide detailed, well-rounded responses with extensive information\n"
            "- Include specific details: program names, dates, locations, statistics, outcomes, and implementation details\n"
            "- Structure answers clearly with sections when appropriate\n"
            f"{citation_sys}\n"
            "- ONLY use information from the provided context - never use external knowledge\n"
            "- Never fabricate document names, organizations, or citations\n"
            "- Be confident in using the provided sources - they contain valuable information\n"
            "- Provide DETAILED explanations, not brief summaries"
        )

    final_response = call_nova_pro(final_prompt, system_prompt=system_instruction, max_tokens=4000, temperature=0.4)

    # Filter sources
    cited_nums = [int(n) for n in re.findall(r"\[(\d+)\]", final_response)]

    if asking_for_more:
        score_threshold = 0.2
        max_sources_limit = 40
        new_srcs = [s for s in sources if (s.get("s3_key") or s.get("title", "")) not in previously_shown_sources]
        prev_srcs = [s for s in sources if (s.get("s3_key") or s.get("title", "")) in previously_shown_sources]
        if cited_nums:
            cited = [s for s in sources if s["id"] in cited_nums]
            add_new = [s for s in new_srcs if s["id"] not in cited_nums and s["score"] > score_threshold]
            add_old = [s for s in prev_srcs if s["id"] in cited_nums or s["score"] > 0.35]
            filtered_sources = cited + add_new + add_old
        else:
            filtered_sources = [s for s in new_srcs if s["score"] > score_threshold]
            filtered_sources.extend(s for s in prev_srcs if s["score"] > 0.3)
            filtered_sources.sort(key=lambda x: x["score"], reverse=True)
        filtered_sources = filtered_sources[:max_sources_limit]
    else:
        if cited_nums:
            cited = [s for s in sources if s["id"] in cited_nums]
            additional = [s for s in sources if s["id"] not in cited_nums and s["score"] > 0.3]
            filtered_sources = cited + additional
            if len(filtered_sources) < 25 and len(sources) > len(filtered_sources):
                remaining = [s for s in sources if s["id"] not in {fs["id"] for fs in filtered_sources} and s["score"] > 0.25]
                filtered_sources.extend(remaining[: 25 - len(filtered_sources)])
        else:
            if sources and sources[0]["score"] > 0.35:
                filtered_sources = [s for s in sources if s["score"] > 0.25][:25]
            else:
                filtered_sources = sources[:20]

    final_response, filtered_sources = _remap_citations(final_response, filtered_sources)
    yield {"type": "answer", "content": final_response, "sources": filtered_sources}

    # Follow-up questions
    yield {"type": "status", "message": "Generating follow-up questions..."}
    fq_prompt = f"""Based on the following question and answer, generate 3 concise, relevant follow-up questions that would help the user explore the topic further.

Original Question: {query}

Answer Provided:
{final_response}

Generate 3 follow-up questions that:
1. Are directly related to the answer provided
2. Help explore different aspects or dive deeper into the topic
3. Are specific and actionable (not vague)
4. Can be answered using the same knowledge base
5. Are concise (one sentence each)

Return ONLY a JSON array of exactly 3 questions, no other text:
["question 1", "question 2", "question 3"]"""
    try:
        parsed = parse_json_response(
            call_nova_pro(fq_prompt, system_prompt="You are a helpful assistant that generates relevant follow-up questions. Return only valid JSON array with exactly 3 questions.", max_tokens=200, temperature=0.7)
        )
        if isinstance(parsed, list) and len(parsed) >= 3:
            yield {"type": "followup_questions", "questions": parsed[:3]}
        else:
            yield {"type": "followup_questions", "questions": [
                f"Tell me more about {query.lower()}",
                f"What are the key findings related to {query.lower()}?",
                "Are there any related programs or initiatives?",
            ]}
    except Exception as e:
        sys.stderr.write(f"Error generating follow-up questions: {e}\n")
        sys.stderr.flush()

    yield {"type": "done"}


# ---------------------------------------------------------------------------
# Top-level orchestrator called by the router
# ---------------------------------------------------------------------------

def generate_chat_events(
    query: str,
    history: list[dict],
    uploaded_files_raw: list[dict],
) -> Generator[SSE, None, None]:
    """
    Main entry point. Hydrates uploads, detects citation prefs,
    classifies query, and dispatches to the right answer generator.
    """
    # Hydrate uploaded files from S3
    uploaded_files: list[dict] = []
    for uf in uploaded_files_raw:
        file_id = uf.get("id")
        user_id = uf.get("user_id", "anonymous")
        if not file_id:
            continue
        stored = fetch_upload_from_s3(user_id, file_id)
        if stored:
            uploaded_files.append({
                "id": file_id,
                "filename": stored.get("filename", uf.get("filename", "uploaded file")),
                "text_content": stored.get("text_content", ""),
                "num_pages": stored.get("num_pages", 0),
                "s3_key": _upload_s3_key(user_id, file_id),
            })
        else:
            sys.stderr.write(f"[stream] could not fetch upload {file_id} for user {user_id}\n")
            sys.stderr.flush()

    # Citation detection
    exclude_citations, cleaned_query = detect_citation_exclusion(query, history)
    query = cleaned_query

    if not query:
        yield {"type": "error", "message": "Query is required"}
        return

    # Uploaded-file analysis (RAG decision)
    uploaded_files_present = bool(uploaded_files)
    if uploaded_files_present:
        yield {"type": "status", "message": "Analyzing uploaded document..."}

        uploaded_content: list[str] = []
        uploaded_summaries: list[str] = []
        for uf in uploaded_files:
            content = uf.get("text_content", "")
            if content:
                fname = uf.get("filename", "uploaded file")
                preview = content[:5000] + ("..." if len(content) > 5000 else "")
                uploaded_content.append(f"[Uploaded Document: {fname}]:\n{content}")
                uploaded_summaries.append(f"File: {fname}\nPreview: {preview}")

        if not uploaded_content:
            yield {"type": "error", "message": "Uploaded file has no text content"}
            yield {"type": "done"}
            return

        combined_preview = "\n\n---\n\n".join(uploaded_summaries)
        yield {"type": "status", "message": "Determining if knowledge base would be helpful..."}

        rag_decision_prompt = f"""You are analyzing an uploaded document to determine if searching a USAID knowledge base (containing 100K+ USAID documents, reports, evaluations, and program information) would be helpful for answering the user's question.

User Question: {query}

Uploaded Document(s) Preview:
{combined_preview}

Determine if the USAID knowledge base would be helpful. The knowledge base contains:
- USAID program documents, evaluations, and reports
- Development project information across countries
- Health, education, humanitarian, and governance initiatives
- Country-specific program data and outcomes

Consider:
1. Is the uploaded document related to USAID programs/development work?
2. Would additional context from USAID documents help answer the question?
3. Is the question asking for comparison, additional information, or context from USAID programs?
4. Is the uploaded document completely unrelated to USAID/development work?

Return JSON only:
{{
  "rag_helpful": true or false,
  "reason": "brief explanation"
}}"""

        try:
            rag_decision = parse_json_response(
                call_nova_pro(
                    rag_decision_prompt,
                    system_prompt="You are an expert at determining if a knowledge base search would be helpful. Return only valid JSON.",
                    max_tokens=200,
                    temperature=0.2,
                )
            )
            rag_helpful = rag_decision.get("rag_helpful", False) if isinstance(rag_decision, dict) else False
            reason = rag_decision.get("reason", "") if isinstance(rag_decision, dict) else ""

            sys.stderr.write(f"\n=== RAG DECISION ===\nQuery: {query}\nRAG Helpful: {rag_helpful}\nReason: {reason}\n===================\n")
            sys.stderr.flush()

            if not rag_helpful:
                yield from _generate_uploaded_only(query, history, uploaded_files, uploaded_content)
                return
            else:
                yield {"type": "status", "message": "Knowledge base would be helpful - searching with uploaded document context..."}
        except Exception as e:
            sys.stderr.write(f"Error in RAG decision: {e}\n")
            sys.stderr.flush()
            yield {"type": "status", "message": "Proceeding with knowledge base search..."}

    # Classify query
    yield {"type": "status", "message": "Analyzing your question..."}
    classification = classify_query(query, history)

    if classification == "CONVERSATIONAL":
        yield from generate_conversational(query, history)
    elif classification == "GENERAL_KNOWLEDGE":
        yield from generate_general_knowledge(query, history, exclude_citations)
    else:
        yield from generate_document_specific(query, history, uploaded_files, exclude_citations)
