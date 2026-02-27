"""

Document Analysis API

Features:
1. Project-based document management
2. Upload multiple PDF documents linked to projects
3. Index documents in Pinecone with per-project namespaces
4. Run analysis queries across project documents
5. Export results as PDF/CSV
6. Persistent project storage in S3

Designed for specialized document analysis tasks like landscape analysis,
evidence narrative tracing, and policy evolution tracking.

"""

import os
import json
import boto3
import io
import uuid
import time
import re
from datetime import datetime
from flask import Blueprint, request, jsonify, Response, stream_with_context, g
from typing import Dict, List, Optional, Tuple
from pinecone import Pinecone
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import PyPDF2
import docx
import csv
from deep_agent import create_deep_agent, WorkspaceManager
from cognito_auth import require_auth, optional_auth, get_current_user_email
from background_tasks import (
    TaskStatus, create_task, get_task, get_active_task_for_project,
    update_task, cancel_task, is_task_cancelled, run_in_background
)


load_dotenv()

# Configuration
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
UPLOAD_BUCKET = os.getenv("UPLOAD_BUCKET")
ANALYSIS_INDEX_NAME = os.getenv("ANALYSIS_INDEX_NAME", "index-dense-3skszr9")
ANALYSIS_INDEX_HOST = os.getenv("ANALYSIS_INDEX_HOST", "https://index-dense-3skszr9.svc.aped-4627-b74a.pinecone.io")
S3_METADATA_PREFIX = "analysis-projects"

# Models
NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"

# Initialize clients
s3_client = boto3.client("s3", region_name=AWS_REGION)
bedrock_runtime = boto3.client("bedrock-runtime", region_name=AWS_REGION)

# Initialize Pinecone
pc = Pinecone(api_key=PINECONE_API_KEY)
analysis_index = None
try:
    analysis_index = pc.Index(
        name=ANALYSIS_INDEX_NAME,
        host=ANALYSIS_INDEX_HOST
    )
    print(f"✅ Connected to Document Analysis Pinecone index")
except Exception as e:
    print(f"⚠️ Could not connect to Document Analysis index: {e}")

# Flask Blueprint
document_analysis_bp = Blueprint("document_analysis", __name__)


# System prompts
ANALYSIS_SYSTEM_CONTEXT = """This landscape analysis aims to understand how the global climate and health policy ecosystem has evolved over the past two years (2023-2025) across key multilateral fora (G20 Brazil, G20 South Africa, COP28, COP29, COP30, WHA77, WHA78), and what external geopolitical, economic, technological, and institutional dynamics are shaping opportunities for advocacy and diplomacy.

The goal is to identify emerging patterns, shifts in language and policy framing, changes in power and influence among key actors, and gaps or tensions that affect collective action. The analysis is intended to inform strategic climate and health advocacy and diplomacy strategy by highlighting where influence is growing or shrinking, which narratives and entry points are gaining traction, and where strategic intervention could accelerate systems-level impact.

Key Analysis Domains:
1. PATTERNS & THEMES: Recurring patterns in climate-health policy including emphasis patterns (pandemic preparedness, extreme heat), procedural patterns (multilateral decision-making), political patterns (country positioning changes), narrative patterns (problem framing)

2. POWER DYNAMICS: Shifting influence among actors - declining US multilateral presence, rising China/Gulf States/BRICS influence, non-state actor roles

3. ACTORS & RELATIONSHIPS: Mapping multilateral institutions (WHO, UNFCCC, World Bank), member states (US, China, EU, BRICS, SIDS), philanthropies, civil society, private sector. Track collaborations, competition, funding flows, governance roles.

4. LANGUAGE EVOLUTION: Terms like polycrisis, climate-sensitive, vulnerable populations, frontline populations, systems, markets. Track emergence, evolution, and absence of terminology.

5. GAPS & CHALLENGES: Funding gaps, data/accountability gaps, community marginalization, lack of consensus, weak political will, forum fragmentation.

6. GOVERNANCE SHIFTS: Increased role of non-state actors, coalitions of smaller states, changes in decision-making processes."""

CHAT_SYSTEM_PROMPT = """You are a research assistant providing SPECIFIC, CONCRETE answers.

DOCUMENT EXCERPTS:
{context}

USER QUESTION:
{query}

CRITICAL INSTRUCTIONS - AVOID VAGUENESS:
1. NEVER say things like "flexible financial mechanisms are utilized in multilateral spaces"
   INSTEAD say "The Green Climate Fund allocated $2.3B to adaptation in 2024 [Document 3]"

2. ALWAYS include:
   - SPECIFIC names (organizations, people, programs)
   - SPECIFIC numbers/amounts when available
   - SPECIFIC dates/years
   - SPECIFIC locations/forums (e.g., "at COP29 in Baku" not "in multilateral forums")

3. Front-load the concrete answer FIRST, then provide context
   BAD: "Various mechanisms exist for climate finance..."
   GOOD: "The Loss and Damage Fund (established COP27, operationalized COP28) is the primary mechanism, with $700M pledged [Document 5]"

4. Cite sources with document numbers: [Doc 1], [Doc 2]

5. If information is genuinely vague in the source documents, say so explicitly:
   "The document mentions 'financial mechanisms' without specifying which ones [Doc 3]"

Respond with specific, cited facts. Avoid summaries unless asked."""

INTELLIGENT_ANALYSIS_PROMPT = """You are an expert analyst conducting document analysis. Your responses must be SPECIFIC and EVIDENCE-BASED.

ANALYSIS CONTEXT:
{system_context}

DOCUMENT EXCERPTS (numbered for consistent reference):
{context}

USER QUERY:
{query}

CRITICAL ANTI-VAGUENESS RULES:
❌ NEVER write vague statements like:
   - "flexible financial mechanisms are increasingly utilized"
   - "various stakeholders are engaged"
   - "progress has been made in multiple areas"
   - "multilateral forums have addressed this issue"

✅ ALWAYS write specific statements like:
   - "The Green Climate Fund (GCF) disbursed $3.2B in 2024, with 67% for adaptation [Doc 3]"
   - "WHO, UNFCCC, and the World Bank formed the Alliance for Transformative Action on Climate and Health (ATACH) [Doc 7]"
   - "COP28 in Dubai (Dec 2023) established the Loss and Damage Fund with initial pledges of $700M [Doc 2]"

SPECIFICITY REQUIREMENTS:
1. NAME specific organizations, programs, and initiatives
2. INCLUDE specific numbers, percentages, and amounts where available
3. STATE specific dates, years, and timeframes
4. IDENTIFY specific forums (COP28 Dubai, G20 New Delhi, WHA77) not just "multilateral forums"
5. QUOTE directly from documents when possible

ANALYSIS APPROACH:
- If asking about PATTERNS/THEMES: Identify with SPECIFIC examples from NAMED forums/documents
- If asking about ACTORS: Create detailed tables with SPECIFIC relationships and evidence
- If asking about LANGUAGE: Show EXACT terms with document citations
- If asking about GAPS: Identify SPECIFIC gaps with quantitative evidence where available

DOCUMENT CITATION FORMAT:
- Use consistent document numbers: [Doc 1], [Doc 2], etc.
- Include year and forum: [Doc 3, COP28 2023]
- For direct quotes: "exact quote" [Doc 5, p.12]

OUTPUT STRUCTURE:
## Key Findings (Lead with specifics, not summaries)
Start with the most important SPECIFIC findings - names, numbers, dates

## Detailed Evidence
| Finding | Specific Evidence | Source |
|---------|-------------------|--------|
| [Specific claim] | [Exact quote or data] | [Doc #, Year] |

## Analysis
Explain patterns with SPECIFIC examples

## Recommendations  
WHO should do WHAT by WHEN (specific actors, specific actions, specific timelines based on document evidence)

Remember: Every sentence should contain specific, citable information. Generic summaries waste the user's time."""


def get_project_metadata_key(project_id):
    """Get S3 key for project metadata file"""
    # TODO: Implementation needed
    pass


def get_project_namespace(project_id):
    """Get Pinecone namespace for a project"""
    # TODO: Implementation needed
    pass


def extract_year_source_with_llm(filename, content_sample):
    """Use LLM to extract year and source - generic for any document index"""
    # TODO: Implementation needed
    pass


def extract_sentence_around_match(text, match_start, match_end):
    """Extract the full sentence containing a match"""
    # TODO: Implementation needed
    pass


def extract_all_sentences_with_term(text, pattern, max_sentences):
    """Extract all sentences containing a term match"""
    # TODO: Implementation needed
    pass


def save_project_metadata(project_id, metadata):
    """Save project metadata to S3"""
    # TODO: Implementation needed
    pass


def load_project_metadata(project_id):
    """Load project metadata from S3"""
    # TODO: Implementation needed
    pass


def list_all_projects(user_email):
    """
    List all projects from S3, optionally filtered by user email
    
    Args:
        user_email: If provided, only return projects belonging to this user
                   If None, returns all projects (for backwards compatibility/admin)
    """
    # TODO: Implementation needed
    pass


def verify_project_ownership(project_id, user_email):
    """
    Verify that a user owns a project
    
    Args:
        project_id: The project ID to check
        user_email: The email of the user to verify
        
    Returns:
        Tuple of (is_owner, project_metadata, error_message)
    """
    # TODO: Implementation needed
    pass


def get_conversation_key(project_id, conversation_id):
    """Get S3 key for conversation history"""
    # TODO: Implementation needed
    pass


def save_conversation_history(project_id, conversation_id, history):
    """Save conversation history to S3"""
    # TODO: Implementation needed
    pass


def load_conversation_history(project_id, conversation_id):
    """Load conversation history from S3"""
    # TODO: Implementation needed
    pass


def load_conversation_full(project_id, conversation_id):
    """Load FULL conversation data from S3 including history, analysis_data, and research insights.
    
    This is used by chat mode to provide research context for follow-up questions.
    
    Returns:
        Dict with keys:
        - history: List of messages
        - original_query: The initial query
        - original_result: The initial analysis output
        - sources: Document sources used
        - analysis_data: Research insights including:
            - research_insights: Per-document summaries, cross-doc analysis, actors, quotes
            - query_rewrite: Enhanced query, implicit questions, search keywords
            - suggested_queries: Follow-up suggestions
    """
    # TODO: Implementation needed
    pass


def append_to_conversation(project_id, conversation_id, user_message, assistant_response):
    """Append a message exchange to conversation history"""
    # TODO: Implementation needed
    pass


def list_project_conversations(project_id):
    """List all conversations for a project with metadata"""
    # TODO: Implementation needed
    pass


def get_conversation_details(project_id, conversation_id):
    """Get full conversation details including history"""
    # TODO: Implementation needed
    pass


def save_conversation_with_metadata(project_id, conversation_id, history, original_query, original_result, sources, analysis_data):
    """Save conversation with additional metadata for history feature
    
    Args:
        project_id: Project ID
        conversation_id: Conversation ID
        history: List of messages
        original_query: The original query that started this conversation
        original_result: The full text result of the initial analysis
        sources: List of source documents used
        analysis_data: Deep analysis data including:
            - query_rewrite: Enhanced query and implicit questions
            - research_insights: Per-document summaries, cross-doc analysis
            - suggested_queries: Follow-up query suggestions
            - session_id: Analysis session ID
    """
    # TODO: Implementation needed
    pass


def get_document_url(project_id, doc_id, filename, expiry):
    """Generate a presigned URL for a document in S3"""
    # TODO: Implementation needed
    pass


def get_document_urls_for_project(project_id):
    """Get presigned URLs for all documents in a project, keyed by filename"""
    # TODO: Implementation needed
    pass


def delete_project_data(project_id):
    """Delete all project data from S3 and Pinecone. Returns (files_deleted, vectors_deleted)"""
    # TODO: Implementation needed
    pass


def get_project_index_stats(project_id):
    """Get indexing stats for a project from Pinecone"""
    # TODO: Implementation needed
    pass


def extract_text_from_file(file_content, filename):
    """Extract text from file content and return text with page count"""
    # TODO: Implementation needed
    pass


def chunk_text(text, chunk_size, overlap):
    """Split text into overlapping chunks"""
    # TODO: Implementation needed
    pass


def get_embedding(text):
    """Generate embedding using Titan v2"""
    # TODO: Implementation needed
    pass


def generate_contextual_chunk(chunk_text, document_context):
    """
    Generate contextual version of chunk using AWS Nova Pro with prompt caching.
    
    Implements Anthropic's contextual retrieval approach with AWS Bedrock prompt caching:
    - Document context is cached (reused across all chunks in document)
    - Cache TTL: 5 minutes, resets on each use
    - First chunk: Writes to cache at standard rate
    - Subsequent chunks: Reads from cache at 90% discount
    
    Caching strategy:
    - Place cachePoint after static document content (reused)
    - Chunk-specific instruction comes after (not cached)
    """
    # TODO: Implementation needed
    pass


def generate_document_context(full_text, filename):
    """
    Generate document-level context for contextual retrieval.
    Creates a summary that will be cached and reused for all chunks.
    """
    # TODO: Implementation needed
    pass


def call_nova_pro(prompt, system_prompt, max_tokens, temperature):
    """Call Amazon Nova Pro model"""
    # TODO: Implementation needed
    pass


def call_nova_pro_streaming(prompt, system_prompt, max_tokens):
    """Call Amazon Nova Pro model with streaming response"""
    # TODO: Implementation needed
    pass


def classify_query_intent(query):
    """
    Classify user query intent to provide appropriate response type.
    
    Returns:
        - 'utility': For citation/listing/formatting requests
        - 'direct': For simple Q&A that needs specific answers
        - 'analytical': For deep analysis requiring synthesis
    """
    # TODO: Implementation needed
    pass


def list_projects():
    """List all projects for the authenticated user"""
    # TODO: Implementation needed
    pass


def create_project():
    """Create a new project linked to the authenticated user"""
    # TODO: Implementation needed
    pass


def get_project(project_id):
    """Get project details - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def update_project(project_id):
    """Update project details - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def list_conversations(project_id):
    """List all conversations/analysis sessions for a project"""
    # TODO: Implementation needed
    pass


def get_conversation(project_id, conversation_id):
    """Get full conversation details including history, original query, and result"""
    # TODO: Implementation needed
    pass


def update_conversation(project_id, conversation_id):
    """Update/save conversation with initial analysis data"""
    # TODO: Implementation needed
    pass


def delete_conversation(project_id, conversation_id):
    """Delete a conversation"""
    # TODO: Implementation needed
    pass


def delete_project(project_id):
    """Delete a project and all its data - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def get_presigned_upload_url(project_id):
    """
    Get pre-signed URLs for direct S3 upload.
    This bypasses CloudFront/WAF by uploading directly to S3.
    
    Request body: { "files": [{"filename": "doc.pdf", "content_type": "application/pdf"}, ...] }
    Response: { "upload_urls": [{"filename": "...", "upload_url": "...", "doc_id": "..."}, ...] }
    """
    # TODO: Implementation needed
    pass


def confirm_upload(project_id):
    """
    Confirm that files have been uploaded to S3 and process them.
    
    Request body: { "files": [{"doc_id": "...", "filename": "...", "s3_key": "..."}, ...] }
    """
    # TODO: Implementation needed
    pass


def upload_documents(project_id):
    """Upload multiple documents to a project - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def index_project_documents(project_id):
    """Index all project documents in Pinecone with streaming progress - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def background_index_documents(task_id, project_id, user_email):
    """
    Background function to index documents.
    This runs in a separate thread and continues even if client disconnects.
    """
    # TODO: Implementation needed
    pass


def start_background_indexing(project_id):
    """
    Start background indexing for a project.
    Returns immediately with a task ID that can be polled for status.
    
    This is the preferred method as it continues even if the user refreshes the page.
    """
    # TODO: Implementation needed
    pass


def get_indexing_status(project_id):
    """
    Get the status of the current or most recent indexing task for a project.
    Poll this endpoint to track indexing progress.
    """
    # TODO: Implementation needed
    pass


def cancel_indexing(project_id):
    """Cancel an active indexing task"""
    # TODO: Implementation needed
    pass


def run_sub_query(query_embedding_func, index, namespace, sub_query, top_k):
    """Helper function to run a sub-query and get relevant chunks"""
    # TODO: Implementation needed
    pass


def analyze_document_phase(doc_name, chunks, query, phase_num, total_phases):
    """Analyze a phase/portion of a document - returns STRUCTURED findings with real quotes"""
    # TODO: Implementation needed
    pass


def analyze_single_document(doc_name, all_chunks, query):
    """Analyze a single document, splitting into phases if too large"""
    # TODO: Implementation needed
    pass


def is_broad_query(query):
    """Detect if query requires comprehensive document-by-document analysis"""
    # TODO: Implementation needed
    pass


def call_nova_pro_sync(prompt, system_prompt, max_tokens):
    """Synchronous call to Nova Pro for intermediate analysis"""
    # TODO: Implementation needed
    pass


def query_analysis(project_id):
    """Run analysis query across project documents with streaming response - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def export_results():
    """Export analysis results as PDF or CSV"""
    # TODO: Implementation needed
    pass


def delete_document(project_id, doc_id):
    """Delete a single document from a project - only accessible by project owner"""
    # TODO: Implementation needed
    pass


def synthesis_query(project_id):
    """
    Synthesis mode - Chat-style multi-document question answering.
    
    This endpoint provides a streamlined chat experience where:
    1. User asks a question
    2. Agent searches all documents
    3. Agent shows thinking process
    4. Agent synthesizes answer from multiple sources
    
    SSE streaming response with thinking steps and content.
    """
    # TODO: Implementation needed
    pass


def health_check():
    """Health check for document analysis API"""
    # TODO: Implementation needed
    pass


def register_document_analysis_routes(app):
    """Register document analysis routes with Flask app"""
    # TODO: Implementation needed
    pass


def register_document_analysis_routes(app):
    """Register document analysis routes with Flask app"""
    # Add route decorators
    document_analysis_bp.route('/api/analysis/projects', methods=['GET', 'POST'])(list_projects)
    document_analysis_bp.route('/api/analysis/projects/<project_id>', methods=['GET', 'PUT', 'DELETE'])(get_project)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/conversations', methods=['GET'])(list_conversations)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/conversations/<conversation_id>', methods=['GET', 'PUT', 'DELETE'])(get_conversation)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/presigned-upload', methods=['POST'])(get_presigned_upload_url)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/confirm-upload', methods=['POST'])(confirm_upload)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/upload', methods=['POST'])(upload_documents)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/index', methods=['POST'])(index_project_documents)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/index/start', methods=['POST'])(start_background_indexing)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/index/status', methods=['GET'])(get_indexing_status)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/index/cancel', methods=['POST'])(cancel_indexing)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/query', methods=['POST'])(query_analysis)
    document_analysis_bp.route('/api/analysis/export', methods=['POST'])(export_results)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/documents/<doc_id>', methods=['DELETE'])(delete_document)
    document_analysis_bp.route('/api/analysis/projects/<project_id>/synthesis', methods=['POST'])(synthesis_query)
    document_analysis_bp.route('/api/analysis/health', methods=['GET'])(health_check)
    
    app.register_blueprint(document_analysis_bp)
    print("✅ Document Analysis API routes registered")

