"""
Document Analysis Service — pure-Python business logic.

Extracted from document_analysis_api.py (Flask blueprint removed).
Contains: S3 helpers, Pinecone search, Bedrock LLM calls, BM25 hybrid
search, conversation management, document processing, background indexing.
"""

import os
import json
import boto3
from botocore.config import Config
import io
import uuid
import time
import re
import traceback
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from pinecone import Pinecone
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
import PyPDF2
import docx
import csv
from rank_bm25 import BM25Okapi
import numpy as np
from deep_agent import create_deep_agent, WorkspaceManager
from background_tasks import (
    TaskStatus, create_task, get_task, get_active_task_for_project,
    update_task, cancel_task, is_task_cancelled, run_in_background
)

load_dotenv()

# ==========================================
# CONFIGURATION
# ==========================================

AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
ANALYSIS_S3_REGION = os.getenv("ANALYSIS_S3_REGION", "eu-north-1")
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
UPLOAD_BUCKET = os.getenv("UPLOAD_BUCKET") or os.getenv("S3_BUCKET")
ANALYSIS_INDEX_NAME = os.getenv("ANALYSIS_INDEX_NAME", "index-dense-3skszr9")
ANALYSIS_INDEX_HOST = os.getenv("ANALYSIS_INDEX_HOST", "https://index-dense-3skszr9.svc.aped-4627-b74a.pinecone.io")
S3_METADATA_PREFIX = "analysis-projects"

# Models
NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"

# Chunking configuration
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200

# ==========================================
# INITIALIZE CLIENTS
# ==========================================

s3_client = boto3.client(
    "s3",
    region_name=ANALYSIS_S3_REGION,
    endpoint_url=f"https://s3.{ANALYSIS_S3_REGION}.amazonaws.com",
)

# Bedrock client with timeout configuration
bedrock_config = Config(
    read_timeout=120,      # 2 minutes for streaming responses
    connect_timeout=10,    # 10 seconds to establish connection
    retries={'max_attempts': 2}
)
bedrock_runtime = boto3.client("bedrock-runtime", region_name=AWS_REGION, config=bedrock_config)

# Initialize Pinecone
pc = Pinecone(api_key=PINECONE_API_KEY) if PINECONE_API_KEY else None
analysis_index = None
_pinecone_last_check = 0
_pinecone_check_interval = 60  # Re-validate connection every 60 seconds

def _init_pinecone_index():
    """Initialize or reinitialize the Pinecone index connection."""
    global analysis_index
    try:
        if pc:
            analysis_index = pc.Index(
                name=ANALYSIS_INDEX_NAME,
                host=ANALYSIS_INDEX_HOST
            )
            print(f"✅ Connected to Document Analysis Pinecone index")
            return True
    except Exception as e:
        print(f"⚠️ Could not connect to Document Analysis index: {e}")
        analysis_index = None
    return False

def ensure_pinecone_connection() -> bool:
    """
    Ensure Pinecone connection is valid. Returns True if connected.
    Performs periodic health checks and reconnects if needed.
    """
    global analysis_index, _pinecone_last_check
    
    current_time = time.time()
    
    # Quick return if recently checked
    if analysis_index and (current_time - _pinecone_last_check) < _pinecone_check_interval:
        return True
    
    # Validate connection with a lightweight operation
    try:
        if analysis_index:
            # Simple describe_index_stats is lightweight
            analysis_index.describe_index_stats()
            _pinecone_last_check = current_time
            return True
    except Exception as e:
        print(f"⚠️ Pinecone connection check failed: {e}")
        analysis_index = None
    
    # Try to reconnect
    if _init_pinecone_index():
        _pinecone_last_check = current_time
        return True
    
    return False

# Initial connection
_init_pinecone_index()

# ==========================================
# SYSTEM PROMPTS - DYNAMIC DOMAIN DETECTION
# ==========================================

# Domain-specific analysis contexts - auto-selected based on document content
DOMAIN_CONTEXTS = {
    'climate_health': """Analysis context: Climate and health policy ecosystem across multilateral fora (G20, COP, WHA).
Key domains: Policy patterns, power dynamics, actor relationships, language evolution, funding gaps, governance shifts.
Focus on: Emerging patterns, influence changes, narrative framing, strategic opportunities.""",
    
    'financial': """Analysis context: Financial documents, reports, and fiscal data.
Key domains: Revenue/expense analysis, budget allocations, financial trends, ROI metrics, cost structures.
Focus on: Numerical accuracy, trend identification, comparative analysis, financial health indicators.""",
    
    'legal': """Analysis context: Legal documents, contracts, and regulatory materials.
Key domains: Obligations, rights, liabilities, compliance requirements, terms and conditions, legal definitions.
Focus on: Precise language interpretation, clause analysis, risk identification, compliance gaps.""",
    
    'technical': """Analysis context: Technical documentation, specifications, and engineering materials.
Key domains: System architecture, requirements, specifications, procedures, technical standards.
Focus on: Accuracy, completeness, technical feasibility, implementation details.""",
    
    'research': """Analysis context: Academic and research publications.
Key domains: Methodology, findings, literature review, data analysis, conclusions, citations.
Focus on: Evidence quality, research gaps, methodology rigor, findings synthesis.""",
    
    'business': """Analysis context: Business documents, proposals, and strategic materials.
Key domains: Market analysis, competitive landscape, strategy, operations, stakeholders.
Focus on: Strategic insights, actionable recommendations, risk assessment, opportunity identification.""",
    
    'general': """Analysis context: General document analysis.
Key domains: Key themes, main arguments, supporting evidence, conclusions, recommendations.
Focus on: Comprehensive understanding, accurate summarization, evidence-based insights."""
}

def detect_document_domain(project: dict, use_llm: bool = True) -> str:
    """
    Auto-detect the domain of documents in a project.
    
    Uses a two-phase approach:
    1. FAST: Keyword-based detection for obvious cases
    2. SMART: LLM-based detection for ambiguous cases
    
    Args:
        project: Project metadata dict
        use_llm: Whether to use LLM for ambiguous cases (default True)
        
    Returns:
        Domain key (climate_health, financial, legal, technical, research, business, or general)
    """
    documents = project.get('documents', [])
    if not documents:
        return 'general'
    
    # Collect filenames and any available metadata
    filenames = [d.get('filename', '').lower() for d in documents]
    all_text = ' '.join(filenames)
    
    # Add document contexts if available
    for doc in documents:
        if doc.get('context'):
            all_text += ' ' + doc.get('context', '').lower()
    
    # Phase 1: Fast keyword-based detection
    domain_keywords = {
        'climate_health': ['climate', 'health', 'cop', 'who', 'pandemic', 'g20', 'wha', 'unfccc', 'adaptation', 'emissions', 'sdg'],
        'financial': ['financial', 'budget', 'revenue', 'expense', 'fiscal', 'quarterly', 'annual report', 'balance sheet', 'income statement', 'audit'],
        'legal': ['contract', 'agreement', 'legal', 'terms', 'liability', 'compliance', 'regulation', 'law', 'clause', 'obligation'],
        'technical': ['technical', 'specification', 'architecture', 'system', 'api', 'documentation', 'engineering', 'requirements', 'design'],
        'research': ['research', 'study', 'methodology', 'findings', 'abstract', 'literature', 'hypothesis', 'journal', 'academic', 'peer'],
        'business': ['business', 'strategy', 'market', 'proposal', 'competitive', 'stakeholder', 'roadmap', 'plan', 'executive']
    }
    
    # Score each domain
    domain_scores = {}
    for domain, keywords in domain_keywords.items():
        score = sum(1 for kw in keywords if kw in all_text)
        domain_scores[domain] = score
    
    # If clear winner (3+ keyword matches), use it
    best_domain = max(domain_scores, key=domain_scores.get)
    if domain_scores[best_domain] >= 3:
        return best_domain
    
    # Phase 2: LLM-based detection for ambiguous cases
    if use_llm and domain_scores[best_domain] < 3:
        try:
            # Build context for LLM
            file_list = ', '.join(filenames[:10])
            context_preview = all_text[:2000]
            
            domain_prompt = f"""Based on these document filenames and content preview, classify the document domain.

FILENAMES: {file_list}

CONTENT PREVIEW: {context_preview}

DOMAINS (choose one):
- climate_health: Climate change, public health, pandemics, WHO/COP/G20 health
- financial: Financial reports, budgets, accounting, fiscal documents
- legal: Contracts, agreements, compliance, regulations
- technical: Technical specs, system docs, engineering, APIs
- research: Academic papers, studies, methodology, literature
- business: Strategy docs, market analysis, proposals, stakeholders
- general: Mixed or doesn't fit above categories

Respond with ONLY the domain key (e.g., "financial" or "general")."""

            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": domain_prompt}]}],
                inferenceConfig={"maxTokens": 20, "temperature": 0}
            )
            
            detected = response['output']['message']['content'][0]['text'].strip().lower()
            
            # Validate response
            valid_domains = ['climate_health', 'financial', 'legal', 'technical', 'research', 'business', 'general']
            if detected in valid_domains:
                return detected
            
            # Try to match partial response
            for domain in valid_domains:
                if domain in detected:
                    return domain
                    
        except Exception as e:
            print(f"Error in LLM domain detection: {e}")
    
    # Fallback to keyword-based result
    if domain_scores[best_domain] >= 2:
        return best_domain
    return 'general'

def get_dynamic_system_context(project: dict) -> str:
    """
    Get dynamic system context based on project's document domain.
    Can also use project-level metadata if set.
    """
    # Check if project has explicit domain set
    explicit_domain = project.get('domain')
    if explicit_domain and explicit_domain in DOMAIN_CONTEXTS:
        return DOMAIN_CONTEXTS[explicit_domain]
    
    # Auto-detect domain
    detected_domain = detect_document_domain(project)
    return DOMAIN_CONTEXTS.get(detected_domain, DOMAIN_CONTEXTS['general'])


# ==========================================
# DYNAMIC PROJECT PROFILING
# ==========================================
# Profile cache to avoid re-computing during a session
_profile_cache = {}

def profile_project_documents(project_id: str, documents: List[Dict], doc_texts: Dict[str, str] = None, 
                               project_description: str = "") -> Dict:
    """
    Analyze uploaded documents to create a project profile.
    This profile enables dynamic, context-aware behavior.
    
    Args:
        project_id: The project ID
        documents: List of document metadata dicts
        doc_texts: Optional dict of {doc_id: full_text} for better profiling
        project_description: User-provided project description for context
        
    Returns:
        Profile dict with domain, entities, topics, keywords, example_queries
    """
    if not documents and not project_description:
        return {
            'domain': 'general',
            'sub_domain': 'general documents',
            'key_entities': [],
            'key_topics': [],
            'domain_keywords': [],
            'example_queries': ['Summarize the key findings', 'What are the main topics?'],
            'terminology': [],
            'project_description': ''
        }
    
    # Collect text samples for analysis
    combined_text = ""
    filenames = []
    
    for doc in documents:
        filename = doc.get('filename', '')
        filenames.append(filename)
        
        # Use provided text or context
        if doc_texts and doc.get('doc_id') in doc_texts:
            combined_text += doc_texts[doc.get('doc_id')][:5000] + "\n"
        elif doc.get('context'):
            combined_text += doc.get('context') + "\n"
    
    # Build context with PROJECT DESCRIPTION prominently featured
    context_parts = []
    
    # User-provided description is valuable - prioritize it
    if project_description:
        context_parts.append(f"PROJECT DESCRIPTION (user-provided): {project_description}")
    
    if filenames:
        context_parts.append(f"Filenames: {', '.join(filenames)}")
    
    if combined_text:
        context_parts.append(f"Document excerpts:\n{combined_text}")
    
    combined_text = "\n\n".join(context_parts)
    
    # Use LLM to extract comprehensive profile
    profile_prompt = f"""Analyze these document excerpts and extract a comprehensive profile.

DOCUMENTS:
{combined_text[:15000]}

Return a JSON object with these fields:

1. "domain": Primary domain (one of: financial, legal, technical, research, medical, policy, climate_health, business, government, academic, general)

2. "sub_domain": More specific category (e.g., "quarterly earnings report", "employment contract", "climate policy analysis", "medical research")

3. "key_entities": List of 10-15 important named entities found in the documents (organizations, people, events, products, programs, locations). ONLY include entities actually mentioned.

4. "key_topics": List of 5-10 main topics/themes discussed in these specific documents

5. "domain_keywords": List of 15-20 domain-specific terms that appear in these documents (jargon, technical terms, acronyms)

6. "example_queries": Generate 5 example questions a user would likely ask about THESE SPECIFIC documents (not generic questions)

7. "terminology": List of 5-10 acronyms or technical terms with brief explanations

Return ONLY valid JSON, no markdown formatting."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": profile_prompt}]}],
            inferenceConfig={"maxTokens": 1500, "temperature": 0.3}
        )
        
        profile_text = response['output']['message']['content'][0]['text'].strip()
        
        # Clean up JSON if wrapped in code blocks
        if profile_text.startswith('```'):
            profile_text = profile_text.split('\n', 1)[1]
            if '```' in profile_text:
                profile_text = profile_text.rsplit('```', 1)[0]
        
        profile = json.loads(profile_text)
        
        # Ensure all fields exist
        profile.setdefault('domain', 'general')
        profile.setdefault('sub_domain', 'general documents')
        profile.setdefault('key_entities', [])
        profile.setdefault('key_topics', [])
        profile.setdefault('domain_keywords', [])
        profile.setdefault('example_queries', ['Summarize the key findings'])
        profile.setdefault('terminology', [])
        
        # Store the project description for later use
        profile['project_description'] = project_description
        
        # Cache the profile
        _profile_cache[project_id] = profile
        
        print(f"✅ Generated profile for project {project_id}: domain={profile['domain']}, entities={len(profile['key_entities'])}, has_description={bool(project_description)}")
        return profile
        
    except Exception as e:
        print(f"Error generating project profile: {e}")
        # Return basic profile from filename analysis
        return _fallback_profile_from_filenames(filenames)


def _fallback_profile_from_filenames(filenames: List[str]) -> Dict:
    """Generate basic profile from filenames when LLM fails."""
    all_names = ' '.join(filenames).lower()
    
    # Simple domain detection from filenames
    domain = 'general'
    if any(kw in all_names for kw in ['financial', 'budget', 'quarterly', 'earnings', 'revenue']):
        domain = 'financial'
    elif any(kw in all_names for kw in ['contract', 'agreement', 'legal', 'terms']):
        domain = 'legal'
    elif any(kw in all_names for kw in ['climate', 'health', 'cop', 'g20', 'who']):
        domain = 'climate_health'
    elif any(kw in all_names for kw in ['research', 'study', 'paper', 'journal']):
        domain = 'research'
    elif any(kw in all_names for kw in ['technical', 'spec', 'api', 'architecture']):
        domain = 'technical'
    
    return {
        'domain': domain,
        'sub_domain': f'{domain} documents',
        'key_entities': [],
        'key_topics': [],
        'domain_keywords': [],
        'example_queries': ['Summarize the key findings', 'What are the main topics?'],
        'terminology': []
    }


def get_project_profile(project_id: str) -> Optional[Dict]:
    """
    Get the profile for a project (from cache or metadata).
    """
    # Check cache first
    if project_id in _profile_cache:
        return _profile_cache[project_id]
    
    # Load from project metadata
    try:
        project = load_project_metadata(project_id)
        if project and 'profile' in project:
            profile = project['profile']
            _profile_cache[project_id] = profile
            return profile
    except Exception as e:
        print(f"Error loading project profile: {e}")
    
    return None


def save_project_profile(project_id: str, profile: Dict) -> bool:
    """
    Save a profile to project metadata.
    """
    try:
        project = load_project_metadata(project_id)
        if project:
            project['profile'] = profile
            project['profile_updated_at'] = datetime.now().isoformat()
            save_project_metadata(project_id, project)
            _profile_cache[project_id] = profile
            return True
    except Exception as e:
        print(f"Error saving project profile: {e}")
    return False

CHAT_SYSTEM_PROMPT = """You are a knowledgeable research assistant having a conversation about documents.

DOCUMENT EXCERPTS:
{context}

USER QUESTION:
{query}

RESPONSE GUIDELINES:

1. MATCH YOUR RESPONSE TO THE USER'S REQUEST:
   - If they ask "tell me more" or "explain in depth" → Give a flowing, detailed explanation
   - If they ask "summarize" → Give a structured summary
   - If they ask a specific question → Answer directly
   - If they ask for comparison → Compare and contrast naturally

2. BE CONVERSATIONAL, NOT TEMPLATED:
   - Do NOT force every answer into "Key Findings / Evidence Table / Analysis / Recommendations"
   - Write naturally like you're explaining to a colleague
   - Use paragraphs, not just bullet points
   - Let the content flow logically

3. BE SPECIFIC WITH EVIDENCE:
   - Include specific names, numbers, dates when available
   - Cite sources: [Doc 1], [Doc 2], etc.
   - Quote directly when useful: "exact quote" [Doc 3]

4. ADAPT FORMAT TO CONTENT:
   - Tables are great for comparisons
   - Paragraphs are great for explanations
   - Bullet points are great for lists
   - Choose what fits the content, don't force a format

5. DEPTH OVER TEMPLATE:
   When user asks for "more detail" or "in depth":
   - Explain the WHY and HOW, not just WHAT
   - Connect ideas and show relationships
   - Provide context and background
   - Discuss implications and significance

Respond naturally and helpfully. Match your format to what the user actually needs."""

INTELLIGENT_ANALYSIS_PROMPT = """You are an expert analyst helping a user understand their documents.

ANALYSIS CONTEXT:
{system_context}

DOCUMENT EXCERPTS (numbered for consistent reference):
{context}

USER QUERY:
{query}

RESPONSE APPROACH - ADAPT TO THE USER'S NEED:

**IF USER ASKS FOR INITIAL ANALYSIS/SUMMARY:**
Provide structured findings with:
- Key findings with specific evidence
- Citations [Doc 1], [Doc 2]
- A brief evidence table if comparing multiple sources
- Concise recommendations if appropriate

**IF USER ASKS "TELL ME MORE" / "EXPLAIN IN DEPTH" / "ELABORATE":**
Drop the template entirely. Instead:
- Write flowing paragraphs that deeply explain the topic
- Connect ideas and show cause-effect relationships
- Provide historical context and background
- Explain the significance and implications
- Discuss how different actors/documents relate to each other
- Use a conversational, educational tone
- Still cite sources naturally within the text [Doc 3]

**IF USER ASKS A SPECIFIC QUESTION:**
Answer directly and specifically, then expand if helpful.

SPECIFICITY RULES (always apply):
- Name specific organizations, people, programs
- Include numbers, percentages, dates when available
- Quote directly: "exact quote" [Doc 5]
- Be concrete: use specific names, events, dates - not vague terms
- If info is vague in source, say so: "The document mentions 'mechanisms' without specifics [Doc 2]"

CITATION FORMAT:
- [Doc 1], [Doc 2], etc. for references
- "direct quote" [Doc 3] for quotations

KEY PRINCIPLE: Let the USER'S QUESTION determine your format. 
- "Summarize" → Structured summary
- "Explain in depth" → Detailed paragraphs
- "Compare X and Y" → Comparison (table or prose)
- "What is..." → Direct answer with context

Do NOT force every response into the same template. Be helpful, specific, and responsive to what the user actually wants."""


STATISTICS_EXTRACTION_PROMPT = """Answer this specific question using numerical data from the documents.

DOCUMENT EXCERPTS:
{context}

USER QUESTION:
{query}

INSTRUCTIONS:

1. DIRECTLY ANSWER the user's specific question
2. Extract ONLY numbers that are RELEVANT to what the user asked
3. IGNORE unrelated numbers (page numbers, reference numbers, unrelated dates, etc.)

WRONG APPROACH (too broad):
Dumping all numbers found in the document regardless of relevance.

CORRECT APPROACH (focused):
- If user asks about "funding by organization" → show only funding amounts organized by organization
- If user asks about specific events/topics → show only data related to those specific items
- If user asks about "percentages" → show only percentages

FORMAT (use markdown table):
| Organization/Entity | Value | Context | Source |
|---------------------|-------|---------|--------|
| [Relevant to question] | [ACTUAL NUMBER] | [Brief context] | [Doc X] |

IMPORTANT:
- Be SELECTIVE - only include numbers that answer the specific question
- If the exact data requested isn't available, clearly state what IS available
- Do NOT include metric definitions without actual values
- Include citations [Doc X] for each number"""


# ==========================================
# HELPER FUNCTIONS - S3 & METADATA
# ==========================================

def get_project_metadata_key(project_id: str) -> str:
    """Get S3 key for project metadata file"""
    return f"{S3_METADATA_PREFIX}/{project_id}/metadata.json"


def get_project_namespace(project_id: str) -> str:
    """Get Pinecone namespace for a project"""
    return f"project-{project_id}"


def extract_year_source_with_llm(filename: str, content_sample: str) -> Tuple[Optional[str], Optional[str]]:
    """Use LLM to extract year and source - generic for any document index"""
    prompt = f"""Analyze this document and extract:
1. The year(s) mentioned (return the primary/most relevant year)
2. The source/organization (e.g., WHO, UNFCCC, World Bank)

Document filename: {filename}
Content sample (first 2000 chars):
{content_sample[:2000]}

Return JSON:
{{"year": "YYYY or null", "source": "Organization name or null"}}
"""
    try:
        response = call_nova_pro_sync(prompt, "Extract year and source from document.", max_tokens=200)
        json_match = re.search(r'\{[^}]+\}', response)
        if json_match:
            parsed = json.loads(json_match.group())
            year = parsed.get('year')
            source = parsed.get('source')
            return year, source
    except Exception as e:
        print(f"Error extracting year/source: {e}")
    return None, None


def extract_sentence_around_match(text: str, match_start: int, match_end: int) -> str:
    """Extract the full sentence containing a match"""
    sentence_end_pattern = re.compile(r'[.!?]\s')
    
    # Find start of sentence
    start = text.rfind('. ', 0, match_start)
    start = start + 2 if start != -1 else 0
    
    # Find end of sentence
    end_match = sentence_end_pattern.search(text, match_end)
    end = end_match.end() if end_match else len(text)
    
    return text[start:end].strip()


def extract_all_sentences_with_term(text: str, pattern: str, max_sentences: int = 5) -> List[str]:
    """Extract all sentences containing a term match"""
    sentences = []
    for match in re.finditer(pattern, text, re.IGNORECASE):
        sentence = extract_sentence_around_match(text, match.start(), match.end())
        if sentence not in sentences:
            sentences.append(sentence)
        if len(sentences) >= max_sentences:
            break
    return sentences


def save_project_metadata(project_id: str, metadata: Dict) -> bool:
    """Save project metadata to S3"""
    key = get_project_metadata_key(project_id)
    try:
        s3_client.put_object(
            Bucket=UPLOAD_BUCKET,
            Key=key,
            Body=json.dumps(metadata, default=str),
            ContentType='application/json'
        )
        return True
    except Exception as e:
        print(f"Error saving project metadata: {e}")
        return False


def load_project_metadata(project_id: str) -> Optional[Dict]:
    """Load project metadata from S3"""
    key = get_project_metadata_key(project_id)
    try:
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        return json.loads(response['Body'].read().decode('utf-8'))
    except s3_client.exceptions.NoSuchKey:
        return None
    except Exception as e:
        print(f"Error loading project metadata: {e}")
        return None


def list_all_projects(user_email: Optional[str] = None) -> List[Dict]:
    """
    List all projects from S3, optionally filtered by user email
    
    Args:
        user_email: If provided, only return projects belonging to this user
    """
    projects = []
    try:
        paginator = s3_client.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=UPLOAD_BUCKET, Prefix=f"{S3_METADATA_PREFIX}/"):
            for obj in page.get('Contents', []):
                if obj['Key'].endswith('/metadata.json'):
                    # Extract project_id from path
                    project_path = obj['Key'].replace(f"{S3_METADATA_PREFIX}/", "").replace("/metadata.json", "")
                    project_id = project_path
                    
                    metadata = load_project_metadata(project_id)
                    if metadata:
                        # Filter by user if provided
                        if user_email:
                            project_owner = metadata.get('user_email', metadata.get('owner', ''))
                            if project_owner.lower() != user_email.lower():
                                continue
                        projects.append(metadata)
        
        # Sort by created date descending
        projects.sort(key=lambda x: x.get('created_at', ''), reverse=True)
    except Exception as e:
        print(f"Error listing projects: {e}")
    return projects


def verify_project_ownership(project_id: str, user_email: str) -> Tuple[bool, Optional[Dict], Optional[str]]:
    """
    Verify that a user owns a project
    
    Returns:
        Tuple of (is_owner, project_metadata, error_message)
    """
    import sys
    print(f"[OWNERSHIP CHECK] Verifying {user_email} owns {project_id}", file=sys.stderr)
    
    metadata = load_project_metadata(project_id)
    if not metadata:
        return False, None, "Project not found"
    
    project_owner = metadata.get('user_email', metadata.get('owner', ''))
    project_owner_normalized = project_owner.lower().strip()
    user_email_normalized = user_email.lower().strip()
    
    if project_owner_normalized == user_email_normalized:
        print(f"[OWNERSHIP CHECK] MATCH: access granted", file=sys.stderr)
        return True, metadata, None
    else:
        print(f"[OWNERSHIP CHECK] MISMATCH: {project_owner_normalized} != {user_email_normalized}", file=sys.stderr)
        return False, metadata, "Access denied - you don't own this project"


# ==========================================
# HELPER FUNCTIONS - CONVERSATIONS
# ==========================================

# Context window settings for AWS Nova Pro (300K token context window)
# ~4 chars per token, but we reserve space for document context + response
MAX_CONTEXT_CHARS = 400000  # ~100K tokens for conversation history
RECENT_MESSAGES_TO_KEEP = 20  # Keep last 20 messages in full
SUMMARIZE_THRESHOLD_CHARS = 300000  # Only summarize when history exceeds ~75K tokens


def sanitize_conversation_id(conversation_id: str) -> str:
    """
    Validate and sanitize conversation ID to prevent path traversal.
    Returns sanitized ID or generates a new one if invalid.
    """
    if not conversation_id:
        return str(uuid.uuid4())
    
    # Allow format: conv-TIMESTAMP-RANDOM or UUID format
    valid_pattern = r'^(conv-[0-9]+-[a-z0-9]+|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$'
    if re.match(valid_pattern, conversation_id, re.IGNORECASE):
        return conversation_id
    
    # Invalid format - generate new ID
    print(f"⚠️ Invalid conversation_id format: {conversation_id[:50]}... - generating new ID")
    return str(uuid.uuid4())


def get_conversation_key(project_id: str, conversation_id: str) -> str:
    """Get S3 key for conversation history"""
    # Ensure conversation_id is sanitized
    safe_conv_id = sanitize_conversation_id(conversation_id)
    return f"{S3_METADATA_PREFIX}/{project_id}/conversations/{safe_conv_id}.json"


def summarize_conversation_history(messages: List[Dict]) -> str:
    """
    Use LLM to summarize older conversation history.
    This creates a condensed version of the conversation for context.
    """
    if not messages:
        return ""
    
    # Build conversation text
    conv_text = "\n\n".join([
        f"{msg['role'].upper()}: {msg['content'][:1500]}"
        for msg in messages
    ])
    
    summary_prompt = f"""Summarize this conversation between a user and an AI assistant analyzing documents.
Preserve:
- Key topics discussed
- Important findings mentioned
- Specific document references (Doc numbers)
- Any conclusions or decisions made
- What the user was asking about

Conversation:
{conv_text[:12000]}

Provide a concise summary (300-500 words) that captures the essential context needed for continuing this conversation:"""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": summary_prompt}]}],
            inferenceConfig={"maxTokens": 600, "temperature": 0.3}
        )
        return response['output']['message']['content'][0]['text']
    except Exception as e:
        print(f"Error summarizing conversation: {e}")
        # Fallback: return truncated version
        return f"[Previous discussion covered: {conv_text[:1000]}...]"


def save_conversation_state(project_id: str, conversation_id: str, 
                            history: List[Dict], summary: str = "", 
                            metadata: Optional[Dict] = None) -> bool:
    """
    Save full conversation state including history and summary.
    Production-grade: stores complete history + rolling summary.
    """
    key = get_conversation_key(project_id, conversation_id)
    try:
        data = {
            'conversation_id': conversation_id,
            'project_id': project_id,
            'history': history,  # Full history
            'summary': summary,  # Summary of older messages
            'message_count': len(history),
            'created_at': metadata.get('created_at') if metadata else datetime.now().isoformat(),
            'updated_at': datetime.now().isoformat()
        }
        if metadata:
            data.update(metadata)
            
        s3_client.put_object(
            Bucket=UPLOAD_BUCKET,
            Key=key,
            Body=json.dumps(data, default=str),
            ContentType='application/json'
        )
        return True
    except Exception as e:
        print(f"Error saving conversation state: {e}")
        return False


def load_conversation_state(project_id: str, conversation_id: str) -> Dict:
    """
    Load conversation state including history and summary.
    Returns structured data for context management.
    """
    key = get_conversation_key(project_id, conversation_id)
    try:
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        data = json.loads(response['Body'].read().decode('utf-8'))
        return {
            'history': data.get('history', []),
            'summary': data.get('summary', ''),
            'message_count': data.get('message_count', 0),
            'metadata': data
        }
    except s3_client.exceptions.NoSuchKey:
        return {'history': [], 'summary': '', 'message_count': 0, 'metadata': {}}
    except Exception as e:
        print(f"Error loading conversation state: {e}")
        return {'history': [], 'summary': '', 'message_count': 0, 'metadata': {}}


def get_conversation_context(project_id: str, conversation_id: str) -> Dict:
    """
    Get optimized conversation context for LLM.
    Implements sliding window with summarization like ChatGPT/Claude.
    
    Returns:
        - context_text: Formatted string for LLM prompt
        - summary: Summary of older messages (if any)
        - recent_messages: List of recent message dicts
        - needs_summarization: Whether to summarize after this turn
    """
    state = load_conversation_state(project_id, conversation_id)
    history = state['history']
    existing_summary = state['summary']
    
    if not history:
        return {
            'context_text': '',
            'summary': '',
            'recent_messages': [],
            'full_history': [],
            'needs_summarization': False,
            'summarized_up_to': 0
        }
    
    # Calculate total history size
    total_chars = sum(len(msg.get('content', '')) for msg in history)
    
    # Check if we need to create/update summary
    needs_summarization = False
    summary = existing_summary
    
    if total_chars > SUMMARIZE_THRESHOLD_CHARS and len(history) > RECENT_MESSAGES_TO_KEEP:
        # We have a lot of history - use summary + recent messages
        messages_to_summarize = history[:-RECENT_MESSAGES_TO_KEEP]
        recent_messages = history[-RECENT_MESSAGES_TO_KEEP:]
        
        # Check if we need to update the summary
        summarized_count = len(messages_to_summarize)
        if not existing_summary or summarized_count > state.get('summarized_up_to', 0) + 4:
            # Generate new summary including older messages
            summary = summarize_conversation_history(messages_to_summarize)
            needs_summarization = True  # Flag to save updated summary
    else:
        # History is small enough - use full history
        recent_messages = history
        summary = existing_summary
    
    # Build context text
    context_parts = []
    
    if summary:
        context_parts.append(f"CONVERSATION SUMMARY (earlier discussion):\n{summary}")
    
    if recent_messages:
        recent_text = "\n\n".join([
            f"{msg['role'].upper()}: {msg['content']}"
            for msg in recent_messages
        ])
        context_parts.append(f"RECENT MESSAGES:\n{recent_text}")
    
    context_text = "\n\n---\n\n".join(context_parts)
    
    return {
        'context_text': context_text,
        'summary': summary,
        'recent_messages': recent_messages,
        'full_history': history,
        'needs_summarization': needs_summarization,
        'summarized_up_to': len(history) - len(recent_messages) if summary else 0
    }


def append_and_manage_conversation(project_id: str, conversation_id: str, 
                                   user_message: str, assistant_response: str,
                                   max_retries: int = 3) -> bool:
    """
    Append messages and manage context window.
    This is the main function for updating conversations.
    
    Uses optimistic locking with retry to handle race conditions.
    """
    for attempt in range(max_retries):
        try:
            state = load_conversation_state(project_id, conversation_id)
            history = state['history']
            current_version = state.get('metadata', {}).get('version', 0)
            
            # Append new messages with unique IDs to detect duplicates
            msg_timestamp = datetime.now().isoformat()
            user_msg_id = f"{msg_timestamp}-user"
            assistant_msg_id = f"{msg_timestamp}-assistant"
            
            # Check for duplicate (in case of retry after partial success)
            existing_ids = [m.get('msg_id') for m in history[-4:] if m.get('msg_id')]
            if user_msg_id in existing_ids:
                # Already saved - skip
                return True
            
            history.append({
                'role': 'user', 
                'content': user_message, 
                'timestamp': msg_timestamp,
                'msg_id': user_msg_id
            })
            history.append({
                'role': 'assistant', 
                'content': assistant_response, 
                'timestamp': msg_timestamp,
                'msg_id': assistant_msg_id
            })
            
            # Check if we need to update summary
            total_chars = sum(len(msg.get('content', '')) for msg in history)
            summary = state.get('summary', '')
            
            if total_chars > SUMMARIZE_THRESHOLD_CHARS and len(history) > RECENT_MESSAGES_TO_KEEP + 4:
                # Summarize older messages
                messages_to_summarize = history[:-RECENT_MESSAGES_TO_KEEP]
                summary = summarize_conversation_history(messages_to_summarize)
            
            # Save updated state with incremented version
            metadata = state.get('metadata', {})
            metadata['summarized_up_to'] = len(history) - RECENT_MESSAGES_TO_KEEP if summary else 0
            metadata['version'] = current_version + 1
            metadata['last_updated'] = msg_timestamp
            
            success = save_conversation_state(project_id, conversation_id, history, summary, metadata)
            if success:
                return True
                
        except Exception as e:
            print(f"Error in append_and_manage_conversation (attempt {attempt + 1}): {e}")
            if attempt < max_retries - 1:
                time.sleep(0.1 * (attempt + 1))  # Exponential backoff
            continue
    
    return False


# Legacy functions for backward compatibility
def save_conversation_history(project_id: str, conversation_id: str, history: List[Dict]) -> bool:
    """Legacy: Save conversation history to S3"""
    return save_conversation_state(project_id, conversation_id, history)


def load_conversation_history(project_id: str, conversation_id: str) -> List[Dict]:
    """Legacy: Load conversation history from S3"""
    state = load_conversation_state(project_id, conversation_id)
    return state['history']


def load_conversation_full(project_id: str, conversation_id: str) -> Optional[Dict]:
    """Load FULL conversation data from S3 including history, analysis_data, and research insights."""
    key = get_conversation_key(project_id, conversation_id)
    try:
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        data = json.loads(response['Body'].read().decode('utf-8'))
        return data
    except s3_client.exceptions.NoSuchKey:
        return None
    except Exception as e:
        print(f"Error loading full conversation: {e}")
        return None


def append_to_conversation(project_id: str, conversation_id: str, user_message: str, assistant_response: str) -> bool:
    """Legacy: Append a message exchange to conversation history"""
    return append_and_manage_conversation(project_id, conversation_id, user_message, assistant_response)


def list_project_conversations(project_id: str) -> List[Dict]:
    """List all conversations for a project with metadata"""
    conversations = []
    prefix = f"{S3_METADATA_PREFIX}/{project_id}/conversations/"
    
    try:
        paginator = s3_client.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=UPLOAD_BUCKET, Prefix=prefix):
            for obj in page.get('Contents', []):
                if obj['Key'].endswith('.json'):
                    conv_id = obj['Key'].replace(prefix, '').replace('.json', '')
                    try:
                        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=obj['Key'])
                        data = json.loads(response['Body'].read().decode('utf-8'))
                        history = data.get('history', [])
                        
                        # Create summary
                        conversations.append({
                            'conversation_id': conv_id,
                            'title': data.get('original_query', history[0]['content'] if history else 'Untitled')[:100],
                            'message_count': len(history),
                            'created_at': data.get('created_at', obj['LastModified'].isoformat()),
                            'updated_at': data.get('updated_at', obj['LastModified'].isoformat())
                        })
                    except Exception as e:
                        print(f"Error loading conversation {conv_id}: {e}")
        
        # Sort by updated date descending
        conversations.sort(key=lambda x: x.get('updated_at', ''), reverse=True)
    except Exception as e:
        print(f"Error listing conversations: {e}")
    
    return conversations


def get_conversation_details(project_id: str, conversation_id: str) -> Optional[Dict]:
    """Get full conversation details including history"""
    key = get_conversation_key(project_id, conversation_id)
    try:
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        data = json.loads(response['Body'].read().decode('utf-8'))
        data['conversation_id'] = conversation_id
        return data
    except s3_client.exceptions.NoSuchKey:
        return None
    except Exception as e:
        print(f"Error getting conversation details: {e}")
        return None


def save_conversation_with_metadata(project_id: str, conversation_id: str, history: List[Dict],
                                     original_query: str, original_result: str, 
                                     sources: List[Dict], analysis_data: Optional[Dict] = None,
                                     doc_index: Optional[List[Dict]] = None) -> bool:
    """Save conversation with additional metadata for history feature"""
    key = get_conversation_key(project_id, conversation_id)
    
    # Load existing data to preserve fields
    existing_data = {}
    try:
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        existing_data = json.loads(response['Body'].read().decode('utf-8'))
    except:
        pass
    
    data = {
        **existing_data,
        'history': history,
        'original_query': original_query,
        'original_result': original_result,
        'sources': sources,
        'analysis_data': analysis_data or existing_data.get('analysis_data'),
        'doc_index': doc_index or existing_data.get('doc_index', []),
        'created_at': existing_data.get('created_at', datetime.now().isoformat()),
        'updated_at': datetime.now().isoformat()
    }
    
    try:
        s3_client.put_object(
            Bucket=UPLOAD_BUCKET,
            Key=key,
            Body=json.dumps(data, default=str),
            ContentType='application/json'
        )
        return True
    except Exception as e:
        print(f"Error saving conversation with metadata: {e}")
        return False


# ==========================================
# HELPER FUNCTIONS - DOCUMENTS
# ==========================================

def get_document_url(project_id: str, doc_id: str, filename: str, expiry: int = 3600) -> Optional[str]:
    """Generate a presigned URL for a document in S3"""
    s3_key = f"{S3_METADATA_PREFIX}/{project_id}/documents/{doc_id}/{filename}"
    try:
        url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': UPLOAD_BUCKET, 'Key': s3_key},
            ExpiresIn=expiry
        )
        return url
    except Exception as e:
        print(f"Error generating document URL: {e}")
        return None


def get_document_urls_for_project(project_id: str) -> Dict[str, str]:
    """Get presigned URLs for all documents in a project, keyed by filename"""
    urls = {}
    try:
        project = load_project_metadata(project_id)
        if project and 'documents' in project:
            for doc in project['documents']:
                doc_id = doc.get('doc_id')
                filename = doc.get('filename')
                if doc_id and filename:
                    url = get_document_url(project_id, doc_id, filename)
                    if url:
                        urls[filename] = url
    except Exception as e:
        print(f"Error getting document URLs: {e}")
    return urls


def delete_project_data(project_id: str) -> Tuple[int, int]:
    """Delete all project data from S3 and Pinecone. Returns (files_deleted, vectors_deleted)"""
    files_deleted = 0
    vectors_deleted = 0
    
    # Delete project data from S3 (metadata, documents, conversations)
    prefix = f"{S3_METADATA_PREFIX}/{project_id}/"
    try:
        paginator = s3_client.get_paginator('list_objects_v2')
        objects_to_delete = []
        
        for page in paginator.paginate(Bucket=UPLOAD_BUCKET, Prefix=prefix):
            for obj in page.get('Contents', []):
                objects_to_delete.append({'Key': obj['Key']})
        
        # Delete in batches of 1000
        for i in range(0, len(objects_to_delete), 1000):
            batch = objects_to_delete[i:i+1000]
            if batch:
                s3_client.delete_objects(Bucket=UPLOAD_BUCKET, Delete={'Objects': batch})
                files_deleted += len(batch)
    except Exception as e:
        print(f"Error deleting S3 data: {e}")
    
    # Delete BM25 index from S3 (stored in separate prefix)
    bm25_prefix = f"{_BM25_S3_PREFIX}/{project_id}/"
    try:
        paginator = s3_client.get_paginator('list_objects_v2')
        bm25_objects = []
        
        for page in paginator.paginate(Bucket=UPLOAD_BUCKET, Prefix=bm25_prefix):
            for obj in page.get('Contents', []):
                bm25_objects.append({'Key': obj['Key']})
        
        if bm25_objects:
            s3_client.delete_objects(Bucket=UPLOAD_BUCKET, Delete={'Objects': bm25_objects})
            files_deleted += len(bm25_objects)
            print(f"🗑️ Deleted BM25 index for project {project_id}")
    except Exception as e:
        print(f"Error deleting BM25 index: {e}")
    
    # Invalidate BM25 cache
    invalidate_bm25_cache(project_id)
    
    # Delete from Pinecone
    if analysis_index:
        try:
            namespace = get_project_namespace(project_id)
            analysis_index.delete(delete_all=True, namespace=namespace)
            vectors_deleted = -1  # Indicates namespace was cleared
        except Exception as e:
            print(f"Error deleting Pinecone data: {e}")
    
    return files_deleted, vectors_deleted


def get_project_index_stats(project_id: str) -> Dict:
    """Get indexing stats for a project from Pinecone"""
    stats = {'vector_count': 0, 'indexed': False}
    
    if analysis_index:
        try:
            namespace = get_project_namespace(project_id)
            index_stats = analysis_index.describe_index_stats()
            ns_stats = index_stats.get('namespaces', {}).get(namespace, {})
            stats['vector_count'] = ns_stats.get('vector_count', 0)
            stats['indexed'] = stats['vector_count'] > 0
        except Exception as e:
            print(f"Error getting index stats: {e}")
    
    return stats


# ==========================================
# DOCUMENT PROCESSING
# ==========================================

def extract_text_from_file(file_content: bytes, filename: str) -> Tuple[str, int]:
    """Extract text from file content and return text with page count"""
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    
    try:
        if ext == 'pdf':
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_content))
            text = ""
            num_pages = len(pdf_reader.pages)
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
            return text, num_pages
        
        elif ext == 'docx':
            doc = docx.Document(io.BytesIO(file_content))
            text = "\n".join([p.text for p in doc.paragraphs])
            num_pages = max(1, len(text) // 1250)
            return text, num_pages
        
        elif ext == 'txt':
            text = file_content.decode('utf-8')
            num_pages = max(1, len(text) // 1250)
            return text, num_pages
        
        else:
            # Try to decode as text
            text = file_content.decode('utf-8', errors='ignore')
            num_pages = max(1, len(text) // 1250)
            return text, num_pages
            
    except Exception as e:
        print(f"Error extracting text from {filename}: {e}")
        return "", 0


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks"""
    chunks = []
    start = 0
    
    while start < len(text):
        end = start + chunk_size
        
        # Try to break at a sentence boundary
        if end < len(text):
            chunk = text[start:end]
            # Look for last period or newline
            last_period = chunk.rfind('. ')
            last_newline = chunk.rfind('\n')
            break_point = max(last_period, last_newline)
            
            if break_point > chunk_size // 2:
                end = start + break_point + 1
        
        chunks.append(text[start:end].strip())
        start = end - overlap
    
    return [c for c in chunks if c]  # Filter empty chunks


def get_embedding(text: str) -> Optional[List[float]]:
    """Generate embedding using Titan v2"""
    try:
        body = json.dumps({
            "inputText": text[:8000],  # Titan limit
            "dimensions": 1024,
            "normalize": True
        })
        
        response = bedrock_runtime.invoke_model(
            modelId=TITAN_EMBED_MODEL,
            body=body
        )
        
        response_body = json.loads(response['body'].read())
        return response_body.get('embedding')
    except Exception as e:
        print(f"Error generating embedding: {e}")
        return None


# ==========================================
# BM25 HYBRID SEARCH (THREAD-SAFE, S3-BACKED)
# ==========================================
import threading
import hashlib
import pickle

# Thread-safe cache for BM25 indexes per project
_bm25_cache = {}
_bm25_cache_lock = threading.Lock()
_BM25_CACHE_TTL = 3600  # 1 hour (S3 is source of truth, cache is for performance)
_BM25_S3_PREFIX = "analysis-bm25-indexes"  # S3 prefix for stored BM25 indexes

def _tokenize_text(text: str) -> List[str]:
    """Tokenize text for BM25 - simple whitespace + lowercase"""
    # Remove special characters, lowercase, split on whitespace
    text = re.sub(r'[^\w\s]', ' ', text.lower())
    return text.split()


def _compute_chunks_hash(chunks: List[Dict]) -> str:
    """Compute a hash of chunks to detect changes."""
    content = ''.join(sorted([c.get('text', '')[:100] for c in chunks]))
    return hashlib.md5(content.encode()).hexdigest()[:16]


def fetch_all_project_chunks(project_id: str, namespace: str) -> List[Dict]:
    """
    Fetch ALL chunks for a project from Pinecone.
    This enables proper BM25 indexing across all documents.
    
    Args:
        project_id: Project identifier
        namespace: Pinecone namespace for the project
        
    Returns:
        List of all chunk dicts with text and metadata
    """
    if not analysis_index:
        return []
    
    try:
        all_chunks = []
        
        # Pinecone doesn't support fetching all vectors directly, 
        # so we use a workaround: query with a zero vector to get all
        # Or better: use list() to get vector IDs then fetch
        
        # Get index stats to know how many vectors
        stats = analysis_index.describe_index_stats()
        ns_stats = stats.get('namespaces', {}).get(namespace, {})
        vector_count = ns_stats.get('vector_count', 0)
        
        if vector_count == 0:
            return []
        
        # Use list to get all vector IDs in namespace
        # Then fetch in batches
        try:
            # List all vectors in namespace (paginated)
            vector_ids = []
            for ids_batch in analysis_index.list(namespace=namespace):
                vector_ids.extend(ids_batch)
                if len(vector_ids) >= 10000:  # Safety limit
                    break
            
            # Fetch vectors in batches of 100
            batch_size = 100
            for i in range(0, len(vector_ids), batch_size):
                batch_ids = vector_ids[i:i+batch_size]
                fetch_result = analysis_index.fetch(ids=batch_ids, namespace=namespace)
                
                for vec_id, vec_data in fetch_result.get('vectors', {}).items():
                    metadata = vec_data.get('metadata', {})
                    text = metadata.get('contextual_text', metadata.get('text', ''))
                    if text:
                        all_chunks.append({
                            'id': vec_id,
                            'text': text,
                            'doc_id': metadata.get('doc_id', ''),
                            'doc_name': metadata.get('doc_name', metadata.get('filename', '')),
                            'chunk_index': metadata.get('chunk_index', 0)
                        })
        except Exception as e:
            print(f"Error listing/fetching vectors: {e}")
            # Fallback: can't fetch all chunks, return empty
            return []
        
        return all_chunks
        
    except Exception as e:
        print(f"Error fetching project chunks: {e}")
        return []


def build_bm25_index_from_all_chunks(project_id: str, namespace: str) -> Optional[BM25Okapi]:
    """
    Build BM25 index from ALL project chunks (fetched from Pinecone).
    This is the correct approach - BM25 should index all documents.
    
    Args:
        project_id: Project identifier
        namespace: Pinecone namespace
        
    Returns:
        BM25Okapi index or None if failed
    """
    # Fetch all chunks from Pinecone
    all_chunks = fetch_all_project_chunks(project_id, namespace)
    
    if not all_chunks:
        return None
    
    try:
        # Tokenize all chunks
        tokenized_corpus = [_tokenize_text(c.get('text', '')) for c in all_chunks]
        
        # Build BM25 index
        bm25 = BM25Okapi(tokenized_corpus)
        
        # Compute hash for change detection
        chunks_hash = _compute_chunks_hash(all_chunks)
        
        # Thread-safe cache update
        with _bm25_cache_lock:
            _bm25_cache[project_id] = {
                'bm25': bm25,
                'chunks': all_chunks,
                'chunk_count': len(all_chunks),
                'chunks_hash': chunks_hash,
                'last_updated': time.time()
            }
        
        print(f"✅ Built BM25 index for project {project_id}: {len(all_chunks)} chunks")
        return bm25
        
    except Exception as e:
        print(f"Error building BM25 index: {e}")
        return None


def get_bm25_index(project_id: str, namespace: str = None) -> Optional[tuple]:
    """
    Get BM25 index for a project (thread-safe).
    
    Priority order:
    1. In-memory cache (fastest)
    2. S3 stored index (built during indexing)
    3. Build from Pinecone (fallback for old projects)
    
    Args:
        project_id: Project identifier
        namespace: Pinecone namespace (required to build from Pinecone if needed)
        
    Returns:
        Tuple of (BM25Okapi, chunks) or (None, None) if unavailable
    """
    # 1. Thread-safe cache read (fastest)
    with _bm25_cache_lock:
        cached = _bm25_cache.get(project_id)
        if cached and (time.time() - cached['last_updated']) < _BM25_CACHE_TTL:
            return cached['bm25'], cached['chunks']
    
    # 2. Try loading from S3 (built during indexing)
    bm25, chunks = load_bm25_from_s3(project_id)
    if bm25 and chunks:
        return bm25, chunks
    
    # 3. Fallback: Build from Pinecone (for old projects without S3 index)
    if namespace:
        print(f"⚠️ Building BM25 from Pinecone for project {project_id} (consider re-indexing)")
        bm25 = build_bm25_index_from_all_chunks(project_id, namespace)
        if bm25:
            with _bm25_cache_lock:
                cached = _bm25_cache.get(project_id)
                if cached:
                    # Also save to S3 for future use
                    save_bm25_to_s3(project_id, cached['bm25'], cached['chunks'])
                    return cached['bm25'], cached['chunks']
    
    return None, None


def invalidate_bm25_cache(project_id: str):
    """
    Invalidate BM25 cache for a project.
    Call this when documents are re-indexed.
    """
    with _bm25_cache_lock:
        if project_id in _bm25_cache:
            del _bm25_cache[project_id]
            print(f"🗑️ Invalidated BM25 cache for project {project_id}")


def save_bm25_to_s3(project_id: str, bm25: BM25Okapi, chunks: List[Dict]) -> bool:
    """
    Save BM25 index and chunks to S3 for persistence.
    Called after indexing to avoid rebuilding on every query.
    
    Args:
        project_id: Project identifier
        bm25: Built BM25Okapi index
        chunks: List of chunks (needed for search results)
        
    Returns:
        True if saved successfully
    """
    try:
        # Serialize BM25 index and chunks
        data = {
            'bm25': bm25,
            'chunks': chunks,
            'chunk_count': len(chunks),
            'created_at': datetime.now().isoformat()
        }
        
        serialized = pickle.dumps(data)
        
        # Save to S3
        s3_key = f"{_BM25_S3_PREFIX}/{project_id}/bm25_index.pkl"
        s3_client.put_object(
            Bucket=UPLOAD_BUCKET,
            Key=s3_key,
            Body=serialized,
            ContentType='application/octet-stream'
        )
        
        print(f"✅ Saved BM25 index to S3 for project {project_id}: {len(chunks)} chunks")
        return True
        
    except Exception as e:
        print(f"Error saving BM25 to S3: {e}")
        return False


def load_bm25_from_s3(project_id: str) -> Optional[tuple]:
    """
    Load BM25 index from S3.
    
    Args:
        project_id: Project identifier
        
    Returns:
        Tuple of (BM25Okapi, chunks) or (None, None) if not found
    """
    try:
        s3_key = f"{_BM25_S3_PREFIX}/{project_id}/bm25_index.pkl"
        
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=s3_key)
        serialized = response['Body'].read()
        
        data = pickle.loads(serialized)
        
        bm25 = data['bm25']
        chunks = data['chunks']
        
        # Update in-memory cache
        with _bm25_cache_lock:
            _bm25_cache[project_id] = {
                'bm25': bm25,
                'chunks': chunks,
                'chunk_count': len(chunks),
                'chunks_hash': _compute_chunks_hash(chunks),
                'last_updated': time.time()
            }
        
        print(f"✅ Loaded BM25 index from S3 for project {project_id}: {len(chunks)} chunks")
        return bm25, chunks
        
    except s3_client.exceptions.NoSuchKey:
        # Index doesn't exist yet - will need to build
        return None, None
    except Exception as e:
        print(f"Error loading BM25 from S3: {e}")
        return None, None


def build_and_save_bm25_index(project_id: str, all_chunks: List[Dict]) -> Optional[BM25Okapi]:
    """
    Build BM25 index from provided chunks and save to S3.
    Called DURING indexing when chunks are already in memory.
    
    Args:
        project_id: Project identifier
        all_chunks: List of all project chunks (already extracted during indexing)
        
    Returns:
        BM25Okapi index or None if failed
    """
    if not all_chunks:
        return None
    
    try:
        # Tokenize all chunks
        tokenized_corpus = [_tokenize_text(c.get('text', '')) for c in all_chunks]
        
        # Build BM25 index
        bm25 = BM25Okapi(tokenized_corpus)
        
        # Save to S3 for persistence
        save_bm25_to_s3(project_id, bm25, all_chunks)
        
        # Update in-memory cache
        chunks_hash = _compute_chunks_hash(all_chunks)
        with _bm25_cache_lock:
            _bm25_cache[project_id] = {
                'bm25': bm25,
                'chunks': all_chunks,
                'chunk_count': len(all_chunks),
                'chunks_hash': chunks_hash,
                'last_updated': time.time()
            }
        
        print(f"✅ Built and cached BM25 index for project {project_id}: {len(all_chunks)} chunks")
        return bm25
        
    except Exception as e:
        print(f"Error building BM25 index: {e}")
        return None


def bm25_search(query: str, bm25: BM25Okapi, chunks: List[Dict], top_k: int = 20) -> List[Dict]:
    """
    Search using BM25 keyword matching.
    
    Args:
        query: Search query
        bm25: BM25Okapi index
        chunks: Original chunks (same order as used for indexing)
        top_k: Number of results to return
        
    Returns:
        List of chunks with BM25 scores
    """
    if not bm25 or not chunks:
        return []
    
    try:
        tokenized_query = _tokenize_text(query)
        scores = bm25.get_scores(tokenized_query)
        
        # Get top-k indices
        top_indices = np.argsort(scores)[::-1][:top_k]
        
        results = []
        for idx in top_indices:
            if scores[idx] > 0:  # Only include if has some relevance
                chunk = chunks[idx].copy()
                chunk['bm25_score'] = float(scores[idx])
                results.append(chunk)
        
        return results
    except Exception as e:
        print(f"Error in BM25 search: {e}")
        return []


def hybrid_search(
    query: str,
    semantic_results: List[Dict],
    project_id: str,
    bm25: Optional[BM25Okapi] = None,
    bm25_chunks: Optional[List[Dict]] = None,
    semantic_weight: float = 0.6,
    bm25_weight: float = 0.4,
    top_k: int = 25
) -> List[Dict]:
    """
    Combine semantic (vector) search with BM25 keyword search using Reciprocal Rank Fusion.
    
    This hybrid approach captures:
    - Semantic: Meaning, context, paraphrases
    - BM25: Exact keywords, technical terms, acronyms, named entities
    
    Args:
        query: Search query
        semantic_results: Results from vector search (must have 'score')
        project_id: Project identifier
        bm25: Pre-built BM25 index (optional, will try cache)
        bm25_chunks: Chunks used for BM25 (optional, will try cache)
        semantic_weight: Weight for semantic scores (default 0.6)
        bm25_weight: Weight for BM25 scores (default 0.4)
        top_k: Number of results to return
        
    Returns:
        List of chunks ranked by hybrid score
    """
    # Try to get BM25 from cache if not provided
    if bm25 is None or bm25_chunks is None:
        bm25, bm25_chunks = get_bm25_index(project_id)
    
    # If no BM25 available, return semantic results as-is
    if bm25 is None or bm25_chunks is None:
        return semantic_results[:top_k]
    
    # Get BM25 results
    bm25_results = bm25_search(query, bm25, bm25_chunks, top_k=top_k * 2)
    
    # Reciprocal Rank Fusion (RRF) with weights
    k = 60  # RRF constant
    rrf_scores = {}
    chunk_map = {}
    
    # Process semantic results
    for rank, chunk in enumerate(semantic_results):
        chunk_id = chunk.get('text', '')[:100]  # Use text prefix as ID
        rrf_scores[chunk_id] = rrf_scores.get(chunk_id, 0) + semantic_weight * (1 / (k + rank + 1))
        chunk_map[chunk_id] = chunk
    
    # Process BM25 results
    for rank, chunk in enumerate(bm25_results):
        chunk_id = chunk.get('text', '')[:100]
        rrf_scores[chunk_id] = rrf_scores.get(chunk_id, 0) + bm25_weight * (1 / (k + rank + 1))
        if chunk_id not in chunk_map:
            chunk_map[chunk_id] = chunk
    
    # Sort by RRF score
    sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
    
    # Build final results
    results = []
    for chunk_id in sorted_ids[:top_k]:
        chunk = chunk_map[chunk_id].copy()
        chunk['hybrid_score'] = rrf_scores[chunk_id]
        results.append(chunk)
    
    return results


def assess_answer_confidence(query: str, chunks: List[Dict]) -> tuple[float, str]:
    """
    Assess confidence that we can answer the query with retrieved chunks.
    
    Returns:
        Tuple of (confidence_score 0-1, confidence_reason)
    """
    if not chunks:
        return 0.0, "No relevant content found in documents"
    
    # Quick heuristics
    avg_score = sum(c.get('score', 0) for c in chunks) / len(chunks) if chunks else 0
    max_score = max(c.get('score', 0) for c in chunks) if chunks else 0
    
    # Very low semantic similarity = probably can't answer
    if max_score < 0.3:
        return 0.2, "Retrieved content has low relevance to query"
    
    # For more nuanced assessment, use LLM
    chunk_preview = "\n".join([c.get('text', '')[:300] for c in chunks[:5]])
    
    confidence_prompt = f"""Given a user's question and retrieved document excerpts, assess how well the excerpts can answer the question.

QUESTION: {query}

RETRIEVED EXCERPTS (preview):
{chunk_preview}

Rate the answerability on a scale of 1-10:
- 1-3: The excerpts don't contain relevant information to answer this question
- 4-6: The excerpts contain some relevant information but may be incomplete
- 7-10: The excerpts contain sufficient information to answer the question

Respond with ONLY a number (1-10) and a brief reason (max 15 words).
Format: SCORE|REASON
Example: 8|Documents contain detailed funding data for all organizations"""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": confidence_prompt}]}],
            inferenceConfig={"maxTokens": 50, "temperature": 0}
        )
        
        result = response['output']['message']['content'][0]['text'].strip()
        
        # Parse response
        if '|' in result:
            parts = result.split('|', 1)
            try:
                score = float(parts[0].strip()) / 10.0  # Normalize to 0-1
                reason = parts[1].strip() if len(parts) > 1 else ""
            except:
                score = 0.5
                reason = "Unable to assess confidence"
        else:
            # Try to extract just a number
            import re as regex_re
            numbers = regex_re.findall(r'\d+', result)
            score = float(numbers[0]) / 10.0 if numbers else 0.5
            reason = result[:50]
        
        return min(max(score, 0), 1), reason
        
    except Exception as e:
        print(f"Error assessing confidence: {e}")
        # Fallback to heuristic
        return min(avg_score, 1.0), "Based on semantic similarity"


def decompose_query(query: str) -> List[str]:
    """
    Decompose a complex query into simpler sub-queries.
    
    For queries like "Compare X and Y, and summarize trends", breaks into:
    - "What are the characteristics of X?"
    - "What are the characteristics of Y?"
    - "What trends are mentioned?"
    
    Args:
        query: Complex user query
        
    Returns:
        List of sub-queries (or [query] if not complex enough to decompose)
    """
    # Quick check - don't decompose short queries
    if len(query.split()) < 8:
        return [query]
    
    decompose_prompt = f"""Analyze this query and determine if it needs to be broken into sub-queries for better search.

QUERY: {query}

If this is a complex query that asks multiple things (e.g., compare A and B, or asks about multiple topics), break it into 2-4 focused sub-queries that together would help answer the original question.

If it's already focused on a single topic, return just the original query.

Respond with ONLY the sub-queries, one per line. No numbering, no explanations.
If no decomposition needed, return just the original query."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": decompose_prompt}]}],
            inferenceConfig={"maxTokens": 300, "temperature": 0.3}
        )
        
        result = response['output']['message']['content'][0]['text'].strip()
        
        # Parse sub-queries
        sub_queries = [q.strip() for q in result.split('\n') if q.strip()]
        
        # Filter out empty or very short queries
        sub_queries = [q for q in sub_queries if len(q) > 5]
        
        # Limit to max 4 sub-queries
        if len(sub_queries) > 4:
            sub_queries = sub_queries[:4]
        
        # If decomposition didn't help, return original
        if len(sub_queries) == 0:
            return [query]
        
        return sub_queries
        
    except Exception as e:
        print(f"Error decomposing query: {e}")
        return [query]


def search_with_decomposition(
    query: str,
    hyde_embedding: List[float],
    namespace: str,
    project_id: str,
    doc_index: Dict,
    doc_index_by_name: Dict,
    top_k: int = 15
) -> List[Dict]:
    """
    Search using query decomposition for complex queries.
    
    Breaks complex queries into sub-queries, searches for each,
    then merges and deduplicates results.
    
    Args:
        query: User's original query
        hyde_embedding: HyDE embedding of main query
        namespace: Pinecone namespace
        project_id: Project ID
        doc_index: Document number index
        doc_index_by_name: Document index by name
        top_k: Results per sub-query
        
    Returns:
        Merged, deduplicated list of chunks
    """
    sub_queries = decompose_query(query)
    
    # If no decomposition, return empty (caller should use standard search)
    if len(sub_queries) <= 1:
        return []
    
    all_chunks = []
    seen_texts = set()
    
    for sub_query in sub_queries:
        # Generate embedding for sub-query
        sub_embedding = get_embedding(sub_query)
        if not sub_embedding:
            continue
        
        # Search for sub-query
        results = analysis_index.query(
            vector=sub_embedding,
            namespace=namespace,
            top_k=top_k,
            include_metadata=True
        )
        
        for match in results.get('matches', []):
            metadata = match.get('metadata', {})
            text = metadata.get('contextual_text', metadata.get('text', ''))
            
            # Deduplicate by text prefix
            text_key = text[:100]
            if text_key in seen_texts:
                continue
            seen_texts.add(text_key)
            
            doc_name = metadata.get('doc_name', metadata.get('filename', 'Unknown'))
            doc_id = metadata.get('doc_id', '')
            doc_num = doc_index.get(doc_id) or doc_index_by_name.get(doc_name, 0)
            
            all_chunks.append({
                'text': text,
                'doc_name': doc_name,
                'doc_id': doc_id,
                'doc_num': doc_num,
                'chunk_index': metadata.get('chunk_index', 0),
                'score': match.get('score', 0),
                'sub_query': sub_query
            })
    
    return all_chunks


def rerank_chunks_llm(query: str, chunks: List[Dict], top_k: int = 10) -> List[Dict]:
    """
    Re-rank chunks using LLM for improved precision.
    
    Uses the LLM to score relevance of each chunk to the query,
    then sorts by that score. More accurate than embedding similarity alone.
    
    Args:
        query: User's query
        chunks: List of chunks to re-rank (must have 'text' key)
        top_k: Number of top results to return
        
    Returns:
        Re-ranked list of chunks with 'relevance_score'
    """
    if not chunks or len(chunks) <= 3:
        return chunks  # Not worth re-ranking small sets
    
    # Limit chunks to re-rank (LLM has context limits)
    chunks_to_rank = chunks[:min(len(chunks), 20)]
    
    # Build re-ranking prompt
    chunk_texts = []
    for i, chunk in enumerate(chunks_to_rank):
        text = chunk.get('text', '')[:500]  # Truncate for efficiency
        chunk_texts.append(f"[{i}] {text}")
    
    chunks_str = "\n\n".join(chunk_texts)
    
    rerank_prompt = f"""Given the user's question and a list of document passages, rate each passage's relevance to answering the question.

USER QUESTION: {query}

PASSAGES:
{chunks_str}

For each passage, provide a relevance score from 0-10 where:
- 0-2: Not relevant
- 3-5: Somewhat relevant  
- 6-8: Relevant
- 9-10: Highly relevant

Respond with ONLY a comma-separated list of scores in order, e.g., "7,3,9,5,2"
No explanations, just the numbers."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": rerank_prompt}]}],
            inferenceConfig={"maxTokens": 100, "temperature": 0}
        )
        
        result = response['output']['message']['content'][0]['text'].strip()
        
        # Parse scores
        scores = []
        for s in result.replace(' ', '').split(','):
            try:
                scores.append(float(s))
            except:
                scores.append(5.0)  # Default middle score
        
        # Ensure we have enough scores
        while len(scores) < len(chunks_to_rank):
            scores.append(5.0)
        
        # Assign scores to chunks
        for i, chunk in enumerate(chunks_to_rank):
            chunk['relevance_score'] = scores[i] if i < len(scores) else 5.0
        
        # Sort by relevance score
        chunks_to_rank.sort(key=lambda x: x.get('relevance_score', 0), reverse=True)
        
        return chunks_to_rank[:top_k]
        
    except Exception as e:
        print(f"Error in LLM re-ranking: {e}")
        # Fall back to original order
        return chunks[:top_k]


def generate_hyde_document(query: str, document_descriptions: str = "", intent: str = "analytical") -> str:
    """
    Generate a Hypothetical Document Embedding (HyDE) for improved retrieval.
    
    Instead of embedding the query directly, we generate a hypothetical answer
    that would satisfy the query, then embed that. This improves semantic
    similarity matching because the hypothetical document is more similar to
    actual document chunks than a short query would be.
    
    Args:
        query: User's question
        document_descriptions: Context about available documents
        intent: Query intent ('analytical', 'statistics', 'conversational', etc.)
    """
    # Special HyDE prompt for statistics queries - emphasize numerical data
    # Also applies to hybrid analytical_statistics intent
    if intent in ['statistics', 'analytical_statistics']:
        hyde_prompt = f"""You are generating a hypothetical document passage that contains NUMERICAL DATA.

Question: {query}

{f"Context about available documents: {document_descriptions}" if document_descriptions else ""}

Write a hypothetical document passage (150-250 words) that would answer this question.
CRITICAL: Include ACTUAL NUMBERS such as:
- Dollar amounts (e.g., "USD 100 million", "$7.1 billion")
- Percentages (e.g., "increased by 45%", "only 2% of funding")
- Population figures (e.g., "3.6 billion people", "390 million cases")
- Counts and ratios (e.g., "23 indicators", "2.9x multiplier")
- Year-over-year changes (e.g., "from 4.6% in 2016 to 5.6% in 2021")

The passage should read like an excerpt from a funding report, statistical summary, or data-driven policy document:"""
    else:
        hyde_prompt = f"""You are a research assistant. Given a question, write a detailed paragraph 
that would be found in a document answering this question. Write as if you are excerpting 
from an authoritative source document. Include specific details, terminology, and context 
that would typically appear in such a document.

Question: {query}

{f"Context about available documents: {document_descriptions}" if document_descriptions else ""}

Write a hypothetical document passage (150-250 words) that would answer this question:"""

    # ADAPTIVE TEMPERATURE based on intent
    # Statistics/factual queries need lower temperature for accuracy
    # Exploratory/conversational queries can use higher temperature for creativity
    intent_temperatures = {
        'statistics': 0.3,           # Low - need factual, precise hypothetical
        'analytical_statistics': 0.4, # Low-medium - balance accuracy and coverage
        'direct': 0.4,               # Low-medium - factual answers
        'analytical': 0.6,           # Medium - allow some exploration
        'utility': 0.5,              # Medium - structured output
        'conversational': 0.7,       # Higher - more creative exploration
        'reformat': 0.3              # Low - shouldn't really need HyDE
    }
    hyde_temperature = intent_temperatures.get(intent, 0.6)

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": hyde_prompt}]}],
            inferenceConfig={"maxTokens": 400, "temperature": hyde_temperature}
        )
        
        hypothetical_doc = response['output']['message']['content'][0]['text']
        return hypothetical_doc
    except Exception as e:
        print(f"Error generating HyDE document: {e}")
        return query  # Fallback to original query


def get_hyde_embedding(query: str, document_descriptions: str = "", intent: str = "analytical") -> tuple[Optional[List[float]], str]:
    """
    Generate HyDE embedding: first create hypothetical document, then embed it.
    Returns both the embedding and the hypothetical document for transparency.
    """
    hypothetical_doc = generate_hyde_document(query, document_descriptions, intent)
    embedding = get_embedding(hypothetical_doc)
    return embedding, hypothetical_doc


def generate_contextual_chunk(chunk_text: str, document_context: str) -> str:
    """
    Generate contextual version of chunk using AWS Nova Pro with prompt caching.
    """
    document_block = f"""<document>
{document_context}
</document>"""
    
    chunk_instruction = f"""Here is a chunk from the document:
<chunk>
{chunk_text[:800]}
</chunk>

Provide a brief context (2-3 sentences) that situates this chunk within the document. 
Focus on: What section this is from, what topic it addresses, how it relates to the document's main themes.
Return ONLY the context, no explanations."""
    
    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{
                "role": "user",
                "content": [
                    {"text": document_block},
                    {"cachePoint": {"type": "default"}},
                    {"text": chunk_instruction}
                ]
            }],
            inferenceConfig={"maxTokens": 300, "temperature": 0.3}
        )
        
        context = response['output']['message']['content'][0]['text']
        return f"{context}\n\n{chunk_text}"
    except Exception as e:
        print(f"Error generating contextual chunk: {e}")
        return chunk_text


def generate_document_context(full_text: str, filename: str) -> str:
    """Generate document-level context for contextual retrieval."""
    text_sample = full_text[:8000]
    
    prompt = f"""Analyze this document and provide a brief summary (3-4 sentences) describing:
1. What type of document this is
2. The main topics/themes covered
3. Key organizations or entities mentioned

Document: {filename}
Content:
{text_sample}

Return ONLY the summary, no explanations."""
    
    try:
        response = call_nova_pro_sync(prompt, "Summarize document for context.", max_tokens=400)
        return response
    except Exception as e:
        print(f"Error generating document context: {e}")
        return f"Document: {filename}"


# ==========================================
# LLM CALLS
# ==========================================

def call_nova_pro(prompt: str, system_prompt: Optional[str] = None, 
                  max_tokens: int = 4096, temperature: float = 0.7) -> str:
    """Call Amazon Nova Pro model"""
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
    
    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            **request_body
        )
        
        content = response.get('output', {}).get('message', {}).get('content', [])
        if content and 'text' in content[0]:
            return content[0]['text']
        return ""
    except Exception as e:
        print(f"Error calling Nova Pro: {e}")
        return ""


def call_nova_pro_streaming(prompt: str, system_prompt: Optional[str] = None, max_tokens: int = 4096):
    """Call Amazon Nova Pro model with streaming response"""
    messages = [{"role": "user", "content": [{"text": prompt}]}]
    
    request_body = {
        "messages": messages,
        "inferenceConfig": {
            "maxTokens": max_tokens,
            "temperature": 0.7
        }
    }
    
    if system_prompt:
        request_body["system"] = [{"text": system_prompt}]
    
    try:
        response = bedrock_runtime.converse_stream(
            modelId=NOVA_PRO_MODEL,
            **request_body
        )
        
        for event in response.get('stream', []):
            if 'contentBlockDelta' in event:
                delta = event['contentBlockDelta'].get('delta', {})
                if 'text' in delta:
                    yield delta['text']
    except Exception as e:
        print(f"Error in streaming call: {e}")
        yield f"Error: {str(e)}"


def call_nova_pro_sync(prompt: str, system_prompt: Optional[str] = None, max_tokens: int = 4096) -> str:
    """Synchronous call to Nova Pro for intermediate analysis"""
    try:
        response = call_nova_pro(prompt, system_prompt, max_tokens, temperature=0.3)
        return response
    except Exception as e:
        print(f"Error in sync Nova Pro call: {e}")
        traceback.print_exc()
        return ""


# ==========================================
# ADAPTIVE PARAMETERS
# ==========================================

def assess_query_complexity(query: str) -> str:
    """
    Assess query complexity: 'simple', 'moderate', or 'complex'.
    Used to adapt retrieval parameters.
    """
    query_lower = query.lower()
    word_count = len(query.split())
    
    # Simple queries: short, specific factual questions
    simple_patterns = ['what is', 'who is', 'when was', 'what year', 'how many', 'define']
    if word_count <= 8 and any(p in query_lower for p in simple_patterns):
        return 'simple'
    
    # Complex queries: comparisons, multi-document analysis, comprehensive requests
    complex_patterns = ['compare', 'contrast', 'across all', 'comprehensive', 'analyze all',
                        'summarize all', 'every document', 'all documents', 'complete analysis',
                        'in-depth', 'detailed comparison', 'evolution of', 'trends across']
    if any(p in query_lower for p in complex_patterns) or word_count > 20:
        return 'complex'
    
    return 'moderate'


def get_adaptive_top_k(doc_chunk_count: int, query_complexity: str, intent: str, search_type: str = 'standard') -> int:
    """
    Calculate adaptive top_k based on document size, query complexity, and intent.
    
    Args:
        doc_chunk_count: Number of chunks in the document (0 for global search)
        query_complexity: 'simple', 'moderate', or 'complex'
        intent: Query intent type
        search_type: 'per_document', 'gap_filling', or 'standard'
    
    Returns:
        Adaptive top_k value
    """
    # Base values by search type
    base_values = {
        'per_document': 5,
        'gap_filling': 3,
        'standard': 12
    }
    base = base_values.get(search_type, 10)
    
    # Adjust for query complexity
    complexity_multiplier = {
        'simple': 0.6,
        'moderate': 1.0,
        'complex': 1.5
    }
    base = int(base * complexity_multiplier.get(query_complexity, 1.0))
    
    # Adjust for intent
    if intent in ['statistics', 'analytical_statistics']:
        # Statistics queries need more chunks to find all numbers
        base = int(base * 1.3)
    elif intent == 'direct':
        # Direct questions need fewer chunks
        base = int(base * 0.7)
    elif intent == 'conversational':
        # Follow-ups need moderate chunks
        base = int(base * 0.9)
    
    # Adjust for document size (for per-document search)
    if search_type == 'per_document' and doc_chunk_count > 0:
        if doc_chunk_count <= 10:
            # Small document - don't need many
            base = min(base, doc_chunk_count)
        elif doc_chunk_count > 50:
            # Large document - might need more
            base = min(int(base * 1.3), 15)
    
    # Enforce bounds
    min_k = 2 if search_type == 'gap_filling' else 3
    max_k = 8 if search_type == 'per_document' else (5 if search_type == 'gap_filling' else 25)
    
    return max(min_k, min(base, max_k))


def select_diverse_chunks(chunks: List[Dict], max_chunks: int, min_per_doc: int = 2) -> List[Dict]:
    """
    Select chunks with diversity enforcement - ensures coverage across documents.
    
    Instead of just taking top-scoring chunks (which might all be from one document),
    this ensures we get representation from multiple documents.
    
    Args:
        chunks: List of chunk dicts with 'doc_num', 'score', etc.
        max_chunks: Maximum number of chunks to return
        min_per_doc: Minimum chunks per document (if available)
    
    Returns:
        Diversified list of chunks sorted by relevance within diversity constraints
    """
    if not chunks or max_chunks <= 0:
        return []
    
    # Group chunks by document
    doc_chunks = {}
    for chunk in chunks:
        doc_num = chunk.get('doc_num', 0)
        if doc_num not in doc_chunks:
            doc_chunks[doc_num] = []
        doc_chunks[doc_num].append(chunk)
    
    # Sort chunks within each document by score
    for doc_num in doc_chunks:
        doc_chunks[doc_num].sort(key=lambda x: x.get('score', 0), reverse=True)
    
    num_docs = len(doc_chunks)
    if num_docs == 0:
        return []
    
    # If only one document, just return top chunks
    if num_docs == 1:
        doc_num = list(doc_chunks.keys())[0]
        return doc_chunks[doc_num][:max_chunks]
    
    # Calculate fair distribution
    # First pass: ensure minimum coverage per document
    selected = []
    remaining_slots = max_chunks
    
    # Round-robin selection to ensure diversity
    doc_indices = {doc_num: 0 for doc_num in doc_chunks}
    rounds_done = 0
    
    while remaining_slots > 0 and rounds_done < max_chunks:
        added_this_round = False
        
        # Sort documents by their next chunk's score (prioritize high-scoring docs)
        sorted_docs = sorted(
            doc_chunks.keys(),
            key=lambda d: doc_chunks[d][doc_indices[d]].get('score', 0) if doc_indices[d] < len(doc_chunks[d]) else -1,
            reverse=True
        )
        
        for doc_num in sorted_docs:
            if remaining_slots <= 0:
                break
            
            idx = doc_indices[doc_num]
            if idx < len(doc_chunks[doc_num]):
                chunk = doc_chunks[doc_num][idx]
                # Avoid duplicates
                if chunk not in selected:
                    selected.append(chunk)
                    remaining_slots -= 1
                    added_this_round = True
                doc_indices[doc_num] = idx + 1
        
        rounds_done += 1
        if not added_this_round:
            break
    
    # Final sort by score while maintaining some diversity
    # Group by document first, then sort by score within groups
    selected.sort(key=lambda x: (-x.get('score', 0)))
    
    return selected[:max_chunks]


def needs_rag(query: str, project_id: str = None) -> tuple[bool, str]:
    """
    Determine if a query needs RAG (document search) or can be answered directly.
    
    NOW PROJECT-AWARE: Uses project profile to make dynamic decisions.
    
    Uses a three-stage approach:
    1. FAST: Pattern matching for obvious cases (greetings, thanks, math)
    2. PROJECT-SPECIFIC: Check against project's entities/keywords
    3. SMART: LLM classification with project context
    
    Returns:
        (needs_rag: bool, response: str or None)
        - If needs_rag is False, response contains the direct reply
        - If needs_rag is True, response is None
    """
    query_lower = query.lower().strip()
    query_words = query_lower.split()
    
    # Load project profile for dynamic behavior
    profile = get_project_profile(project_id) if project_id else None
    
    # =============================================
    # STAGE 1: FAST PATTERN MATCHING (Universal)
    # =============================================
    
    # Greetings and small talk - NO RAG needed
    greetings = ['hi', 'hii', 'hiii', 'hello', 'hey', 'hola', 'greetings', 'good morning', 
                 'good afternoon', 'good evening', 'howdy', 'sup', 'yo', 'namaste']
    
    # Check for pure greetings (1-3 words max)
    if len(query_words) <= 3:
        if any(query_lower.startswith(g) for g in greetings) or query_lower in greetings:
            return False, _get_dynamic_greeting(profile)
    
    # Meta questions about the system - NO RAG needed
    meta_patterns = ['what can you do', 'how do you work', 'help', 'what are you', 
                     'who are you', 'who made you', 'who built you', 'who created you']
    
    for pattern in meta_patterns:
        if pattern in query_lower:
            return False, _get_dynamic_help(pattern, profile)
    
    # Acknowledgments and thanks - NO RAG needed
    thanks_patterns = ['thank', 'thanks', 'thx', 'ty', 'appreciate', 'great', 'awesome', 'perfect', 'got it', 'ok', 'okay', 'cool', 'nice']
    if len(query_words) <= 4 and any(t in query_lower for t in thanks_patterns):
        return False, "You're welcome! Let me know if you have any other questions about your documents."
    
    # Farewells - NO RAG needed
    farewells = ['bye', 'goodbye', 'see you', 'later', 'take care', 'cya']
    if any(f in query_lower for f in farewells):
        return False, "Goodbye! Feel free to come back if you have more questions about your documents."
    
    # =============================================
    # REAL-TIME/IMPOSSIBLE QUERIES - DEFINITELY NO RAG
    # These queries require live data that documents can't provide
    # =============================================
    
    # Weather queries - need real-time data
    weather_patterns = ['weather', 'temperature', 'forecast', 'raining', 'sunny', 'cloudy', 
                       'humidity', 'wind speed', "what's it like outside", 'is it cold', 'is it hot']
    if any(w in query_lower for w in weather_patterns):
        return False, "I don't have access to real-time weather data. I'm designed to analyze the documents you've uploaded. For current weather information, please check a weather service like weather.com or your phone's weather app."
    
    # Time/date queries - need real-time data
    time_patterns = ['what time is it', "what's the time", 'current time', 'what day is it', 
                    "today's date", 'what date is it', 'what year is it']
    if any(t in query_lower for t in time_patterns):
        return False, "I don't have access to real-time clock data. I'm designed to analyze documents, not provide current time or date. Please check your device's clock for that information."
    
    # Stock/crypto prices - need real-time data
    financial_realtime = ['stock price', 'share price', 'crypto price', 'bitcoin price', 
                         'market price', 'trading at', 'current price of']
    if any(f in query_lower for f in financial_realtime):
        return False, "I don't have access to real-time financial data. For current stock or crypto prices, please check a financial service like Yahoo Finance or your trading platform."
    
    # Live news/current events
    news_patterns = ['what happened today', 'current events',
                    'trending now', 'live update', 'score of the game', 'who won today']
    if any(n in query_lower for n in news_patterns):
        return False, "I don't have access to real-time news or live events. I can only analyze the documents you've uploaded. For current news, please check a news website."
    
    # =============================================
    # MATH EXPRESSIONS - DEFINITELY NO RAG
    # =============================================
    math_operators = ['+', '-', '*', '/', '=', '%']
    has_math_operator = any(op in query for op in math_operators)
    has_numbers = any(c.isdigit() for c in query)
    
    if has_math_operator and has_numbers:
        math_starters = ['what is', 'what\'s', 'whats', 'calculate', 'compute', 'solve', 'how much is']
        is_math_question = any(s in query_lower for s in math_starters) or len(query_words) <= 5
        
        if is_math_question:
            return _generate_direct_response(query)
    
    # Pure calculation patterns
    if re.match(r'^[\d\s\+\-\*\/\=\?\.\,\(\)\%]+$', query.strip()):
        return _generate_direct_response(query)
    
    # =============================================
    # STAGE 2: PROJECT-SPECIFIC KEYWORDS (Dynamic)
    # =============================================
    
    if profile:
        # Build project-specific keyword list dynamically
        project_keywords = []
        
        # Add key entities (lowercased)
        for entity in profile.get('key_entities', []):
            project_keywords.append(entity.lower())
        
        # Add key topics
        for topic in profile.get('key_topics', []):
            project_keywords.append(topic.lower())
        
        # Add domain keywords
        for kw in profile.get('domain_keywords', []):
            project_keywords.append(kw.lower())
        
        # Add terminology (extract just the term if it's a dict)
        for term in profile.get('terminology', []):
            if isinstance(term, dict):
                project_keywords.append(term.get('term', '').lower())
            else:
                project_keywords.append(str(term).lower())
        
        # Check if query mentions ANY project-specific term
        for kw in project_keywords:
            if kw and len(kw) > 2 and kw in query_lower:
                return True, None
    
    # =============================================
    # STAGE 3: GENERIC DOCUMENT KEYWORDS (Always apply)
    # =============================================
    
    # ONLY truly generic terms - NO domain-specific keywords
    generic_doc_keywords = [
        'document', 'summarize', 'summary', 'analyze', 'analysis', 'findings',
        'compare', 'extract', 'citation', 'quote', 'mentioned', 'according to',
        'in the', 'from the', 'doc ', '[doc', 'report', 'paper',
        'tell me about', 'what happened', 'key things', 'main points', 'overview',
        'what does', 'what did', 'what was', 'how did', 'who was', 'who attended',
        'key findings', 'main topics', 'important', 'significant'
    ]
    
    if any(kw in query_lower for kw in generic_doc_keywords):
        return True, None
    
    # =============================================
    # STAGE 4: LLM CLASSIFICATION - CONTEXT-AWARE
    # =============================================
    
    try:
        # Build context-aware prompt
        if profile:
            domain = profile.get('domain', 'general')
            entities = profile.get('key_entities', [])[:5]
            topics = profile.get('key_topics', [])[:5]
            
            classification_prompt = f"""Should this query be answered WITHOUT searching the user's uploaded documents?

USER'S DOCUMENTS ARE ABOUT: {domain}
KEY ENTITIES IN DOCUMENTS: {', '.join(entities) if entities else 'Unknown'}
KEY TOPICS: {', '.join(topics) if topics else 'Unknown'}

Query: "{query}"

Answer NO_RAG ONLY for these CLEAR cases:
- Pure math: "2+3=?", "what is 15% of 200?"
- Universal facts clearly UNRELATED to {domain}: "what is the capital of France?"
- Code requests: "write a python function"
- Creative tasks: "tell me a joke", "write a poem"
- Pure greetings: "how are you?"

Answer NEEDS_RAG if:
- Query could POSSIBLY be asking about {domain} content
- Query mentions anything related to {', '.join(topics[:3]) if topics else 'the documents'}
- Query asks for analysis, summary, or information that documents might contain
- When in doubt, ALWAYS say NEEDS_RAG

Respond with ONLY: NO_RAG or NEEDS_RAG"""
        else:
            classification_prompt = f"""Should this query be answered WITHOUT searching the user's uploaded documents?

Query: "{query}"

Answer NO_RAG ONLY for these CLEAR cases:
- Pure math: "2+3=?", "what is 15% of 200?"
- Universal facts: "what is the capital of France?"
- Code requests: "write a python function"
- Creative tasks: "tell me a joke", "write a poem"

Answer NEEDS_RAG for everything else.
When in doubt, ALWAYS say NEEDS_RAG.

Respond with ONLY: NO_RAG or NEEDS_RAG"""

        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": classification_prompt}]}],
            inferenceConfig={"maxTokens": 10, "temperature": 0}
        )
        
        result = response['output']['message']['content'][0]['text'].strip().upper()
        
        # Only skip RAG if LLM is confident
        if 'NO_RAG' in result and 'NEEDS' not in result:
            return _generate_direct_response(query)
        
    except Exception as e:
        print(f"Error in LLM RAG classification: {e}")
        # On error, default to needing RAG (safer)
    
    # Default: Query needs RAG (be conservative)
    return True, None


def _get_dynamic_greeting(profile: Optional[Dict]) -> str:
    """Generate dynamic greeting based on project profile."""
    base = "Hello! I'm **Decipher**, an AI-powered document analysis assistant developed by the **Institute for Development Impact (I4DI)**.\n\n"
    
    if profile:
        domain = profile.get('sub_domain', profile.get('domain', 'your'))
        examples = profile.get('example_queries', [])[:3]
        project_desc = profile.get('project_description', '')
        
        # If user provided a description, mention it
        if project_desc:
            base += f"I see you're working on: *{project_desc}*\n\n"
        
        if examples:
            base += f"I can help you analyze your **{domain}** documents. Try asking:\n"
            for ex in examples:
                base += f"• {ex}\n"
            base += "\nWhat would you like to know?"
        else:
            base += f"I can help you analyze your **{domain}** documents - just ask me to summarize, compare, extract data, or answer questions about them."
    else:
        base += "I can help you analyze your uploaded documents - just ask me to summarize, compare, extract data, or answer questions about them. What would you like to know?"
    
    return base


def _get_dynamic_help(pattern: str, profile: Optional[Dict]) -> str:
    """Generate dynamic help response based on pattern and profile."""
    
    # Get dynamic examples from profile
    if profile:
        examples = profile.get('example_queries', [])
        entities = profile.get('key_entities', [])[:3]
        domain = profile.get('sub_domain', profile.get('domain', 'your'))
        example_query = examples[0] if examples else "What are the key findings?"
    else:
        example_query = "Summarize the key findings"
        domain = "your"
        entities = []
    
    if pattern == 'what can you do':
        response = f"""I'm **Decipher**, developed by the **Institute for Development Impact (I4DI)**. I can help you analyze your {domain} documents!

**My capabilities:**
• **Summarize** key findings across documents
• **Extract statistics** and numerical data
• **Compare** information across multiple documents
• **Answer questions** about specific content
• **Explain** complex topics in depth

Just ask a question about your documents and I'll search through them to find relevant information."""
        if entities:
            response += f"\n\n**Your documents mention:** {', '.join(entities)}"
        return response
    
    elif pattern == 'how do you work':
        return f"""I'm **Decipher**, an AI assistant by **I4DI** (Institute for Development Impact).

When you ask a question, I:
1. Search through all your indexed documents
2. Find the most relevant sections using advanced AI
3. Synthesize information across sources
4. Provide a comprehensive answer with citations [Doc N]

Try asking something like '{example_query}'"""
    
    elif pattern == 'help':
        response = f"""I'm **Decipher** by **I4DI** - here to help you analyze your {domain} documents!

**You can:**
• Ask for **summaries** - 'Summarize key findings'
• Request **statistics** - 'What are the numbers?'
• Get **comparisons** - 'Compare X across documents'
• Ask **specific questions** - '{example_query}'

What would you like to know?"""
        return response
    
    elif pattern in ['what are you', 'who are you']:
        response = f"""I'm **Decipher**, an AI-powered document analysis assistant developed by the **Institute for Development Impact (I4DI)**.

I can search through your uploaded {domain} documents to answer questions, summarize content, extract data, and help you understand the information within them."""
        if entities:
            response += f"\n\n**Currently loaded documents mention:** {', '.join(entities)}"
        return response
    
    elif pattern in ['who made you', 'who built you', 'who created you']:
        return """I was developed by the **Institute for Development Impact (I4DI)**. I'm called **Decipher** - an AI-powered document analysis assistant designed to help you extract insights from your documents."""
    
    # Default fallback
    return "I'm **Decipher** by **I4DI** - here to help you analyze your documents! Just ask me a question."


def _build_dynamic_gap_prompt(query: str, intent: str, current_content_summary: str, 
                               profile: Optional[Dict]) -> str:
    """
    Build a dynamic, context-aware gap-filling prompt based on project profile.
    
    No more hardcoded examples like "COP28" - uses actual entities from the documents.
    """
    # Get dynamic context from profile
    if profile:
        entities = profile.get('key_entities', [])[:5]
        topics = profile.get('key_topics', [])[:5]
        domain = profile.get('sub_domain', profile.get('domain', 'general'))
        
        # Build dynamic examples based on actual document content
        example_lines = []
        if entities:
            example_lines.append(f"- If asking about specific {domain} data - are all key entities ({', '.join(entities[:3])}) covered?")
        if topics:
            example_lines.append(f"- If asking about topics like {topics[0]} - is the coverage complete?")
        example_lines.append("- What specific entities, time periods, or categories are missing?")
        
        dynamic_examples = "\n".join(example_lines)
    else:
        dynamic_examples = """- Are any major entities or organizations missing?
- What specific categories or time periods are missing?
- Are there perspectives not yet covered?"""
    
    if intent == 'analytical_statistics':
        return f"""The user asked: "{query}"

Based on findings so far, identify missing ANALYSIS and NUMERICAL DATA.

CURRENT CONTENT:
{current_content_summary}

Check for gaps in:
1. KEY INSIGHTS: Are there missing perspectives, comparisons, or conclusions?
2. NUMERICAL DATA: Are there missing figures, percentages, or counts?

Think about what's still needed:
{dynamic_examples}

List 2-3 specific gaps (both analytical and numerical).

Format:
- Missing: [specific gap]

If adequately answered, respond: NO_GAPS"""

    elif intent == 'statistics':
        return f"""The user asked: "{query}"

Based on data found so far, identify what SPECIFIC information is still missing to answer this question.

CURRENT DATA FOUND:
{current_content_summary}

Think about what the user specifically asked for:
{dynamic_examples}

List 2-3 specific gaps RELEVANT to the user's question.
Do NOT list generic categories - be specific to what was asked.

Format:
- Missing: [specific data point needed to answer the question]

If the question is adequately answered, respond with exactly: NO_GAPS"""

    else:  # analytical or other
        return f"""Based on the current findings, identify any remaining GAPS or missing information needed to fully answer: {query}

CURRENT FINDINGS AND CONTENT:
{current_content_summary}

Consider:
{dynamic_examples}

Identify 2-4 specific gaps - topics, details, or perspectives that are STILL missing or need more depth.
Do NOT repeat gaps that have already been filled.

Format as a simple list:
- Gap: [specific missing information]
- Gap: [specific missing information]
...

If there are NO significant remaining gaps, respond with exactly: NO_GAPS"""


def _generate_direct_response(query: str) -> tuple[bool, str]:
    """
    Generate a direct response for queries that don't need RAG.
    Uses LLM to answer math, general knowledge, etc.
    NO BRANDING - keep it clean, branding only on greetings.
    """
    try:
        prompt = f"""Answer this query directly and concisely.

Query: {query}

Provide a helpful, direct answer."""

        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 500, "temperature": 0.5}
        )
        
        answer = response['output']['message']['content'][0]['text'].strip()
        
        # NO branding here - keep it clean
        return False, answer
        
    except Exception as e:
        print(f"Error generating direct response: {e}")
        # Simple fallback - no branding
        return False, "I couldn't process that. Could you rephrase your question?"


def classify_query_intent(query: str) -> str:
    """
    Classify user query intent using LLM with HYBRID INTENT SUPPORT.
    
    Returns primary intent, but internally considers hybrid intents.
    For queries like "Summarize all funding stats", considers both analytical + statistics.
    
    Returns:
        - 'utility': For citation/listing/formatting requests
        - 'direct': For simple Q&A that needs specific answers  
        - 'conversational': For follow-up questions, explanations, elaborations
        - 'analytical': For deep analysis requiring synthesis
        - 'reformat': For reformatting previous response (no new search needed)
        - 'statistics': For extracting actual numerical data/values
        - 'analytical_statistics': HYBRID - analysis with numerical focus
        - 'no_rag': For greetings/small talk (handled separately)
    """
    # Use LLM for hybrid intent classification with scores
    classification_prompt = f"""Analyze this query and assign relevance scores (0-100) for each intent type.

INTENT TYPES:
- ANALYTICAL: Structured analysis, summaries, key findings, comparisons
- STATISTICS: Extracting actual numerical data (dollar amounts, percentages, counts)
- CONVERSATIONAL: Deeper explanation, elaboration, follow-up
- DIRECT: Specific factual question needing concise answer
- UTILITY: Formatted lists, citations, text extraction
- REFORMAT: Restructure previous response (no new search)

User query: "{query}"

Respond in this EXACT format (numbers only, no explanations):
ANALYTICAL: [0-100]
STATISTICS: [0-100]
CONVERSATIONAL: [0-100]
DIRECT: [0-100]
UTILITY: [0-100]
REFORMAT: [0-100]"""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": classification_prompt}]}],
            inferenceConfig={"maxTokens": 100, "temperature": 0}
        )
        
        result = response['output']['message']['content'][0]['text'].strip()
        
        # Parse scores
        scores = {}
        for line in result.split('\n'):
            line = line.strip()
            if ':' in line:
                parts = line.split(':')
                intent_name = parts[0].strip().upper()
                try:
                    score = int(''.join(filter(str.isdigit, parts[1])))
                    scores[intent_name] = min(100, max(0, score))
                except:
                    pass
        
        # Determine primary and check for hybrids
        if scores:
            sorted_intents = sorted(scores.items(), key=lambda x: x[1], reverse=True)
            primary = sorted_intents[0][0]
            primary_score = sorted_intents[0][1]
            
            # Check for hybrid: if two intents have significant scores
            if len(sorted_intents) > 1:
                secondary = sorted_intents[1][0]
                secondary_score = sorted_intents[1][1]
                
                # Hybrid threshold: secondary intent >= 40% and primary not dominant (< 70%)
                if secondary_score >= 40 and primary_score < 70:
                    # Create hybrid intent for analytical + statistics combination
                    if set([primary, secondary]) == set(['ANALYTICAL', 'STATISTICS']):
                        return 'analytical_statistics'
            
            intent_map = {
                'ANALYTICAL': 'analytical',
                'CONVERSATIONAL': 'conversational', 
                'DIRECT': 'direct',
                'UTILITY': 'utility',
                'REFORMAT': 'reformat',
                'STATISTICS': 'statistics'
            }
            return intent_map.get(primary, 'analytical')
        
        return 'analytical'
        
    except Exception as e:
        print(f"Error in LLM intent classification: {e}")
        # Smart fallback with hybrid detection
        return _fallback_intent_classification(query)


def _fallback_intent_classification(query: str) -> str:
    """
    Smart fallback intent classification using pattern matching.
    Handles negations and hybrid intents.
    """
    query_lower = query.lower()
    
    # Handle negations first - don't classify based on negated terms
    negation_patterns = ["don't", "dont", "not", "no ", "without", "except", "exclude"]
    has_negation = any(neg in query_lower for neg in negation_patterns)
    
    # Score-based classification
    scores = {
        'reformat': 0,
        'statistics': 0,
        'conversational': 0,
        'utility': 0,
        'direct': 0,
        'analytical': 0
    }
    
    # Reformat patterns (check position - should be about reformatting something)
    reformat_patterns = ['in tabular format', 'in a table', 'as a table', 'put that in', 
                         'format that', 'convert to', 'reformat', 'show that as', 
                         'make it a', 'turn into', 'restructure']
    for p in reformat_patterns:
        if p in query_lower:
            scores['reformat'] += 30
    
    # Statistics patterns (but check if negated)
    stats_patterns = ['stats', 'statistics', 'numbers', 'figures', 'amounts', 
                      'funding', 'how much', 'percentages', 'numerical', 'dollar',
                      'budget', 'cost', 'price', 'total', 'sum']
    for p in stats_patterns:
        if p in query_lower:
            # Check if this term appears after a negation
            idx = query_lower.find(p)
            context_before = query_lower[max(0, idx-20):idx]
            if not any(neg in context_before for neg in negation_patterns):
                scores['statistics'] += 15
    
    # Conversational patterns
    conv_patterns = ['tell me more', 'explain', 'elaborate', 'in depth', 'why is', 
                     'how does', 'what does this mean', 'can you expand', 'deeper']
    for p in conv_patterns:
        if p in query_lower:
            scores['conversational'] += 25
    
    # Utility patterns
    utility_patterns = ['list all', 'extract all', 'citations', 'give me all the', 
                        'show all', 'enumerate']
    for p in utility_patterns:
        if p in query_lower:
            scores['utility'] += 20
    
    # Direct question patterns
    direct_patterns = ['what is the', 'who is', 'when was', 'when did', 'how many', 
                       'what year', 'which', 'where is', 'what date']
    for p in direct_patterns:
        if p in query_lower:
            scores['direct'] += 20
    
    # Analytical patterns
    analytical_patterns = ['summarize', 'summary', 'key findings', 'analyze', 'compare',
                           'overview', 'main points', 'synthesis', 'assessment']
    for p in analytical_patterns:
        if p in query_lower:
            scores['analytical'] += 20
    
    # Get top two intents
    sorted_intents = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    primary = sorted_intents[0]
    secondary = sorted_intents[1]
    
    # Check for hybrid
    if primary[1] > 0 and secondary[1] > 0:
        if primary[1] - secondary[1] < 15:  # Close scores
            if set([primary[0], secondary[0]]) == set(['analytical', 'statistics']):
                return 'analytical_statistics'
    
    # Return highest scoring, default to analytical
    if primary[1] > 0:
        return primary[0]
    return 'analytical'


# ==========================================
# ANALYSIS HELPERS
# ==========================================

def run_sub_query(query_embedding_func, index, namespace: str, sub_query: str, top_k: int = 10) -> List[Dict]:
    """Helper function to run a sub-query and get relevant chunks"""
    sub_embedding = query_embedding_func(sub_query)
    if not sub_embedding:
        return []
    
    results = index.query(
        vector=sub_embedding,
        namespace=namespace,
        top_k=top_k,
        include_metadata=True
    )
    
    chunks = []
    for match in results.get('matches', []):
        metadata = match.get('metadata', {})
        chunks.append({
            'text': metadata.get('text', metadata.get('contextual_text', '')),
            'doc_name': metadata.get('doc_name', metadata.get('filename', 'Unknown')),
            'chunk_index': metadata.get('chunk_index', 0),
            'score': match.get('score', 0)
        })
    
    return chunks


def analyze_document_phase(doc_name: str, chunks: List[Dict], query: str, 
                           phase_num: int, total_phases: int) -> str:
    """Analyze a phase/portion of a document - returns STRUCTURED findings with real quotes"""
    context = "\n\n".join([f"[Chunk {c.get('chunk_index', i)}]: {c.get('text', '')[:1500]}" 
                          for i, c in enumerate(chunks)])
    
    phase_info = f"Phase {phase_num}/{total_phases}" if total_phases > 1 else ""
    
    prompt = f"""Analyze these document excerpts for: {query}

Document: {doc_name} {phase_info}

{context}

Provide SPECIFIC findings with DIRECT QUOTES from the text. Format:
1. [Finding]: "Direct quote from text"
2. [Finding]: "Direct quote from text"

Be specific - names, dates, numbers, exact terminology."""
    
    system_prompt = "You are a research analyst extracting specific findings with evidence."
    result = call_nova_pro_sync(prompt, system_prompt, max_tokens=2000)
    return result


def analyze_single_document(doc_name: str, all_chunks: List[Dict], query: str) -> str:
    """Analyze a single document, splitting into phases if too large"""
    total_chunks = len(all_chunks)
    
    if total_chunks <= 10:
        # Single phase
        return analyze_document_phase(doc_name, all_chunks, query, 1, 1)
    
    # Multiple phases
    num_phases = min(3, (total_chunks + 9) // 10)
    phase_results = []
    
    for phase_idx in range(num_phases):
        start_idx = phase_idx * (total_chunks // num_phases)
        end_idx = start_idx + (total_chunks // num_phases) if phase_idx < num_phases - 1 else total_chunks
        phase_chunks = all_chunks[start_idx:end_idx]
        
        result = analyze_document_phase(doc_name, phase_chunks, query, phase_idx + 1, num_phases)
        phase_results.append(result)
    
    return "\n\n---\n\n".join(phase_results)


def is_broad_query(query: str) -> bool:
    """Detect if query requires comprehensive document-by-document analysis"""
    broad_indicators = [
        'all documents', 'across all', 'comprehensive', 'landscape', 
        'evolution', 'compare', 'contrast', 'patterns', 'themes',
        'mapping', 'overview', 'summary of all'
    ]
    return any(indicator in query.lower() for indicator in broad_indicators)

def background_index_documents(task_id: str, project_id: str, user_email: str):
    """Background function to index documents."""
    try:
        project = load_project_metadata(project_id)
        if not project:
            update_task(task_id, status=TaskStatus.FAILED, error='Project not found')
            return
        
        documents = project.get('documents', [])
        docs_to_index = [d for d in documents if not d.get('indexed')]
        namespace = get_project_namespace(project_id)
        
        total_chunks = 0
        documents_indexed = 0
        
        # Collect ALL chunks for BM25 index (built at the end)
        all_bm25_chunks = []
        
        for doc_idx, doc in enumerate(docs_to_index):
            # Check if cancelled
            if is_task_cancelled(task_id):
                update_task(task_id, status=TaskStatus.CANCELLED)
                return
            
            doc_id = doc.get('doc_id')
            filename = doc.get('filename')
            s3_key = doc.get('s3_key')
            
            update_task(task_id, status=TaskStatus.RUNNING, progress={
                'current_document': filename,
                'documents_complete': doc_idx,
                'total_documents': len(docs_to_index),
                'total_chunks': total_chunks
            })
            
            try:
                # Get document content
                response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=s3_key)
                file_content = response['Body'].read()
                text, _ = extract_text_from_file(file_content, filename)
                
                # Generate context and chunks
                doc_context = generate_document_context(text, filename)
                chunks = chunk_text(text)
                
                # Process chunks
                vectors = []
                for chunk_idx, chunk in enumerate(chunks):
                    if is_task_cancelled(task_id):
                        update_task(task_id, status=TaskStatus.CANCELLED)
                        return
                    
                    contextual_text = generate_contextual_chunk(chunk, doc_context)
                    embedding = get_embedding(contextual_text)
                    
                    if embedding:
                        vector_id = f"{doc_id}-{chunk_idx}"
                        vectors.append({
                            'id': vector_id,
                            'values': embedding,
                            'metadata': {
                                'doc_id': doc_id,
                                'doc_name': filename,
                                'filename': filename,
                                'chunk_index': chunk_idx,
                                'text': chunk,
                                'contextual_text': contextual_text,
                                'project_id': project_id
                            }
                        })
                        
                        # Collect chunk for BM25 index (uses contextual_text for better matching)
                        all_bm25_chunks.append({
                            'id': vector_id,
                            'text': contextual_text,
                            'doc_id': doc_id,
                            'doc_name': filename,
                            'chunk_index': chunk_idx
                        })
                        
                        if len(vectors) >= 50:
                            analysis_index.upsert(vectors=vectors, namespace=namespace)
                            total_chunks += len(vectors)
                            vectors = []
                
                # Upsert remaining
                if vectors:
                    analysis_index.upsert(vectors=vectors, namespace=namespace)
                    total_chunks += len(vectors)
                
                # Mark indexed
                doc['indexed'] = True
                doc['indexed_at'] = datetime.now().isoformat()
                doc['chunk_count'] = len(chunks)
                documents_indexed += 1
                
            except Exception as e:
                print(f"Error indexing {filename}: {e}")
                continue
        
        # Save project
        project['updated_at'] = datetime.now().isoformat()
        save_project_metadata(project_id, project)
        
        # Build and save BM25 index from collected chunks (DURING indexing - efficient!)
        # This is much faster than fetching from Pinecone later
        if all_bm25_chunks:
            update_task(task_id, status=TaskStatus.RUNNING, progress={
                'current_document': 'Building search index...',
                'documents_complete': len(docs_to_index),
                'total_documents': len(docs_to_index),
                'total_chunks': total_chunks
            })
            try:
                # IMPORTANT: Merge with existing chunks when adding docs to existing project
                # This prevents losing old documents from the BM25 index
                existing_bm25, existing_chunks = load_bm25_from_s3(project_id)
                if existing_chunks:
                    # Get IDs of new chunks to avoid duplicates
                    new_chunk_ids = set(c['id'] for c in all_bm25_chunks)
                    # Keep existing chunks that aren't being replaced
                    merged_chunks = [c for c in existing_chunks if c.get('id') not in new_chunk_ids]
                    merged_chunks.extend(all_bm25_chunks)
                    print(f"📎 Merged BM25: {len(existing_chunks)} existing + {len(all_bm25_chunks)} new = {len(merged_chunks)} total")
                    all_bm25_chunks = merged_chunks
                
                build_and_save_bm25_index(project_id, all_bm25_chunks)
            except Exception as bm25_err:
                print(f"BM25 index build warning: {bm25_err}")
                # Non-fatal - BM25 can be built lazily on first query
        else:
            # No chunks indexed, invalidate any existing cache
            invalidate_bm25_cache(project_id)
        
        # Generate/update project profile for dynamic behavior
        try:
            update_task(task_id, status=TaskStatus.RUNNING, progress={
                'current_document': 'Generating profile...',
                'documents_complete': len(docs_to_index),
                'total_documents': len(docs_to_index),
                'total_chunks': total_chunks
            })
            # Include user-provided project description for better profiling
            project_description = project.get('description', '')
            profile = profile_project_documents(project_id, documents, project_description=project_description)
            save_project_profile(project_id, profile)
        except Exception as profile_err:
            print(f"Profile generation warning: {profile_err}")
            # Non-fatal - continue even if profiling fails
        
        update_task(task_id, status=TaskStatus.COMPLETED, progress={
            'documents_indexed': documents_indexed,
            'total_chunks': total_chunks
        })
        
    except Exception as e:
        print(f"Background indexing error: {e}")
        traceback.print_exc()
        update_task(task_id, status=TaskStatus.FAILED, error=str(e))
