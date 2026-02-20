"""
Smart Query API - Precise Q&A with Self-Questioning Agent System

A chat-style query interface that provides:
- Precise, concise answers to specific questions
- Chunk-level source citations with text previews
- Self-questioning loop for answer refinement
- Visual thinking process (dots + lines)

Uses the same Pinecone index and S3 storage as the main Document Analysis feature.
"""

import os
import json
import uuid
import re
from datetime import datetime
from typing import Dict, List, Optional, Generator, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
import boto3
from pinecone import Pinecone

# ==========================================
# CONFIGURATION
# ==========================================

AWS_REGION = os.getenv('AWS_REGION', 'eu-north-1')
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
ANALYSIS_INDEX_HOST = os.getenv('ANALYSIS_INDEX_HOST', 'https://index-dense-3skszr9.svc.aped-4627-b74a.pinecone.io')
NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
EMBEDDING_MODEL = 'amazon.titan-embed-text-v2:0'

# Initialize clients
bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)
pc = Pinecone(api_key=PINECONE_API_KEY) if PINECONE_API_KEY else None

# Initialize Pinecone index
smart_query_index = None
if pc:
    try:
        hostname = ANALYSIS_INDEX_HOST.replace('https://', '').replace('http://', '').rstrip('/')
        smart_query_index = pc.Index(host=hostname)
        print(f"[SmartQuery] Connected to Pinecone index")
    except Exception as e:
        print(f"[SmartQuery] Warning: Could not connect to index: {e}")


# ==========================================
# SMART QUERY WORKSPACE
# Lightweight session management for query processing
# ==========================================

class SmartQueryWorkspace:
    """Manages session state for a Smart Query conversation"""

    def __init__(self, session_id: str = None):
        self.session_id = session_id or str(uuid.uuid4())[:8]
        self.thinking_steps = []
        self.citations = []
        self.gaps_identified = []
        self.iterations = 0
        self.quality_score = 0
        self.current_answer = ""
        self.verified_facts = []

    def add_step(self, phase: str, message: str, status: str = "running"):
        """Add a thinking step"""
        self.thinking_steps.append({
            "id": len(self.thinking_steps) + 1,
            "phase": phase,
            "message": message,
            "status": status,
            "timestamp": datetime.now().isoformat()
        })

    def complete_step(self, phase: str):
        """Mark a step as complete"""
        for step in self.thinking_steps:
            if step["phase"] == phase and step["status"] == "running":
                step["status"] = "complete"
                break

    def add_citation(self, citation: Dict):
        """Add a citation (deduplicated by chunk_id)"""
        chunk_id = f"{citation.get('doc_id')}-{citation.get('chunk_index')}"
        # Check for duplicates
        for existing in self.citations:
            if f"{existing.get('doc_id')}-{existing.get('chunk_index')}" == chunk_id:
                return  # Skip duplicate
        citation['id'] = len(self.citations) + 1
        self.citations.append(citation)

    def add_gap(self, question: str, severity: str = "moderate"):
        """Add an identified gap"""
        self.gaps_identified.append({
            "id": len(self.gaps_identified) + 1,
            "question": question,
            "severity": severity,
            "status": "investigating"
        })

    def resolve_gap(self, gap_id: int, resolved: bool = True):
        """Mark a gap as resolved or unresolved"""
        for gap in self.gaps_identified:
            if gap["id"] == gap_id:
                gap["status"] = "resolved" if resolved else "unresolved"
                break


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def get_embedding(text: str) -> Optional[List[float]]:
    """Generate embedding using Titan v2"""
    try:
        body = json.dumps({
            "inputText": text[:8000],
            "dimensions": 1024,
            "normalize": True
        })

        response = bedrock_runtime.invoke_model(
            modelId=EMBEDDING_MODEL,
            contentType='application/json',
            accept='application/json',
            body=body
        )

        response_body = json.loads(response['body'].read())
        return response_body['embedding']
    except Exception as e:
        print(f"[SmartQuery] Error generating embedding: {e}")
        return None


def call_llm(prompt: str, system_prompt: str = "", max_tokens: int = 2000, temperature: float = 0.3) -> str:
    """Call Nova Pro for agent reasoning"""
    try:
        messages = [{"role": "user", "content": [{"text": prompt}]}]

        request_body = {
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": max_tokens,
                "temperature": temperature
            }
        }

        if system_prompt:
            request_body["system"] = [{"text": system_prompt}]

        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            **request_body
        )

        content = response.get('output', {}).get('message', {}).get('content', [])
        if content and 'text' in content[0]:
            return content[0]['text']
        return ""
    except Exception as e:
        print(f"[SmartQuery] Error calling LLM: {e}")
        return ""


def call_llm_streaming(prompt: str, system_prompt: str = "", max_tokens: int = 4000) -> Generator[str, None, None]:
    """Call Nova Pro with streaming response"""
    try:
        messages = [{"role": "user", "content": [{"text": prompt}]}]

        request_body = {
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": max_tokens,
                "temperature": 0.5
            }
        }

        if system_prompt:
            request_body["system"] = [{"text": system_prompt}]

        response = bedrock_runtime.converse_stream(
            modelId=NOVA_PRO_MODEL,
            **request_body
        )

        for event in response.get('stream', []):
            if 'contentBlockDelta' in event:
                delta = event['contentBlockDelta']
                if 'delta' in delta and 'text' in delta['delta']:
                    yield delta['delta']['text']
    except Exception as e:
        print(f"[SmartQuery] Error in streaming: {e}")
        yield f"Error: {str(e)}"


def get_project_namespace(project_id: str) -> str:
    """Get Pinecone namespace for a project"""
    return f"project-{project_id}"


# ==========================================
# AGENT BASE CLASS
# ==========================================

class BaseAgent:
    """Base class for all Smart Query agents"""

    def __init__(self, workspace: SmartQueryWorkspace):
        self.workspace = workspace
        self.agent_name = self.__class__.__name__

    def log(self, message: str):
        """Log agent activity"""
        print(f"[{self.agent_name}] {message}")

    def run(self, *args, **kwargs) -> Dict:
        """Run the agent - override in subclass"""
        raise NotImplementedError


# ==========================================
# UNDERSTANDING AGENT
# Parses user query to identify intent and search terms
# ==========================================

class UnderstandingAgent(BaseAgent):
    """Parses and understands the user's query"""

    def run(self, query: str, conversation_history: List[Dict] = None) -> Dict:
        """
        Parse the query to understand intent and extract search terms.

        Returns:
            - intent: factual|analytical|comparative|exploratory
            - search_terms: list of key terms for Pinecone search
            - expected_answer_type: single_fact|list|explanation|summary
            - focus_entities: specific entities mentioned
            - should_skip_loop: boolean (for simple factual queries)
        """

        # Build conversation context if available
        context = ""
        if conversation_history:
            recent = conversation_history[-4:]  # Last 2 exchanges
            context = "\n".join([f"{m['role']}: {m['content'][:200]}" for m in recent])

        prompt = f"""Analyze this user query to understand what they're asking for.

QUERY: "{query}"

{f'CONVERSATION CONTEXT:{chr(10)}{context}' if context else ''}

Analyze the query and return JSON:
{{
    "intent": "factual|analytical|comparative|exploratory",
    "search_terms": ["term1", "term2", "term3"],
    "expected_answer_type": "single_fact|list|explanation|summary",
    "focus_entities": ["entity1", "entity2"],
    "is_simple_factual": true/false,
    "reformulated_query": "Clear version of what user wants to know",
    "implicit_questions": ["Related question user might want answered"]
}}

Guidelines:
- is_simple_factual: true for questions like "What is X?", "Who is Y?", "When did Z happen?"
- search_terms: Extract 3-5 key terms that would match relevant document chunks
- focus_entities: Specific organizations, people, places, or concepts mentioned
- reformulated_query: Rewrite ambiguous queries clearly"""

        response = call_llm(prompt, "Parse the query. Return JSON only.", max_tokens=500)

        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                result = json.loads(json_match.group())
                self.log(f"Intent: {result.get('intent')}, Terms: {result.get('search_terms')}")
                return result
        except Exception as e:
            self.log(f"Error parsing: {e}")

        # Fallback
        return {
            "intent": "factual",
            "search_terms": query.split()[:5],
            "expected_answer_type": "explanation",
            "focus_entities": [],
            "is_simple_factual": False,
            "reformulated_query": query,
            "implicit_questions": []
        }


# ==========================================
# SEARCH AGENT
# Performs targeted searches in Pinecone
# ==========================================

class SearchAgent(BaseAgent):
    """Searches Pinecone for relevant chunks"""

    def run(self, search_terms: List[str], namespace: str,
            top_k: int = 25, min_score: float = 0.3) -> Dict:
        """
        Search Pinecone for relevant chunks.

        Returns:
            - chunks: list of relevant chunks with metadata
            - documents_found: count of unique documents
            - total_chunks: total chunks retrieved
        """

        if not smart_query_index:
            return {"chunks": [], "documents_found": 0, "error": "Index not available"}

        # Create search query from terms
        search_query = " ".join(search_terms)

        # Generate embedding
        embedding = get_embedding(search_query)
        if not embedding:
            return {"chunks": [], "documents_found": 0, "error": "Failed to generate embedding"}

        # Query Pinecone
        try:
            results = smart_query_index.query(
                vector=embedding,
                top_k=top_k,
                include_metadata=True,
                namespace=namespace
            )

            chunks = []
            doc_set = set()

            for match in results.get('matches', []):
                score = match.get('score', 0)
                if score < min_score:
                    continue

                metadata = match.get('metadata', {})
                filename = metadata.get('filename', 'Unknown')
                doc_set.add(filename)

                chunks.append({
                    'id': match.get('id'),
                    'text': metadata.get('text', ''),
                    'filename': filename,
                    'doc_id': metadata.get('doc_id', ''),
                    'chunk_index': metadata.get('chunk_index', 0),
                    'total_chunks': metadata.get('total_chunks', 1),
                    'score': score
                })

            self.log(f"Found {len(chunks)} chunks from {len(doc_set)} documents")

            return {
                "chunks": chunks,
                "documents_found": len(doc_set),
                "total_chunks": len(chunks)
            }

        except Exception as e:
            self.log(f"Search error: {e}")
            return {"chunks": [], "documents_found": 0, "error": str(e)}


# ==========================================
# VERIFY AGENT
# Cross-references found information for accuracy
# ==========================================

class VerifyAgent(BaseAgent):
    """Verifies and cross-references information from chunks"""

    def run(self, query: str, chunks: List[Dict]) -> Dict:
        """
        Verify information from chunks and assess reliability.

        Returns:
            - verified_facts: list of facts with confidence scores
            - contradictions: any conflicting information found
            - key_citations: chunks that best support the answer
        """

        if not chunks:
            return {"verified_facts": [], "contradictions": [], "key_citations": []}

        # Build context from chunks
        chunk_context = ""
        for i, chunk in enumerate(chunks[:15]):  # Top 15 chunks
            chunk_context += f"\n[Chunk {i+1}] {chunk['filename']} (idx {chunk['chunk_index']}):\n{chunk['text'][:800]}\n"

        prompt = f"""Analyze these document chunks to verify facts relevant to the query.

QUERY: "{query}"

DOCUMENT CHUNKS:
{chunk_context}

Analyze and return JSON:
{{
    "verified_facts": [
        {{
            "fact": "Specific factual statement",
            "confidence": 0.0-1.0,
            "supporting_chunks": [1, 2],
            "is_quantitative": true/false
        }}
    ],
    "contradictions": [
        {{
            "issue": "What's contradictory",
            "chunks_involved": [3, 5]
        }}
    ],
    "key_citations": [1, 2, 4],
    "answer_possible": true/false,
    "answer_quality_estimate": 0-100
}}

Guidelines:
- Only include facts DIRECTLY stated in the chunks
- Higher confidence for facts mentioned in multiple chunks
- Note contradictions between different sources
- key_citations: chunk indices that best answer the query"""

        response = call_llm(prompt, "Verify facts from document chunks. Return JSON.", max_tokens=1500)

        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                result = json.loads(json_match.group())
                self.log(f"Verified {len(result.get('verified_facts', []))} facts")
                return result
        except Exception as e:
            self.log(f"Error verifying: {e}")

        # Fallback
        return {
            "verified_facts": [],
            "contradictions": [],
            "key_citations": list(range(min(5, len(chunks)))),
            "answer_possible": len(chunks) > 0,
            "answer_quality_estimate": 50 if chunks else 0
        }


# ==========================================
# SELF-QUESTION AGENT
# Identifies gaps and generates follow-up questions
# ==========================================

class SelfQuestionAgent(BaseAgent):
    """Identifies gaps in the current answer and generates questions"""

    def run(self, query: str, current_answer: str, verified_facts: List[Dict],
            sources_used: List[Dict], iteration: int) -> Dict:
        """
        Evaluate the current answer and identify gaps.

        Returns:
            - is_complete: boolean - whether answer is sufficient
            - quality_score: 0-100
            - gaps: list of identified gaps with questions
            - additional_search_terms: terms to search for missing info
            - critique: brief evaluation of current answer
        """

        facts_summary = "\n".join([f"- {f['fact']} (confidence: {f['confidence']})"
                                   for f in verified_facts[:10]])

        sources_summary = ", ".join([f"{s['filename']}" for s in sources_used[:5]])

        prompt = f"""You are critically evaluating an answer. Be thorough but realistic.

ORIGINAL QUERY: "{query}"

CURRENT ANSWER (Iteration {iteration}):
{current_answer[:2000] if current_answer else "[No answer yet]"}

VERIFIED FACTS AVAILABLE:
{facts_summary if facts_summary else "[No verified facts yet]"}

SOURCES USED: {sources_summary if sources_summary else "[No sources yet]"}

Evaluate and return JSON:
{{
    "is_complete": true/false,
    "quality_score": 0-100,
    "gaps": [
        {{
            "gap_type": "missing_info|unclear|needs_verification|incomplete",
            "description": "What's missing or unclear",
            "question": "Specific question to fill this gap",
            "severity": "critical|moderate|minor",
            "search_terms": ["terms", "to", "search"]
        }}
    ],
    "strengths": ["What the answer does well"],
    "critique": "2-3 sentence evaluation",
    "recommendation": "continue|sufficient"
}}

Guidelines:
- is_complete: true if quality_score >= 85 AND no critical gaps
- Be pragmatic: simple factual queries may be complete with one source
- Only add gaps that would MEANINGFULLY improve the answer
- For iteration > 1, be more lenient (diminishing returns)
- Max 2-3 gaps per iteration"""

        response = call_llm(prompt, "Critically evaluate the answer. Return JSON.", max_tokens=1000)

        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                result = json.loads(json_match.group())
                self.log(f"Quality: {result.get('quality_score')}%, Complete: {result.get('is_complete')}")
                return result
        except Exception as e:
            self.log(f"Error in self-question: {e}")

        # Fallback - be conservative
        return {
            "is_complete": iteration >= 2 or len(verified_facts) > 3,
            "quality_score": 70,
            "gaps": [],
            "strengths": [],
            "critique": "Unable to evaluate",
            "recommendation": "sufficient"
        }


# ==========================================
# REFINE AGENT
# Improves answer based on gap analysis
# ==========================================

class RefineAgent(BaseAgent):
    """Refines the answer based on new information"""

    def run(self, current_answer: str, new_chunks: List[Dict],
            gaps: List[Dict], query: str) -> Dict:
        """
        Refine the answer by incorporating new information.

        Returns:
            - refined_answer: improved answer text
            - improvements_made: list of what was improved
            - new_citations: new chunks that were incorporated
        """

        # Build new chunk context
        new_context = ""
        for i, chunk in enumerate(new_chunks[:10]):
            new_context += f"\n[New {i+1}] {chunk['filename']}:\n{chunk['text'][:600]}\n"

        gaps_summary = "\n".join([f"- {g['description']}" for g in gaps])

        prompt = f"""Improve this answer by addressing the identified gaps.

QUERY: "{query}"

CURRENT ANSWER:
{current_answer}

GAPS TO ADDRESS:
{gaps_summary}

NEW INFORMATION FOUND:
{new_context}

Provide an improved answer that:
1. Addresses the identified gaps using new information
2. Maintains accuracy (only use information from the chunks)
3. Includes specific citations like [Chunk 1], [Chunk 2]
4. Is concise and direct

Return the improved answer only (no JSON, no meta-commentary)."""

        refined = call_llm(prompt, "Improve the answer. Return improved text only.", max_tokens=2000)

        self.log(f"Refined answer: {len(refined)} chars")

        return {
            "refined_answer": refined,
            "improvements_made": [g['description'] for g in gaps],
            "new_citations": [c['id'] for c in new_chunks[:5]]
        }


# ==========================================
# ANSWER AGENT
# Synthesizes final answer with precise citations
# ==========================================

class AnswerAgent(BaseAgent):
    """Generates the final answer with precise citations"""

    def run(self, query: str, verified_facts: List[Dict],
            key_chunks: List[Dict], workspace: SmartQueryWorkspace) -> Generator[str, None, None]:
        """
        Generate the final answer with streaming and citations.

        Yields:
            - Answer text chunks for streaming
        """

        # Build citation context
        citation_context = ""
        for i, chunk in enumerate(key_chunks[:12]):
            citation_context += f"\n[{i+1}] {chunk['filename']} (Chunk {chunk['chunk_index']}/{chunk['total_chunks']}):\n{chunk['text'][:700]}\n"

            # Add to workspace citations
            workspace.add_citation({
                'filename': chunk['filename'],
                'doc_id': chunk['doc_id'],
                'chunk_index': chunk['chunk_index'],
                'total_chunks': chunk['total_chunks'],
                'text': chunk['text'][:2000],
                'text_preview': chunk['text'][:200],
                'relevance_score': chunk.get('score', 0)
            })

        facts_summary = "\n".join([f"- {f['fact']}" for f in verified_facts[:8]])

        prompt = f"""Answer this query using ONLY the provided sources. Be precise and cite your sources.

QUERY: "{query}"

VERIFIED FACTS:
{facts_summary if facts_summary else "Use information from the sources below."}

SOURCES:
{citation_context}

INSTRUCTIONS:
1. Answer the query DIRECTLY and CONCISELY
2. Use inline citations like [1], [2] for each claim
3. Be specific - include names, numbers, dates when available
4. If information is not in the sources, say so
5. Keep the answer focused - no unnecessary elaboration

Provide the answer:"""

        system = """You are a precise research assistant. Your answers are:
- Direct and concise
- Always cite sources with [1], [2], etc.
- Factual - only state what's in the sources
- Specific - include details when available"""

        # Stream the answer
        for chunk in call_llm_streaming(prompt, system, max_tokens=1500):
            yield chunk


# ==========================================
# SMART QUERY ORCHESTRATOR
# Coordinates the full self-questioning loop
# ==========================================

class SmartQueryOrchestrator:
    """Main orchestrator for Smart Query processing"""

    MAX_ITERATIONS = 3
    QUALITY_THRESHOLD = 85

    def __init__(self, namespace: str):
        self.namespace = namespace
        self.workspace = None

    def _event(self, event_type: str, data: Dict) -> str:
        """Format SSE event"""
        return f"data: {json.dumps({'type': event_type, **data})}\n\n"

    def run_query(self, query: str, conversation_history: List[Dict] = None) -> Generator[str, None, None]:
        """
        Run the full Smart Query workflow with self-questioning.

        Yields SSE events:
            - session, step, thinking, searching, citation, gap, content, sources, complete
        """

        # Initialize workspace
        self.workspace = SmartQueryWorkspace()
        yield self._event("session", {"session_id": self.workspace.session_id})

        # Initialize agents
        understanding_agent = UnderstandingAgent(self.workspace)
        search_agent = SearchAgent(self.workspace)
        verify_agent = VerifyAgent(self.workspace)
        self_question_agent = SelfQuestionAgent(self.workspace)
        refine_agent = RefineAgent(self.workspace)
        answer_agent = AnswerAgent(self.workspace)

        # ============================================
        # PHASE 1: Understanding
        # ============================================
        yield self._event("step", {
            "phase": "understanding",
            "status": "running",
            "message": "Understanding your question..."
        })

        understanding = understanding_agent.run(query, conversation_history)

        yield self._event("thinking", {
            "agent": "UnderstandingAgent",
            "message": f"Intent: {understanding.get('intent')}, Focus: {understanding.get('focus_entities')}"
        })

        yield self._event("step", {"phase": "understanding", "status": "complete", "message": "Question understood"})

        # ============================================
        # PHASE 2: Initial Search
        # ============================================
        yield self._event("step", {
            "phase": "searching",
            "status": "running",
            "message": f"Searching documents for: {', '.join(understanding.get('search_terms', [])[:3])}..."
        })

        search_results = search_agent.run(
            understanding.get('search_terms', query.split()[:5]),
            self.namespace
        )

        yield self._event("searching", {
            "terms": understanding.get('search_terms', []),
            "doc_count": search_results.get('documents_found', 0),
            "chunks_found": search_results.get('total_chunks', 0)
        })

        yield self._event("step", {"phase": "searching", "status": "complete",
                                   "message": f"Found {search_results.get('total_chunks', 0)} relevant chunks"})

        # Check if we have results
        chunks = search_results.get('chunks', [])
        if not chunks:
            yield self._event("content", {"content": "I couldn't find relevant information in the documents to answer this question. Please try rephrasing or ask about topics covered in your uploaded documents."})
            yield self._event("complete", {"iterations": 0, "quality_score": 0, "total_citations": 0})
            return

        # ============================================
        # PHASE 3: Verification
        # ============================================
        yield self._event("step", {
            "phase": "verifying",
            "status": "running",
            "message": "Verifying information..."
        })

        verification = verify_agent.run(query, chunks)

        yield self._event("thinking", {
            "agent": "VerifyAgent",
            "message": f"Verified {len(verification.get('verified_facts', []))} facts, quality estimate: {verification.get('answer_quality_estimate', 0)}%"
        })

        yield self._event("step", {"phase": "verifying", "status": "complete", "message": "Information verified"})

        # Get key chunks for citation
        key_indices = verification.get('key_citations', [])
        key_chunks = [chunks[i] for i in key_indices if i < len(chunks)]
        if not key_chunks:
            key_chunks = chunks[:5]

        verified_facts = verification.get('verified_facts', [])

        # ============================================
        # PHASE 4-6: Self-Questioning Loop
        # ============================================
        current_answer = ""
        iteration = 0
        should_continue = not understanding.get('is_simple_factual', False)

        # For simple factual queries, skip the loop
        if not should_continue:
            yield self._event("thinking", {
                "agent": "SmartQueryOrchestrator",
                "message": "Simple factual query - generating direct answer"
            })

        while iteration < self.MAX_ITERATIONS and should_continue:
            iteration += 1
            self.workspace.iterations = iteration

            yield self._event("step", {
                "phase": "self_questioning",
                "status": "running",
                "message": f"Self-questioning (round {iteration}/{self.MAX_ITERATIONS})...",
                "iteration": iteration
            })

            # Generate draft answer for evaluation (non-streaming for self-question)
            if not current_answer:
                draft_prompt = f"""Answer this query based on the sources. Be concise.

QUERY: {query}

SOURCES:
{chr(10).join([f"[{i+1}] {c['filename']}: {c['text'][:400]}" for i, c in enumerate(key_chunks[:8])])}

Provide a direct answer with [1], [2] citations:"""

                current_answer = call_llm(draft_prompt, "Generate a precise answer with citations.", max_tokens=1000)

            # Self-question evaluation
            self_eval = self_question_agent.run(
                query=query,
                current_answer=current_answer,
                verified_facts=verified_facts,
                sources_used=key_chunks,
                iteration=iteration
            )

            self.workspace.quality_score = self_eval.get('quality_score', 0)

            yield self._event("thinking", {
                "agent": "SelfQuestionAgent",
                "message": f"Quality: {self_eval.get('quality_score')}% - {self_eval.get('critique', '')[:100]}"
            })

            # Check if complete
            if self_eval.get('is_complete') or self_eval.get('quality_score', 0) >= self.QUALITY_THRESHOLD:
                yield self._event("step", {"phase": "self_questioning", "status": "complete",
                                           "message": f"Answer satisfactory (quality: {self_eval.get('quality_score')}%)"})
                break

            # Process gaps
            gaps = self_eval.get('gaps', [])
            if not gaps:
                yield self._event("step", {"phase": "self_questioning", "status": "complete",
                                           "message": "No significant gaps identified"})
                break

            # Show gaps
            for gap in gaps[:2]:  # Max 2 gaps per iteration
                yield self._event("gap", {
                    "question": gap.get('question', gap.get('description', '')),
                    "severity": gap.get('severity', 'moderate'),
                    "status": "investigating"
                })
                self.workspace.add_gap(gap.get('question', ''), gap.get('severity', 'moderate'))

            yield self._event("step", {"phase": "self_questioning", "status": "complete",
                                       "message": f"Found {len(gaps)} gaps to investigate"})

            # ============================================
            # PHASE 5: Refining
            # ============================================
            yield self._event("step", {
                "phase": "refining",
                "status": "running",
                "message": f"Refining answer (round {iteration})...",
                "iteration": iteration
            })

            # Search for gap-filling information
            all_gap_terms = []
            for gap in gaps[:2]:
                all_gap_terms.extend(gap.get('search_terms', []))

            if all_gap_terms:
                additional_results = search_agent.run(all_gap_terms, self.namespace, top_k=15)
                new_chunks = additional_results.get('chunks', [])

                if new_chunks:
                    # Refine the answer
                    refinement = refine_agent.run(
                        current_answer=current_answer,
                        new_chunks=new_chunks,
                        gaps=gaps,
                        query=query
                    )
                    current_answer = refinement.get('refined_answer', current_answer)

                    # Add new chunks to key_chunks
                    for nc in new_chunks[:3]:
                        if nc not in key_chunks:
                            key_chunks.append(nc)

            # Mark gaps as resolved
            for gap in self.workspace.gaps_identified:
                if gap['status'] == 'investigating':
                    gap['status'] = 'resolved'
                    yield self._event("gap", {
                        "question": gap['question'],
                        "severity": gap['severity'],
                        "status": "resolved"
                    })

            yield self._event("step", {"phase": "refining", "status": "complete",
                                       "message": f"Answer refined with new information"})

        # ============================================
        # PHASE 7: Final Answer
        # ============================================
        yield self._event("step", {
            "phase": "answering",
            "status": "running",
            "message": "Generating final answer..."
        })

        # Stream the final answer
        full_answer = ""
        for chunk in answer_agent.run(query, verified_facts, key_chunks, self.workspace):
            full_answer += chunk
            yield self._event("content", {"content": chunk})

        self.workspace.current_answer = full_answer

        yield self._event("step", {"phase": "answering", "status": "complete", "message": "Answer complete"})

        # ============================================
        # SEND SOURCES
        # ============================================
        sources = []
        for citation in self.workspace.citations:
            sources.append({
                "id": str(citation['id']),
                "filename": citation['filename'],
                "doc_id": citation['doc_id'],
                "chunk_index": citation['chunk_index'],
                "total_chunks": citation['total_chunks'],
                "text_preview": citation['text_preview'],
                "full_text": citation['text'],
                "relevance_score": citation.get('relevance_score', 0)
            })

        yield self._event("sources", {"sources": sources})

        # ============================================
        # COMPLETION
        # ============================================
        yield self._event("complete", {
            "iterations": self.workspace.iterations,
            "quality_score": self.workspace.quality_score,
            "total_citations": len(self.workspace.citations),
            "session_id": self.workspace.session_id
        })


# ==========================================
# FACTORY FUNCTION
# ==========================================

def create_smart_query_orchestrator(project_id: str) -> SmartQueryOrchestrator:
    """Create a Smart Query orchestrator for a project"""
    namespace = get_project_namespace(project_id)
    return SmartQueryOrchestrator(namespace)
