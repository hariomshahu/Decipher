#!/usr/bin/env python3
"""
Chat API with Intelligent Multi-Step Hybrid Retrieval

Implements:
- Stateless chat endpoint
- File upload support
- Nova Pro-based intelligent chunk filtering
- Dynamic full document fetching
- Server-Sent Events (SSE) streaming
- Context window management
"""

import os
import json
import boto3
import time
import re
import sys
from datetime import datetime
from flask import jsonify, request, Response, stream_with_context, g
from werkzeug.utils import secure_filename
import hashlib
import uuid
from retrieval_system import RetrievalComparison
from filter_extractor import FilterExtractor
from dotenv import load_dotenv
from cognito_auth import optional_auth
import PyPDF2
import docx
import io

load_dotenv()

# Initialize AWS clients
bedrock_runtime = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'eu-north-1'))
s3_client = boto3.client('s3', region_name=os.getenv('AWS_REGION', 'eu-north-1'))
S3_BUCKET = os.getenv('S3_BUCKET')
UPLOAD_BUCKET = os.getenv('UPLOAD_BUCKET', S3_BUCKET)  # Separate bucket for uploads

# Initialize retrieval system
retrieval_system = RetrievalComparison()
filter_extractor = FilterExtractor()

# Allowed file extensions
ALLOWED_EXTENSIONS = {'pdf', 'docx', 'txt'}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

# Model configuration
# Using EU region inference profile for Nova Pro
NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
MAX_CONTEXT_TOKENS = 300000  # Nova Pro limit
CONTEXT_WARNING_THRESHOLD = 0.8  # 80% of limit

# Conversation history management
MAX_HISTORY_MESSAGES = 20  # Keep last N messages in full detail
HISTORY_SUMMARY_THRESHOLD = 10  # Summarize when history exceeds this
MAX_HISTORY_TOKENS = 2000  # Max tokens for history context (~5000 chars)


def allowed_file(filename):
    """Check if file extension is allowed"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def extract_text_from_file(file_obj, filename):
    """Extract text from uploaded file and return text with page count estimate"""
    ext = filename.rsplit('.', 1)[1].lower()

    try:
        if ext == 'txt':
            text = file_obj.read().decode('utf-8')
            # Estimate pages: ~1250 chars per page (rough estimate)
            num_pages = max(1, len(text) // 1250)
            return text, num_pages

        elif ext == 'pdf':
            file_content = file_obj.read()
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_content))
            text = ""
            num_pages = len(pdf_reader.pages)
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
            return text, num_pages

        elif ext == 'docx':
            file_content = file_obj.read()
            doc = docx.Document(io.BytesIO(file_content))
            text = "\n".join([paragraph.text for paragraph in doc.paragraphs])
            # Estimate pages: ~1250 chars per page (rough estimate)
            num_pages = max(1, len(text) // 1250)
            return text, num_pages

    except Exception as e:
        raise Exception(f"Error extracting text from {ext} file: {str(e)}")

    return "", 0


def _upload_s3_key(user_id, file_id):
    """Build the S3 object key for a user-uploaded file."""
    return f"uploads/{user_id}/{file_id}.json"


def store_upload_in_s3(user_id, file_id, filename, text_content, num_pages, file_size):
    """Persist extracted text to S3 so the stream endpoint can retrieve it by ID."""
    key = _upload_s3_key(user_id, file_id)
    payload = json.dumps({
        'file_id': file_id,
        'filename': filename,
        'text_content': text_content,
        'num_pages': num_pages,
        'file_size': file_size,
        'uploaded_at': datetime.utcnow().isoformat(),
        'user_id': user_id,
    })
    s3_client.put_object(
        Bucket=UPLOAD_BUCKET,
        Key=key,
        Body=payload.encode('utf-8'),
        ContentType='application/json',
    )
    return key


def fetch_upload_from_s3(user_id, file_id):
    """Retrieve the stored upload JSON from S3. Returns dict or None."""
    key = _upload_s3_key(user_id, file_id)
    try:
        resp = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        return json.loads(resp['Body'].read().decode('utf-8'))
    except s3_client.exceptions.NoSuchKey:
        return None
    except Exception as e:
        sys.stderr.write(f"Error fetching upload {key}: {e}\n")
        sys.stderr.flush()
        return None


def generate_presigned_url(s3_key, expiration=3600, bucket=None):
    """Generate presigned URL for S3 object"""
    try:
        url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': bucket or S3_BUCKET, 'Key': s3_key},
            ExpiresIn=expiration
        )
        return url
    except Exception as e:
        print(f"Error generating presigned URL: {e}")
        return None


def fetch_full_document_from_s3(s3_key):
    """Fetch and extract full document text from S3"""
    try:
        response = s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
        file_content = response['Body'].read()

        # Determine file type and extract text
        if s3_key.endswith('.pdf'):
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_content))
            text = ""
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
            return text

        elif s3_key.endswith('.docx'):
            doc = docx.Document(io.BytesIO(file_content))
            text = "\n".join([paragraph.text for paragraph in doc.paragraphs])
            return text

        elif s3_key.endswith('.txt'):
            return file_content.decode('utf-8')

        else:
            # Try to decode as text
            return file_content.decode('utf-8', errors='ignore')

    except Exception as e:
        print(f"Error fetching document from S3 ({s3_key}): {e}")
        return None


def call_nova_pro(prompt, system_prompt=None, max_tokens=4096, temperature=0.7):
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

        # Safely extract text from response
        try:
            return response['output']['message']['content'][0]['text']
        except (KeyError, IndexError, TypeError) as e:
            print(f"Error parsing Nova Pro response structure: {e}")
            print(f"Response keys: {list(response.keys()) if isinstance(response, dict) else 'Not a dict'}")
            if 'output' in response:
                print(f"Output keys: {list(response['output'].keys()) if isinstance(response.get('output'), dict) else 'Not a dict'}")
            raise Exception(f"Unexpected response structure from Nova Pro: {e}")

    except Exception as e:
        print(f"Error calling Nova Pro: {e}")
        raise


def estimate_tokens(text):
    """
    Improved token estimation following industry standards.
    Uses a more accurate approximation: ~0.75 tokens per word, ~4 chars per token.
    """
    if not text:
        return 0
    # More accurate: count words and characters
    words = len(text.split())
    chars = len(text)
    # Average: 1.3 tokens per word, or 4 chars per token
    token_estimate = max(words * 1.3, chars / 4)
    return int(token_estimate)


def summarize_conversation_history(history_messages, max_summary_tokens=400):
    """
    Summarize older conversation history following industry best practices.
    Preserves key entities, topics, decisions, and context.
    """
    if not history_messages:
        return ""
    
    # Build conversation text with proper formatting
    conversation_text = "\n".join([
        f"{msg.get('role', 'user').upper()}: {msg.get('content', '')}"
        for msg in history_messages
    ])
    
    # If conversation is short, return a simple summary
    if len(conversation_text) < 500:
        return f"Earlier discussion: {conversation_text[:400]}..."
    
    summary_prompt = f"""Summarize this conversation history following these guidelines:

1. **Preserve Key Information**:
   - Main topics and subjects discussed
   - Important entities (people, places, organizations, concepts)
   - Key decisions, conclusions, or agreements
   - User preferences or stated requirements

2. **Maintain Context**:
   - Preserve the flow of the conversation
   - Keep track of what was asked and what was answered
   - Note any follow-up questions or clarifications

3. **Be Concise but Comprehensive**:
   - Focus on information that would be needed for future context
   - Remove redundant or repetitive information
   - Keep the summary under {max_summary_tokens} tokens

Conversation History:
{conversation_text}

Provide a clear, structured summary that preserves essential context:"""
    
    try:
        summary = call_nova_pro(
            summary_prompt,
            system_prompt="""You are an expert conversation summarizer. Your task is to create concise, comprehensive summaries that preserve:
- Key topics and main subjects
- Important entities (names, places, concepts, technical terms)
- Decisions, conclusions, and agreements
- User preferences and requirements
- Context needed for future conversations

Be thorough but concise. Focus on information that would be essential for maintaining conversation context.""",
            max_tokens=max_summary_tokens,
            temperature=0.2  # Lower temperature for more consistent summaries
        )
        return summary.strip()
    except Exception as e:
        sys.stderr.write(f"Error summarizing history: {e}\n")
        sys.stderr.flush()
        # Fallback: return a truncated version with key info
        truncated = conversation_text[:800] if len(conversation_text) > 800 else conversation_text
        return f"Previous conversation (truncated): {truncated}..."


def manage_conversation_history(history, max_recent=5, max_tokens=MAX_HISTORY_TOKENS):
    """
    Manage conversation history following industry best practices.
    
    Uses a sliding window approach with progressive summarization:
    - Keeps recent messages (last N exchanges) in full detail
    - Summarizes older messages when context gets large
    - Ensures total context stays within token limits
    
    Industry Standards:
    - Keep last 3-5 exchanges in full detail
    - Summarize older exchanges progressively
    - Use clear separation between summary and recent messages
    - Preserve key entities, topics, and decisions in summary
    
    Returns: (recent_messages, summary_text, full_history_text)
    """
    if not history:
        return [], "", ""
    
    # Filter to only user and assistant messages (exclude system messages)
    filtered_history = [msg for msg in history if msg.get('role') in ['user', 'assistant']]
    
    if not filtered_history:
        return [], "", ""
    
    # Build full history text to check size
    full_history_text = "\n".join([
        f"{msg.get('role', 'user').upper()}: {msg.get('content', '')}"
        for msg in filtered_history
    ])
    
    # Estimate tokens for full history
    estimated_tokens = estimate_tokens(full_history_text)
    
    # If conversation is short and within limits, return all
    if len(filtered_history) <= max_recent and estimated_tokens <= max_tokens:
        return filtered_history, "", full_history_text
    
    # Conversation is long - use sliding window with summarization
    # Keep recent messages in full detail
    recent_messages = filtered_history[-max_recent:]
    older_messages = filtered_history[:-max_recent]
    
    # Build recent history text
    recent_text = "\n".join([
        f"{msg.get('role', 'user').upper()}: {msg.get('content', '')}"
        for msg in recent_messages
    ])
    
    # Calculate how many tokens we have for summary
    recent_tokens = estimate_tokens(recent_text)
    available_tokens_for_summary = max(0, max_tokens - recent_tokens - 100)  # Reserve 100 tokens for formatting
    
    # Summarize older messages if we have space
    summary = ""
    if older_messages and available_tokens_for_summary > 100:  # Only summarize if we have meaningful space
        # Calculate max summary tokens (leave room for formatting)
        max_summary_tokens = min(available_tokens_for_summary - 50, 500)  # Cap at 500 tokens
        if max_summary_tokens > 100:
            summary = summarize_conversation_history(older_messages, max_summary_tokens=max_summary_tokens)
    
    # Build final history text
    if summary:
        full_history_text = f"""## Previous Conversation Summary

{summary}

---

## Recent Conversation

{recent_text}"""
    else:
        # If no summary (too little space), just use recent with note
        full_history_text = f"""## Recent Conversation

{recent_text}

(Note: Earlier conversation history was truncated due to length)"""
    
    # Final check: if still too long, truncate recent messages
    final_tokens = estimate_tokens(full_history_text)
    if final_tokens > max_tokens:
        # Calculate how much to keep from recent messages
        if summary:
            summary_tokens = estimate_tokens(summary)
            available_for_recent = max_tokens - summary_tokens - 150  # Reserve for formatting
        else:
            available_for_recent = max_tokens - 100
        
        if available_for_recent > 200:  # Only if we have meaningful space
            # Truncate recent messages
            chars_per_token = 4
            max_chars = available_for_recent * chars_per_token
            recent_text_truncated = recent_text[-max_chars:] if len(recent_text) > max_chars else recent_text
            
            if summary:
                full_history_text = f"""## Previous Conversation Summary

{summary}

---

## Recent Conversation (truncated)

{recent_text_truncated}"""
            else:
                full_history_text = f"""## Recent Conversation (truncated)

{recent_text_truncated}"""
    
    return recent_messages, summary, full_history_text


def chat_upload_file(app):
    """Handle file upload for chat context — extracts text and persists to S3."""
    @app.route('/api/chat/upload', methods=['POST'])
    @optional_auth
    def upload_file():
        try:
            if 'file' not in request.files:
                return jsonify({'success': False, 'error': 'No file provided'}), 400

            file = request.files['file']

            if file.filename == '':
                return jsonify({'success': False, 'error': 'No file selected'}), 400

            if not allowed_file(file.filename):
                return jsonify({
                    'success': False,
                    'error': f'File type not allowed. Allowed types: {", ".join(ALLOWED_EXTENSIONS)}'
                }), 400

            file.seek(0, 2)
            file_size = file.tell()
            file.seek(0)

            if file_size > MAX_FILE_SIZE:
                return jsonify({
                    'success': False,
                    'error': f'File too large. Maximum size: {MAX_FILE_SIZE / 1024 / 1024}MB'
                }), 400

            filename = secure_filename(file.filename)
            try:
                text_content, num_pages = extract_text_from_file(file, filename)
            except Exception as e:
                return jsonify({'success': False, 'error': str(e)}), 500

            if not text_content or not text_content.strip():
                return jsonify({'success': False, 'error': 'Could not extract any text from the uploaded file'}), 400

            file_id = uuid.uuid4().hex
            user_id = getattr(g, 'user_id', None) or 'anonymous'

            s3_key = store_upload_in_s3(user_id, file_id, filename, text_content, num_pages, file_size)
            sys.stderr.write(f"[upload] stored {filename} → s3://{UPLOAD_BUCKET}/{s3_key}  ({len(text_content)} chars, {num_pages} pages)\n")
            sys.stderr.flush()

            return jsonify({
                'success': True,
                'file': {
                    'id': file_id,
                    'filename': filename,
                    'size': file_size,
                    'num_pages': num_pages,
                    'full_text_length': len(text_content),
                    'user_id': user_id,
                }
            })

        except Exception as e:
            sys.stderr.write(f"[upload] error: {e}\n")
            sys.stderr.flush()
            return jsonify({'success': False, 'error': str(e)}), 500


def chat_stream(app):
    """Streaming chat endpoint with SSE"""
    @app.route('/api/chat/stream', methods=['POST'])
    @optional_auth
    def stream_chat():
        def generate():
            try:
                data = request.get_json()
                query = data.get('query', '')
                history = data.get('history', [])
                uploaded_files_raw = data.get('uploaded_files', [])

                # If authenticated and no conversation_id provided, create one
                _stream_user_id = getattr(g, 'user_id', None)
                if _stream_user_id and not data.get('conversation_id'):
                    try:
                        from conversation_api import create_conversation_for_stream
                        title = query[:100] if query else "New Chat"
                        new_id = create_conversation_for_stream(_stream_user_id, title)
                        if new_id:
                            yield f"data: {json.dumps({'type': 'conversation_id', 'conversation_id': new_id})}\n\n"
                    except Exception as _e:
                        sys.stderr.write(f"[stream] conversation create failed: {_e}\n")
                        sys.stderr.flush()

                # Hydrate uploaded files from S3 — the frontend only sends id + filename
                uploaded_files = []
                for uf in uploaded_files_raw:
                    file_id = uf.get('id')
                    user_id = uf.get('user_id', 'anonymous')
                    if not file_id:
                        continue
                    stored = fetch_upload_from_s3(user_id, file_id)
                    if stored:
                        uploaded_files.append({
                            'id': file_id,
                            'filename': stored.get('filename', uf.get('filename', 'uploaded file')),
                            'text_content': stored.get('text_content', ''),
                            'num_pages': stored.get('num_pages', 0),
                            's3_key': _upload_s3_key(user_id, file_id),
                        })
                    else:
                        sys.stderr.write(f"[stream] could not fetch upload {file_id} for user {user_id}\n")
                        sys.stderr.flush()

                # Detect if user wants to exclude citations (check current query and conversation history)
                query_lower = query.lower()
                
                # Check current query for citation exclusion phrases
                exclude_citations_current = any(phrase in query_lower for phrase in [
                    'do not include citations', 'don\'t include citations', 'no citations',
                    'without citations', 'exclude citations', 'omit citations',
                    'do not cite', 'don\'t cite', 'no cite', 'without citing',
                    'no references', 'without references', 'exclude references'
                ])
                
                # Check conversation history for previous citation exclusion requests
                exclude_citations_history = False
                if history:
                    for msg in history:
                        if msg.get('role') == 'user':
                            msg_content = msg.get('content', '').lower()
                            if any(phrase in msg_content for phrase in [
                                'do not include citations', 'don\'t include citations', 'no citations',
                                'without citations', 'exclude citations', 'omit citations',
                                'do not cite', 'don\'t cite', 'no cite', 'without citing',
                                'no references', 'without references', 'exclude references'
                            ]):
                                exclude_citations_history = True
                                break
                
                # Also check if user is asking for natural/flowing text (often implies no citations)
                natural_text_request = any(phrase in query_lower for phrase in [
                    'make it read more natural', 'more natural', 'read naturally', 'flow better',
                    'less bullet', 'too bullet', 'not so bullet', 'more flowing', 'more narrative'
                ])
                
                # Combine all checks - exclude citations if explicitly requested or if asking for natural text
                exclude_citations = exclude_citations_current or exclude_citations_history or natural_text_request
                
                # Remove the citation exclusion instruction from the query for processing
                if exclude_citations_current:
                    # Clean the query to remove citation-related instructions
                    cleaned_query = query
                    for phrase in ['do not include citations', 'don\'t include citations', 'no citations',
                                  'without citations', 'exclude citations', 'omit citations',
                                  'do not cite', 'don\'t cite', 'no cite', 'without citing',
                                  'no references', 'without references', 'exclude references']:
                        # Remove phrase (case insensitive)
                        cleaned_query = re.sub(re.escape(phrase), '', cleaned_query, flags=re.IGNORECASE)
                    query = cleaned_query.strip()
                    if not query:
                        query = data.get('query', '')  # Fallback to original if cleaning removed everything

                if not query:
                    yield f"data: {json.dumps({'type': 'error', 'message': 'Query is required'})}\n\n"
                    return

                # Check if uploaded files are present
                uploaded_files_present = uploaded_files and len(uploaded_files) > 0
                
                # If uploaded files are present, analyze them to determine if RAG would be helpful
                if uploaded_files_present:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing uploaded document...'})}\n\n"
                    
                    # Combine all uploaded file content (truncate for analysis)
                    uploaded_content = []
                    uploaded_summaries = []
                    for uploaded_file in uploaded_files:
                        if 'text_content' in uploaded_file:
                            filename = uploaded_file.get('filename', 'uploaded file')
                            content = uploaded_file.get('text_content', '')
                            if content:
                                # Use first 5000 chars for analysis
                                content_preview = content[:5000] + ('...' if len(content) > 5000 else '')
                                uploaded_content.append(f"[Uploaded Document: {filename}]:\n{content}")
                                uploaded_summaries.append(f"File: {filename}\nPreview: {content_preview}")
                    
                    if not uploaded_content:
                        yield f"data: {json.dumps({'type': 'error', 'message': 'Uploaded file has no text content'})}\n\n"
                        yield f"data: {json.dumps({'type': 'done'})}\n\n"
                        return
                    
                    combined_preview = "\n\n---\n\n".join(uploaded_summaries)
                    
                    # AI decides if RAG knowledge base would be helpful
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Determining if knowledge base would be helpful...'})}\n\n"
                    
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
}}

Examples:
- Uploaded doc about USAID project + question "tell me about it" → rag_helpful: true (can find related USAID programs)
- Uploaded doc about personal interview + question "tell me about it" → rag_helpful: false (unrelated to USAID)
- Uploaded doc about health program + question "compare with other programs" → rag_helpful: true (can find similar programs)
- Uploaded doc about random topic + question "what is this" → rag_helpful: false (unrelated)"""

                    try:
                        rag_decision_response = call_nova_pro(
                            rag_decision_prompt,
                            system_prompt="You are an expert at determining if a knowledge base search would be helpful. Return only valid JSON.",
                            max_tokens=200,
                            temperature=0.2
                        )
                        
                        # Parse decision
                        cleaned_response = rag_decision_response.strip()
                        if cleaned_response.startswith('```'):
                            lines = cleaned_response.split('\n')
                            if lines[0].startswith('```'):
                                lines = lines[1:]
                            if lines and lines[-1].strip() == '```':
                                lines = lines[:-1]
                            cleaned_response = '\n'.join(lines)
                        
                        rag_decision = json.loads(cleaned_response)
                        rag_helpful = rag_decision.get('rag_helpful', False)
                        reason = rag_decision.get('reason', '')
                        
                        sys.stderr.write(f"\n=== RAG DECISION ===\n")
                        sys.stderr.write(f"Query: {query}\n")
                        sys.stderr.write(f"RAG Helpful: {rag_helpful}\n")
                        sys.stderr.write(f"Reason: {reason}\n")
                        sys.stderr.write(f"===================\n")
                        sys.stderr.flush()
                        
                        if not rag_helpful:
                            # RAG not helpful - use only uploaded file
                            yield f"data: {json.dumps({'type': 'status', 'message': 'Knowledge base not relevant - using uploaded document only'})}\n\n"
                            
                            combined_content = "\n\n---\n\n".join(uploaded_content)
                            
                            # Use conversation history if available
                            recent_msgs, summary, history_text = manage_conversation_history(
                                history, max_recent=5, max_tokens=1000
                            )
                            history_section = f"{history_text}\n\n" if history_text.strip() else ""
                            
                            yield f"data: {json.dumps({'type': 'status', 'message': 'Generating answer from uploaded document...'})}\n\n"
                            
                            # Generate answer from uploaded file only
                            answer_prompt = f"""{history_section}User Question: {query}

Uploaded Document Content:
{combined_content}

Please answer the user's question based on the uploaded document content above. Provide a comprehensive answer using only the information from the uploaded document(s). If the question cannot be answered from the document, say so clearly.

Answer:"""
                            
                            response = call_nova_pro(
                                answer_prompt,
                                system_prompt="You are a helpful assistant. Answer questions based on the uploaded document content provided. Use only information from the uploaded documents.",
                                max_tokens=2048,
                                temperature=0.4
                            )
                            
                            # Create sources from uploaded files
                            sources = []
                            for i, uploaded_file in enumerate(uploaded_files, 1):
                                sources.append({
                                    'id': i,
                                    'title': uploaded_file.get('filename', 'Uploaded Document'),
                                    'excerpt': uploaded_file.get('text_content', '')[:200] if 'text_content' in uploaded_file else '',
                                    'score': 1.0,
                                    's3_key': uploaded_file.get('s3_key'),
                                    'url': generate_presigned_url(uploaded_file.get('s3_key'), bucket=UPLOAD_BUCKET) if uploaded_file.get('s3_key') else None
                                })
                            
                            yield f"data: {json.dumps({'type': 'answer', 'content': response, 'sources': sources})}\n\n"
                            
                            # Generate follow-up questions for uploaded file answers too
                            yield f"data: {json.dumps({'type': 'status', 'message': 'Generating follow-up questions...'})}\n\n"
                            try:
                                followup_prompt = f"""Based on the following question and answer about an uploaded document, generate 3 concise, relevant follow-up questions.

Original Question: {query}

Answer Provided:
{response}

Generate 3 follow-up questions that help explore the document further. Return ONLY a JSON array: ["question 1", "question 2", "question 3"]"""
                                
                                followup_response = call_nova_pro(
                                    followup_prompt,
                                    system_prompt="Return only valid JSON array with exactly 3 questions.",
                                    max_tokens=200,
                                    temperature=0.7
                                )
                                
                                cleaned_followup = followup_response.strip()
                                if cleaned_followup.startswith('```'):
                                    lines = cleaned_followup.split('\n')
                                    if lines[0].startswith('```'):
                                        lines = lines[1:]
                                    if lines and lines[-1].strip() == '```':
                                        lines = lines[:-1]
                                    cleaned_followup = '\n'.join(lines)
                                
                                followup_questions = json.loads(cleaned_followup)
                                if isinstance(followup_questions, list) and len(followup_questions) >= 3:
                                    yield f"data: {json.dumps({'type': 'followup_questions', 'questions': followup_questions[:3]})}\n\n"
                            except Exception as e:
                                sys.stderr.write(f"Error generating follow-up questions: {e}\n")
                                sys.stderr.flush()
                            
                            yield f"data: {json.dumps({'type': 'done'})}\n\n"
                            return
                        else:
                            # RAG is helpful - proceed with RAG search, but include uploaded file context
                            yield f"data: {json.dumps({'type': 'status', 'message': f'Knowledge base would be helpful - searching with uploaded document context...'})}\n\n"
                            # Continue to RAG pipeline below, uploaded files will be included in context
                    except Exception as e:
                        sys.stderr.write(f"Error in RAG decision: {e}\n")
                        sys.stderr.flush()
                        # On error, proceed with RAG (safer default)
                        yield f"data: {json.dumps({'type': 'status', 'message': 'Proceeding with knowledge base search...'})}\n\n"

                # Step 0: Classify query to determine if RAG is needed
                yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing your question...'})}\n\n"

                # Manage conversation history for classification (use smaller context)
                recent_msgs, summary, history_context = manage_conversation_history(
                    history, max_recent=3, max_tokens=500
                )
                classification_context = f"{history_context}\n\n" if history_context else ""

                classification_prompt = f"""{classification_context}Classify this user query into one of these categories:
1. CONVERSATIONAL: Greetings, small talk, thanks, confirmations, asking what the assistant can help with (e.g., "hi", "thanks", "ok", "great", "what can you help with?", "what do you know?")
2. GENERAL_KNOWLEDGE: Abstract conceptual questions not requiring specific documents (e.g., "what is renewable energy?", "how does solar power work?", "what is democracy?")
3. DOCUMENT_SPECIFIC: Questions about specific programs, projects, countries, regions, reports, evaluations, or data. This includes:
   - Questions about specific topics in specific regions (e.g., "development efforts in Africa", "education in Kenya")
   - Questions about programs, projects, or initiatives (e.g., "USAID programs", "child survival programs")
   - Questions asking for information about specific subjects (e.g., "tell me about X", "what are the Y in Z")

User Query: {query}

IMPORTANT CLASSIFICATION RULES:
- Questions about "development efforts", "programs", "projects", "initiatives", "reports" in specific regions/countries = DOCUMENT_SPECIFIC
- Questions asking "tell me about X" where X is a specific topic/region/program = DOCUMENT_SPECIFIC
- **CRITICAL**: If there is conversation history and the query is a follow-up with pronouns (it, its, they, them, this, that) or phrases like "tell me more", "explain more":
  - Check the conversation history above to see if the previous conversation was about GENERAL_KNOWLEDGE topics (like "what is machine learning", "explain data preprocessing", "how does X work", etc.)
  - If the previous conversation was about general knowledge/conceptual topics, classify as GENERAL_KNOWLEDGE
  - If the previous conversation was about specific USAID programs/projects/reports, classify as DOCUMENT_SPECIFIC
- Only abstract conceptual questions without specific context AND no conversation history = GENERAL_KNOWLEDGE

Return only one word: CONVERSATIONAL, GENERAL_KNOWLEDGE, or DOCUMENT_SPECIFIC"""

                classification = call_nova_pro(
                    classification_prompt,
                    system_prompt="You are a query classifier. Return only one word.",
                    max_tokens=10,
                    temperature=0.1
                ).strip().upper()

                # Handle conversational queries without RAG
                if "CONVERSATIONAL" in classification:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Responding...'})}\n\n"

                    # Get conversation history for context
                    _, _, history_context = manage_conversation_history(
                        history, max_recent=3, max_tokens=500
                    )
                    history_section = f"{history_context}\n\n" if history_context else ""
                    
                    conversational_prompt = f"""{history_section}User: {query}

Respond naturally to this message. If it's a follow-up question or refers to previous conversation, use the conversation history above to understand the context. Keep responses brief and warm."""

                    response = call_nova_pro(
                        conversational_prompt,
                        system_prompt="""You are a helpful, friendly assistant with access to comprehensive knowledge about USAID programs, projects, and development efforts worldwide.

When users ask what you can help with or what you know about, mention that you have extensive knowledge of USAID's work including:
- Development programs and projects across various countries
- Health, education, and humanitarian initiatives
- Reports, evaluations, and impact assessments
- Country-specific programs and interventions

Respond naturally to greetings and conversational messages. If the user asks a follow-up question, use the conversation history to understand what they're referring to.""",
                        max_tokens=150,
                        temperature=0.7
                    )

                    yield f"data: {json.dumps({'type': 'answer', 'content': response, 'sources': []})}\n\n"
                    
                    # Generate follow-up questions for conversational responses
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Generating follow-up questions...'})}\n\n"
                    try:
                        followup_prompt = f"""Based on this conversational exchange, generate 3 helpful follow-up questions.

User Message: {query}
Assistant Response: {response}

Generate 3 questions that help the user explore USAID programs or get started. Return ONLY a JSON array: ["question 1", "question 2", "question 3"]"""
                        
                        followup_response = call_nova_pro(
                            followup_prompt,
                            system_prompt="Return only valid JSON array with exactly 3 questions.",
                            max_tokens=200,
                            temperature=0.7
                        )
                        
                        cleaned_followup = followup_response.strip()
                        if cleaned_followup.startswith('```'):
                            lines = cleaned_followup.split('\n')
                            if lines[0].startswith('```'):
                                lines = lines[1:]
                            if lines and lines[-1].strip() == '```':
                                lines = lines[:-1]
                            cleaned_followup = '\n'.join(lines)
                        
                        followup_questions = json.loads(cleaned_followup)
                        if isinstance(followup_questions, list) and len(followup_questions) >= 3:
                            yield f"data: {json.dumps({'type': 'followup_questions', 'questions': followup_questions[:3]})}\n\n"
                    except Exception as e:
                        sys.stderr.write(f"Error generating follow-up questions: {e}\n")
                        sys.stderr.flush()
                    
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    return

                # Handle general knowledge without extensive RAG
                if "GENERAL_KNOWLEDGE" in classification:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Searching for relevant information...'})}\n\n"

                    # Check if this is a follow-up question that needs context expansion
                    expanded_query = query
                    if history:
                        # Get managed history to check if query is a follow-up (use more history for broader context)
                        _, _, expansion_history = manage_conversation_history(
                            history, max_recent=8, max_tokens=1500  # Increased to capture broader conversation context
                        )
                        
                        # Check if query seems to be a follow-up (mentions topics from history)
                        follow_up_check_prompt = f"""{expansion_history}

Current query: {query}

Is this query a follow-up question that refers to topics discussed in the previous conversation? 
- If the query asks about something mentioned in the conversation history (like "explain X" where X was mentioned before), it's a follow-up
- If the query asks to "explain in more detail" or "explain X in detail", check if X was mentioned earlier in the conversation (not just the last message)
- If the query is completely new and unrelated to the conversation, it's not a follow-up

Return only: FOLLOW_UP or NOT_FOLLOW_UP"""
                        
                        try:
                            follow_up_check = call_nova_pro(
                                follow_up_check_prompt,
                                system_prompt="You are a conversation analyzer. Determine if a query is a follow-up. Return only FOLLOW_UP or NOT_FOLLOW_UP.",
                                max_tokens=20,
                                temperature=0.1
                            ).strip().upper()
                            
                            if "FOLLOW_UP" in follow_up_check:
                                # Expand the query with context - look at broader conversation, not just last message
                                expansion_prompt = f"""{expansion_history}

Current query: {query}

This is a follow-up question. Analyze the ENTIRE conversation history to understand what the user is asking about.

IMPORTANT: 
- If the query says "explain X in detail" or "explain X in more detail", check if X was mentioned earlier in the conversation (not just the last message)
- For example, if the conversation was about "machine learning" → "algorithm selection" → "explain real world application in detail", the user likely wants "real world application of machine learning" (the main topic), not "real world application of algorithm selection" (the last subtopic)
- Look for the MAIN TOPIC or BROADER CONTEXT from earlier in the conversation, not just the immediate previous message

Examples:
- "explain movie recommendation" (after discussing machine learning) → "explain movie recommendation systems in machine learning"
- "explain real world application in detail" (after ML → algorithm selection) → "explain real world applications of machine learning in detail"
- "tell me about data collection" (after discussing ML) → "tell me about data collection for machine learning"

Return only the expanded query without explanation:"""
                                
                                expanded_query = call_nova_pro(
                                    expansion_prompt,
                                    system_prompt="You are a query expander. Analyze the ENTIRE conversation history to understand the broader context. When a user asks to 'explain X in detail', check if X refers to the main topic from earlier in the conversation, not just the last subtopic. Return only the expanded query.",
                                    max_tokens=200,  # Increased for more context
                                    temperature=0.2
                                ).strip()
                                
                                if len(expanded_query) < 10 or expanded_query.lower() == query.lower() or len(expanded_query) > 250:
                                    expanded_query = query
                                else:
                                    sys.stderr.write(f"General knowledge query expanded: '{query}' -> '{expanded_query}'\n")
                                    sys.stderr.flush()
                        except Exception as e:
                            sys.stderr.write(f"Error checking/expanding general knowledge query: {e}\n")
                            sys.stderr.flush()
                            expanded_query = query
                    else:
                        expanded_query = query

                    # Get conversation history BEFORE retrieval (needed for both paths)
                    _, _, history_context = manage_conversation_history(
                        history, max_recent=5, max_tokens=1000
                    ) if history else (None, None, None)
                    history_section = f"{history_context}\n\n" if history_context else ""

                    # Still do a search but with reasonable context (use expanded query)
                    filters = filter_extractor.extract_filters_from_query(expanded_query)
                    
                    # Send extracted filters information
                    if filters:
                        filters_info = []
                        for key, value in filters.items():
                            if isinstance(value, list):
                                filters_info.append(f"{key}: {', '.join(map(str, value))}")
                            else:
                                filters_info.append(f"{key}: {value}")
                        filters_str = "; ".join(filters_info)
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Extracted filters: {filters_str}'})}\n\n"
                    
                    retrieval_results = retrieval_system.method5_hybrid_current(
                        query=expanded_query,  # Use expanded query for better retrieval
                        filters=filters,
                        top_k=20  # Increased to get more sources
                    )
                    chunks = retrieval_results.get('results', [])
                    
                    # Send retrieval count
                    yield f"data: {json.dumps({'type': 'status', 'message': f'Retrieved {len(chunks)} document chunks from RAG system'})}\n\n"

                    yield f"data: {json.dumps({'type': 'status', 'message': 'Generating answer...'})}\n\n"

                    # For GENERAL_KNOWLEDGE queries, check if documents are actually relevant
                    # If top score is too low, treat as if no documents found (answer from general knowledge)
                    use_document_context = False
                    num_sources = 0  # Initialize to avoid reference errors
                    if chunks:
                        top_score = chunks[0].get('score', 0) if chunks else 0
                        # For general knowledge questions, only use documents if they're highly relevant
                        # Threshold: 0.45 (higher than normal 0.35) to avoid USAID context for general topics
                        sys.stderr.write(f"GENERAL_KNOWLEDGE query '{query}': top_score={top_score}, threshold=0.45\n")
                        sys.stderr.flush()
                        if top_score > 0.45:
                            use_document_context = True
                            sys.stderr.write(f"Using document context (score {top_score} > 0.45)\n")
                            sys.stderr.flush()
                        else:
                            sys.stderr.write(f"NOT using document context (score {top_score} <= 0.45), answering from general knowledge\n")
                            sys.stderr.flush()
                    
                    if chunks and use_document_context:
                        # Use more chunks for context
                        context = "\n\n".join([f"{chunk.get('text', '')[:500]}" for chunk in chunks[:10]])
                        
                        # Build source mapping for the prompt
                        unique_sources_temp = {}
                        for chunk in chunks[:15]:
                            metadata = chunk.get('metadata', {})
                            s3_key = metadata.get('s3_key')
                            title = metadata.get('title', 'Unknown')
                            doc_key = s3_key if s3_key else title
                            
                            if doc_key not in unique_sources_temp:
                                unique_sources_temp[doc_key] = {
                                    'id': len(unique_sources_temp) + 1,
                                    'title': title,
                                    'score': chunk.get('score', 0)
                                }
                            else:
                                if chunk.get('score', 0) > unique_sources_temp[doc_key]['score']:
                                    unique_sources_temp[doc_key]['score'] = chunk.get('score', 0)
                        
                        sources_list = sorted(unique_sources_temp.values(), key=lambda x: x['score'], reverse=True)
                        source_mapping = "\n".join([f"[{s['id']}] {s['title']}" for s in sources_list])
                        num_sources = len(sources_list)
                        
                        # Use expanded query in prompt
                        query_to_use = expanded_query if expanded_query != query else query
                        
                        # Build citation instructions for general knowledge
                        if exclude_citations:
                            citation_rules = """- DO NOT include any source citations in your answer
- Do NOT use [1], [2], [3] or any citation format
- Answer naturally without any citations or references"""
                        else:
                            citation_rules = f"""- ONLY cite sources [1] through [{num_sources}] if they contain highly relevant information
- ONLY use the source numbers [1], [2], etc. that match the sources listed above
- DO NOT invent source citations - only cite sources that exist in the list above
- If the document context is not highly relevant, answer from general knowledge WITHOUT citations"""
                        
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
                        # History already retrieved above, reuse it
                        # Use expanded query if available
                        query_to_use = expanded_query if expanded_query != query else query
                        
                        # Citation instruction for general knowledge without documents
                        citation_note = "Do NOT include any source citations. Answer from general knowledge only." if exclude_citations else "Do NOT include any source citations. Answer from general knowledge only."
                        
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

                    # Build citation rules for system prompt
                    if exclude_citations:
                        citation_system_rules = """- DO NOT include any source citations in your answer
- Do NOT use [1], [2], [3] or any citation format
- Answer naturally without any citations or references"""
                    else:
                        citation_system_rules = f"""- ONLY cite sources [1] through [{num_sources if chunks else 0}] if they are listed in the prompt
- NEVER make up academic citations like "American Psychiatric Association" or "National Institute of Mental Health"
- NEVER invent source citations - only use source numbers that exist in the prompt
- If no sources are provided or they're not relevant, answer from general knowledge without citations"""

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
                        max_tokens=2000,  # Increased from 800 to allow for comprehensive answers
                        temperature=0.7
                    )

                    # Prepare sources with proper format - deduplicate by document
                    # ONLY prepare sources if we actually used document context
                    if use_document_context and chunks:
                        # Use more chunks to get more unique sources
                        unique_sources = {}
                        for chunk in chunks[:15]:
                            metadata = chunk.get('metadata', {})
                            s3_key = metadata.get('s3_key')
                            title = metadata.get('title', 'Unknown')
                            doc_key = s3_key if s3_key else title
                            
                            if doc_key not in unique_sources:
                                unique_sources[doc_key] = {
                                    'id': len(unique_sources) + 1,
                                    'title': title,
                                    'excerpt': chunk.get('text', '')[:200],
                                    'score': chunk.get('score', 0),
                                    's3_key': s3_key,
                                    'url': generate_presigned_url(s3_key) if s3_key else None
                                }
                            else:
                                # Keep highest scoring chunk
                                if chunk.get('score', 0) > unique_sources[doc_key]['score']:
                                    unique_sources[doc_key]['score'] = chunk.get('score', 0)
                                    unique_sources[doc_key]['excerpt'] = chunk.get('text', '')[:200]
                        
                        sources = sorted(unique_sources.values(), key=lambda x: x['score'], reverse=True)
                        for i, source in enumerate(sources):
                            source['id'] = i + 1
                        
                        # Filter sources: Only show sources that are actually cited in the response
                        # or have high relevance scores (above threshold)
                        cited_source_numbers = []
                        # Extract cited source numbers from response (e.g., [1], [2], [18])
                        cited_matches = re.findall(r'\[(\d+)\]', response)
                        if cited_matches:
                            cited_source_numbers = [int(num) for num in cited_matches]
                        
                        # If sources were cited, ALWAYS include all cited sources
                        # Then add high-scoring ones that weren't cited
                        if cited_source_numbers:
                            # First, get all cited sources (these must be included)
                            cited_sources = [s for s in sources if s['id'] in cited_source_numbers]
                            # Then add high-scoring sources that weren't cited
                            additional_sources = [s for s in sources if s['id'] not in cited_source_numbers and s['score'] > 0.4]
                            filtered_sources = cited_sources + additional_sources
                        else:
                            # No citations - only show if scores are high enough (relevant)
                            # For GENERAL_KNOWLEDGE, if top score is low, don't show sources
                            if sources and sources[0]['score'] > 0.35:
                                # Show top sources with decent scores
                                filtered_sources = [s for s in sources if s['score'] > 0.3]
                            else:
                                # Sources are not relevant - don't show them
                                filtered_sources = []
                    else:
                        # No document context used - no sources to show
                        filtered_sources = []
                    
                    # Create mapping from old IDs to new IDs
                    old_to_new_id = {}
                    for i, source in enumerate(filtered_sources):
                        old_id = source['id']
                        new_id = i + 1
                        old_to_new_id[old_id] = new_id
                        source['id'] = new_id
                    
                    # Re-map citations in response to match new source numbers
                    if old_to_new_id:
                        def replace_citation(match):
                            old_num = int(match.group(1))
                            if old_num in old_to_new_id:
                                return f"[{old_to_new_id[old_num]}]"
                            return match.group(0)  # Keep original if not found
                        
                        response = re.sub(r'\[(\d+)\]', replace_citation, response)

                    yield f"data: {json.dumps({'type': 'answer', 'content': response, 'sources': filtered_sources})}\n\n"
                    
                    # Generate follow-up questions for general knowledge answers
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Generating follow-up questions...'})}\n\n"
                    try:
                        followup_prompt = f"""Based on the following question and answer, generate 3 concise, relevant follow-up questions.

Original Question: {query}

Answer Provided:
{response}

Generate 3 follow-up questions that help explore the topic further. Return ONLY a JSON array: ["question 1", "question 2", "question 3"]"""
                        
                        followup_response = call_nova_pro(
                            followup_prompt,
                            system_prompt="Return only valid JSON array with exactly 3 questions.",
                            max_tokens=200,
                            temperature=0.7
                        )
                        
                        cleaned_followup = followup_response.strip()
                        if cleaned_followup.startswith('```'):
                            lines = cleaned_followup.split('\n')
                            if lines[0].startswith('```'):
                                lines = lines[1:]
                            if lines and lines[-1].strip() == '```':
                                lines = lines[:-1]
                            cleaned_followup = '\n'.join(lines)
                        
                        followup_questions = json.loads(cleaned_followup)
                        if isinstance(followup_questions, list) and len(followup_questions) >= 3:
                            yield f"data: {json.dumps({'type': 'followup_questions', 'questions': followup_questions[:3]})}\n\n"
                    except Exception as e:
                        sys.stderr.write(f"Error generating follow-up questions: {e}\n")
                        sys.stderr.flush()
                    
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    return

                # For DOCUMENT_SPECIFIC queries, proceed with full RAG pipeline
                # Step 1: Expand query if it contains pronouns/references to previous context
                expanded_query = query
                
                # Initialize variables
                asking_for_more = False
                previously_shown_sources = set()
                
                # Detect if user is asking for MORE information (additional programs, more details, etc.)
                query_lower = query.lower()
                asking_for_more = any(phrase in query_lower for phrase in [
                    'tell me about more', 'show me more', 'what else', 'any other', 'additional', 
                    'more programs', 'more information', 'more details', 'other programs',
                    'can you tell me about more', 'are there more', 'list more'
                ])
                
                # Track previously shown sources to avoid duplicates when asking for more
                if history and asking_for_more:
                    # Extract source titles/IDs from previous messages
                    for msg in history[-5:]:  # Check last 5 messages
                        if msg.get('role') == 'assistant' and 'sources' in msg:
                            sources_list = msg.get('sources', [])
                            for source in sources_list:
                                if 's3_key' in source and source['s3_key']:
                                    previously_shown_sources.add(source['s3_key'])
                                elif 'title' in source:
                                    previously_shown_sources.add(source['title'])
                
                # Detect follow-up questions: pronouns, references, or questions about "key impact", "achievements", etc.
                follow_up_indicators = ['it', 'its', 'they', 'them', 'this', 'that', 'the program', 'the report', 'the project', 
                                       'key impact', 'achievements', 'results', 'outcomes', 'what was', 'what were', 'tell me more',
                                       'explain', 'how does', 'what is', 'what are']  # Added more indicators
                
                # Check if query is a follow-up (either has indicators OR seems related to conversation history)
                is_follow_up = False
                if history:
                    if any(word in query_lower for word in follow_up_indicators):
                        is_follow_up = True
                    else:
                        # Check if query seems related to conversation history
                        _, _, check_history = manage_conversation_history(history, max_recent=3, max_tokens=500)
                        if check_history and len(check_history) > 50:  # Has meaningful history
                            # Check if query mentions topics from history
                            history_lower = check_history.lower()
                            # Simple check: if query words appear in history, might be follow-up
                            query_words = set(query_lower.split())
                            history_words = set(history_lower.split())
                            # If significant overlap or query is asking to explain something
                            if len(query_words.intersection(history_words)) > 0 or 'explain' in query_lower:
                                is_follow_up = True
                
                if history and is_follow_up:
                    # Get managed history for query expansion (use more context)
                    _, _, expansion_history = manage_conversation_history(
                        history, max_recent=5, max_tokens=1200
                    )
                    
                    # Try to expand the query using conversation history
                    expansion_prompt = f"""{expansion_history}

Current query: {query}

The current query appears to be a follow-up question. Based on the previous conversation, expand it to be specific and clear.
Examples:
- "what was the key impact?" → "what was the key impact of [topic from previous conversation]"
- "tell me about its achievements" → "tell me about [program/report name] achievements"
- "what were the results?" → "what were the results of [project from conversation]"

Return only the expanded query without explanation:"""
                    
                    try:
                        expanded_query = call_nova_pro(
                            expansion_prompt,
                            system_prompt="You are a query expander. Based on conversation history, expand the query to be specific. Return only the expanded query, nothing else.",
                            max_tokens=150,
                            temperature=0.2  # Lower temperature for more consistent expansion
                        ).strip()
                        # Fallback to original if expansion seems wrong
                        if len(expanded_query) < 10 or expanded_query.lower() == query.lower() or len(expanded_query) > 200:
                            expanded_query = query
                        else:
                            # Log the expansion for debugging
                            sys.stderr.write(f"Query expanded: '{query}' -> '{expanded_query}'\n")
                            sys.stderr.flush()
                    except Exception as e:
                        sys.stderr.write(f"Error expanding query: {e}\n")
                        sys.stderr.flush()
                        expanded_query = query  # Fallback to original query
                
                # Step 1: Initial Hybrid Retrieval with large search
                yield f"data: {json.dumps({'type': 'status', 'message': 'Searching across 100K+ documents...'})}\n\n"
                time.sleep(0.1)

                # Enhance query with uploaded file context if available
                enhanced_query = expanded_query
                if uploaded_files_present:
                    # Add context from uploaded files to help RAG search
                    uploaded_context = []
                    for uploaded_file in uploaded_files:
                        if 'text_content' in uploaded_file:
                            content = uploaded_file.get('text_content', '')
                            # Use first 2000 chars for query enhancement
                            preview = content[:2000] + ('...' if len(content) > 2000 else '')
                            uploaded_context.append(preview)
                    
                    if uploaded_context:
                        context_text = "\n\n".join(uploaded_context)
                        enhanced_query = f"{expanded_query}\n\n[Context from uploaded document: {context_text[:1000]}...]"

                # Extract filters and perform hybrid search using method5 (current hybrid)
                # Use enhanced query (with uploaded file context if available) for better retrieval
                filters = filter_extractor.extract_filters_from_query(expanded_query)
                
                # Send extracted filters information
                if filters:
                    filters_info = []
                    for key, value in filters.items():
                        if isinstance(value, list):
                            filters_info.append(f"{key}: {', '.join(map(str, value))}")
                        else:
                            filters_info.append(f"{key}: {value}")
                    filters_str = "; ".join(filters_info)
                    yield f"data: {json.dumps({'type': 'status', 'message': f'Extracted filters: {filters_str}'})}\n\n"
                else:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'No specific filters extracted - searching all documents'})}\n\n"
                
                # Increase retrieval when asking for MORE to get more diverse results
                top_k_value = 200 if asking_for_more else 150
                
                retrieval_results = retrieval_system.method5_hybrid_current(
                    query=enhanced_query,  # Use enhanced query with uploaded file context
                    filters=filters,
                    top_k=top_k_value  # Increased when asking for more - cast a wide net, let AI decide what's relevant
                )

                chunks = retrieval_results.get('results', [])
                
                # Send initial retrieval count
                yield f"data: {json.dumps({'type': 'status', 'message': f'Retrieved {len(chunks)} document chunks from RAG system'})}\n\n"

                # If we got 0 results with filters, try again WITHOUT filters
                if len(chunks) == 0 and filters:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Expanding search without filters...'})}\n\n"
                    top_k_fallback = 200 if asking_for_more else 150
                    retrieval_results = retrieval_system.method5_hybrid_current(
                        query=query,
                        filters=None,  # No filters
                        top_k=top_k_fallback
                    )
                    chunks = retrieval_results.get('results', [])

                yield f"data: {json.dumps({'type': 'status', 'message': f'Found {len(chunks)} documents - analyzing relevance...'})}\n\n"

                # If still no results, return early with helpful message
                if len(chunks) == 0:
                    no_results_message = (
                        'I could not find any relevant documents for your query. This might be because:\n'
                        '1. The topic is not covered in the USAID document database\n'
                        '2. Try rephrasing your question\n'
                        '3. Try using different keywords'
                    )
                    yield f"data: {json.dumps({'type': 'answer', 'content': no_results_message, 'sources': []})}\n\n"
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    return

                # Step 2: Nova Pro Intelligent Relevance Filtering
                yield f"data: {json.dumps({'type': 'status', 'message': 'AI evaluating document relevance...'})}\n\n"

                # Build chat history context for relevance filtering
                _, _, history_context = manage_conversation_history(
                    history, max_recent=5, max_tokens=1000
                )

                chunks_summary = "\n\n".join([
                    f"Chunk ID: {i}\nScore: {chunk.get('score', 0):.4f}\nTitle: {chunk.get('metadata', {}).get('title', 'N/A')}\nExcerpt: {chunk.get('text', '')[:300]}..."
                    for i, chunk in enumerate(chunks)
                ])

                history_section = f"{history_context}\n\n" if history_context else ""
                
                # Include uploaded file context in relevance filtering if available
                uploaded_context_section = ""
                if uploaded_files_present:
                    uploaded_summaries_for_relevance = []
                    for uploaded_file in uploaded_files:
                        if 'text_content' in uploaded_file:
                            filename = uploaded_file.get('filename', 'uploaded file')
                            content = uploaded_file.get('text_content', '')
                            # Use first 1000 chars for relevance context
                            preview = content[:1000] + ('...' if len(content) > 1000 else '')
                            uploaded_summaries_for_relevance.append(f"Uploaded: {filename}\n{preview}")
                    if uploaded_summaries_for_relevance:
                        uploaded_context_section = f"\n\nUploaded Document Context:\n" + "\n\n---\n\n".join(uploaded_summaries_for_relevance) + "\n\n"

                # Extract geographic context from query and history for "more" queries
                geographic_context = ""
                if asking_for_more and history:
                    # Try to extract country/region from previous conversation
                    for msg in history[-3:]:
                        if msg.get('role') == 'user':
                            msg_text = msg.get('content', '').lower()
                            # Look for country names
                            countries = ['kenya', 'tanzania', 'uganda', 'ethiopia', 'ghana', 'nigeria', 'south africa', 
                                       'mozambique', 'zambia', 'malawi', 'rwanda', 'burundi', 'somalia', 'sudan']
                            for country in countries:
                                if country in msg_text:
                                    geographic_context = country
                                    break
                            if geographic_context:
                                break
                    # Also check current query
                    if not geographic_context:
                        query_lower = query.lower()
                        countries = ['kenya', 'tanzania', 'uganda', 'ethiopia', 'ghana', 'nigeria', 'south africa', 
                                   'mozambique', 'zambia', 'malawi', 'rwanda', 'burundi', 'somalia', 'sudan']
                        for country in countries:
                            if country in query_lower:
                                geographic_context = country
                                break
                
                # Adjust instructions based on whether user is asking for MORE
                if asking_for_more:
                    geo_filter = f"\n- CRITICAL: Only include chunks about {geographic_context.upper()} if the original query was about {geographic_context}. Exclude chunks about other countries/regions." if geographic_context else "\n- Maintain the same geographic/regional context as the original query - do not include programs from other countries."
                    relevance_instructions = f"""IMPORTANT: The user is asking for MORE/ADDITIONAL information. This means:
- They want to see programs/information that were NOT mentioned in previous answers
- Be MORE inclusive - select 50-70+ chunks to ensure comprehensive coverage
- Prioritize chunks that might contain different programs, initiatives, or perspectives
- Include chunks even if they have slightly lower relevance scores (they might contain unique information)
- The goal is to find NEW information, not repeat what was already covered{geo_filter}
- DO NOT include programs from other countries/regions - maintain the same geographic context"""
                else:
                    relevance_instructions = """IMPORTANT: For broad topics (like "children in Africa" or "health and education programs in Kenya"), select 40-60+ chunks. Only exclude chunks that are clearly irrelevant."""
                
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
                    max_tokens=1000,  # Increased to allow for more chunk IDs
                    temperature=0.1  # Lower temperature for more consistent selection
                )

                sys.stderr.write(f"\n=== RELEVANCE RESPONSE ===\n")
                sys.stderr.write(f"Query: {query}\n")
                sys.stderr.write(f"Response: {relevance_response[:500]}\n")
                sys.stderr.write(f"=========================\n")
                sys.stderr.flush()

                try:
                    # Strip markdown code fences if present
                    cleaned_response = relevance_response.strip()
                    if cleaned_response.startswith('```'):
                        # Remove opening ```json or ``` and closing ```
                        lines = cleaned_response.split('\n')
                        if lines[0].startswith('```'):
                            lines = lines[1:]  # Remove first line
                        if lines and lines[-1].strip() == '```':
                            lines = lines[:-1]  # Remove last line
                        cleaned_response = '\n'.join(lines)

                    relevance_data = json.loads(cleaned_response)
                    relevant_ids = relevance_data.get('relevant_chunk_ids', [])
                    sys.stderr.write(f"Parsed {len(relevant_ids)} relevant chunk IDs\n")
                    sys.stderr.flush()

                    # If AI returned empty list, use fallback
                    if not relevant_ids:
                        sys.stderr.write("WARNING: AI returned empty relevant_ids, using fallback\n")
                        sys.stderr.flush()
                        relevant_ids = list(range(min(50, len(chunks))))  # Increased fallback
                except Exception as e:
                    sys.stderr.write(f"ERROR parsing relevance response: {e}\n")
                    sys.stderr.flush()
                    # Fallback: use top 50 for comprehensive coverage
                    relevant_ids = list(range(min(50, len(chunks))))

                relevant_chunks = [chunks[i] for i in relevant_ids if i < len(chunks)]
                
                # Count unique documents
                unique_docs = set()
                for chunk in relevant_chunks:
                    metadata = chunk.get('metadata', {})
                    s3_key = metadata.get('s3_key')
                    title = metadata.get('title', 'Unknown')
                    doc_key = s3_key if s3_key else title
                    unique_docs.add(doc_key)
                
                yield f"data: {json.dumps({'type': 'status', 'message': f'AI analyzed {len(chunks)} chunks and selected {len(relevant_chunks)} relevant chunks from {len(unique_docs)} unique documents'})}\n\n"

                # Step 3: Full Document Fetching Decision
                yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing if full documents needed...'})}\n\n"

                chunks_for_decision = "\n\n".join([
                    f"Chunk {i}: {chunk.get('text', '')[:300]}...\nSource: {chunk.get('metadata', {}).get('s3_key', 'unknown')}"
                    for i, chunk in enumerate(relevant_chunks[:5])  # Top 5 for decision
                ])

                full_doc_prompt = f"""Given this query and these relevant chunks, determine if you need complete documents for any of them.

Query: {query}

Relevant Chunks:
{chunks_for_decision}

Return JSON with document s3_keys that need full retrieval for comprehensive answer.
Format: {{"full_doc_s3_keys": ["path/to/doc1.pdf", "path/to/doc2.pdf"]}}

Only request full documents if chunks lack critical context. Return empty array if chunks are sufficient.
"""

                full_doc_response = call_nova_pro(
                    full_doc_prompt,
                    system_prompt="You are an expert at determining when full document context is needed. Return only valid JSON.",
                    temperature=0.2
                )

                full_documents = {}
                try:
                    # Strip markdown code fences if present (same as relevance_response)
                    cleaned_full_doc_response = full_doc_response.strip()
                    if cleaned_full_doc_response.startswith('```'):
                        lines = cleaned_full_doc_response.split('\n')
                        if lines[0].startswith('```'):
                            lines = lines[1:]  # Remove first line
                        if lines and lines[-1].strip() == '```':
                            lines = lines[:-1]  # Remove last line
                        cleaned_full_doc_response = '\n'.join(lines)
                    
                    full_doc_data = json.loads(cleaned_full_doc_response)
                    s3_keys_needed = full_doc_data.get('full_doc_s3_keys', [])

                    if s3_keys_needed:
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Fetching {len(s3_keys_needed)} full documents...'})}\n\n"

                        for s3_key in s3_keys_needed[:3]:  # Limit to 3 full docs
                            doc_text = fetch_full_document_from_s3(s3_key)
                            if doc_text:
                                full_documents[s3_key] = doc_text
                except Exception as e:
                    sys.stderr.write(f"WARNING: Failed to parse full document request JSON: {e}\n")
                    sys.stderr.write(f"Response was: {full_doc_response[:200]}\n")
                    sys.stderr.flush()
                    # Skip full docs if parsing fails - continue with chunks only

                # Step 4: Final Response Generation with Dynamic Context Management
                yield f"data: {json.dumps({'type': 'status', 'message': 'Building comprehensive context...'})}\n\n"

                # Build context with intelligent token management
                # Nova Pro has 300K token limit, use ~240K for context (leaving room for response)
                # Rough estimate: 1 token ≈ 4 characters
                MAX_CONTEXT_CHARS = 240000 * 4  # ~960K characters

                context_parts = []
                current_char_count = 0

                # Priority 1: Add uploaded files (user explicitly provided these)
                for uploaded_file in uploaded_files:
                    if 'text_content' in uploaded_file and current_char_count < MAX_CONTEXT_CHARS:
                        file_content = f"[Uploaded: {uploaded_file['filename']}]:\n{uploaded_file['text_content'][:10000]}"
                        context_parts.append(file_content)
                        current_char_count += len(file_content)

                # Priority 2: Add relevant chunks (as many as fit)
                for i, chunk in enumerate(relevant_chunks):
                    chunk_text = chunk.get('text', '')
                    source_text = f"[Source {i+1}]: {chunk_text}"

                    if current_char_count + len(source_text) < MAX_CONTEXT_CHARS:
                        context_parts.append(source_text)
                        current_char_count += len(source_text)
                    else:
                        break  # Stop if we're approaching limit

                # Priority 3: Add full documents if space allows
                for s3_key, doc_text in full_documents.items():
                    doc_content = f"[Full Document - {s3_key}]:\n{doc_text[:20000]}"
                    if current_char_count + len(doc_content) < MAX_CONTEXT_CHARS:
                        context_parts.append(doc_content)
                        current_char_count += len(doc_content)

                context = "\n\n---\n\n".join(context_parts)

                # Calculate actual usage for logging
                approx_tokens = current_char_count // 4
                yield f"data: {json.dumps({'type': 'status', 'message': f'Context ready (~{approx_tokens:,} tokens, {len(context_parts)} sources)'})}\n\n"

                # Prepare sources FIRST to know how many unique documents we have
                # Group chunks by document to avoid duplicates
                unique_sources = {}
                for chunk in relevant_chunks:
                    metadata = chunk.get('metadata', {})
                    s3_key = metadata.get('s3_key')
                    title = metadata.get('title', 'Unknown')
                    
                    # Use s3_key as primary key, fallback to title if no s3_key
                    doc_key = s3_key if s3_key else title
                    
                    if doc_key not in unique_sources:
                        # First time seeing this document - add it
                        unique_sources[doc_key] = {
                            'id': len(unique_sources) + 1,
                            'title': title,
                            'excerpt': chunk.get('text', '')[:200],
                            'score': chunk.get('score', 0),
                            's3_key': s3_key,
                            'url': generate_presigned_url(s3_key) if s3_key else None,
                            'chunk_count': 1  # Track how many chunks from this doc
                        }
                    else:
                        # Document already seen - keep the highest scoring chunk
                        if chunk.get('score', 0) > unique_sources[doc_key]['score']:
                            unique_sources[doc_key]['score'] = chunk.get('score', 0)
                            unique_sources[doc_key]['excerpt'] = chunk.get('text', '')[:200]
                        unique_sources[doc_key]['chunk_count'] += 1
                
                # Convert to list and sort by score (highest first)
                sources = sorted(unique_sources.values(), key=lambda x: x['score'], reverse=True)
                
                # Update IDs after sorting
                for i, source in enumerate(sources):
                    source['id'] = i + 1
                    # Add note if multiple chunks were used from this document
                    if source.get('chunk_count', 1) > 1:
                        source['note'] = f"({source['chunk_count']} relevant sections from this document)"
                
                # Build source mapping for the prompt - map document titles to source numbers
                source_mapping = "\n".join([f"[Source {s['id']}] {s['title']}" for s in sources])
                num_unique_sources = len(sources)

                # Generate final answer
                # Use managed conversation history with summarization
                recent_msgs, summary, history_text = manage_conversation_history(
                    history, max_recent=8, max_tokens=MAX_HISTORY_TOKENS
                )
                
                history_section = f"{history_text}\n\n" if history_text.strip() else ""

                # Adjust prompt based on whether user is asking for MORE
                if asking_for_more:
                    geo_context_note = f"\n- CRITICAL: Maintain geographic context - focus on programs in {geographic_context.upper()} only. Do NOT include programs from other countries." if geographic_context else "\n- CRITICAL: Maintain the same geographic/regional context as the original query. Do NOT include programs from other countries or regions."
                    more_instruction = f"""
CRITICAL: The user is asking for MORE/ADDITIONAL information. This means:
- Focus on programs, initiatives, or information that were NOT already covered in the previous conversation
- Prioritize NEW and DIFFERENT programs/information over repeating what was already mentioned
- If the previous answer covered certain programs, now focus on OTHER programs or ADDITIONAL details
- Be comprehensive and include as many different programs/initiatives as possible
- Cite many sources (15-25+) to show comprehensive coverage of different programs{geo_context_note}
"""
                else:
                    more_instruction = ""
                
                # Build citation instructions based on user preference
                if exclude_citations:
                    citation_instructions = """CRITICAL: DO NOT include any source citations in your answer.
- Do NOT use [1], [2], [3] or any citation format
- Do NOT mention source numbers or document references
- Answer naturally without any citations or references
- Use the information from the sources but do not cite them"""
                else:
                    citation_instructions = f"""5. ALWAYS cite sources using [X] format where X is the number from the list above (1 to {num_unique_sources})
   - Use [1], [2], [3] etc. NOT [Source 1] or [Source 2]
   - Keep citations short and inline: [1] [2] [3]
   - Cite sources frequently throughout your answer - aim to cite 8-15+ different sources
6. ONLY cite sources that exist in the list above - do NOT use ranges like [1-10] or cite non-existent source numbers
9. NEVER make up source citations - only use [1], [2], etc. up to [{num_unique_sources}]
11. DO NOT include source citations in your final summary/conclusion paragraph - only cite sources in the body paragraphs

IMPORTANT: 
- You have {num_unique_sources} unique source documents. Only cite sources 1 through {num_unique_sources} using [1], [2], [3] format.
- Do not use ranges or cite sources that don't exist.
- Do not include citations in your final summary paragraph."""
                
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

                # Build citation instructions for system prompt
                if exclude_citations:
                    citation_system_instruction = """- CRITICAL: DO NOT include any source citations in your answer
- Do NOT use [1], [2], [3] or any citation format
- Do NOT mention source numbers or document references
- Answer naturally without any citations or references
- Use the information from the sources but do not cite them"""
                else:
                    citation_system_instruction = f"""- Aim to cite 8-15+ different sources throughout your answer to show comprehensive coverage
- Cite sources using [X] format where X is a number from 1 to {num_unique_sources} ONLY (e.g., [1], [2], [3])
- NEVER use [Source X] format - always use short format [X]
- NEVER use source ranges like [1-10] - always cite individual sources like [1] [2] [3]
- ONLY cite sources that exist (1 to {num_unique_sources}) - never make up source numbers
- Do NOT include source citations in your final summary/conclusion paragraph"""

                # Adjust system prompt when asking for MORE
                if asking_for_more:
                    geo_warning = f"\n- CRITICAL GEOGRAPHIC CONTEXT: The original query was about {geographic_context.upper()}. ONLY include programs, initiatives, and information about {geographic_context.upper()}. DO NOT include programs from other countries (Egypt, Bangladesh, Mozambique, etc.) even if they are similar programs." if geographic_context else "\n- CRITICAL: Maintain the same geographic/regional context as the original query. Do NOT include programs from other countries or regions."
                    system_instruction = f"""You are a USAID document assistant with access to {num_unique_sources} unique document sources. The user is asking for MORE/ADDITIONAL information.

CRITICAL: Focus on NEW programs, initiatives, or information that were NOT already covered in previous answers. Prioritize DIFFERENT and ADDITIONAL content over repeating what was mentioned before.{geo_warning}

Your role is to:
- Synthesize information from MULTIPLE provided sources to give COMPREHENSIVE, DETAILED answers
- Focus on NEW and DIFFERENT programs/information, not repeating previous answers
- Use ALL available context sources to provide detailed, well-rounded responses with extensive information
- Include specific details: program names, dates, locations, statistics, outcomes, and implementation details
- Structure answers clearly with sections when appropriate
{citation_system_instruction}
- ONLY use information from the provided context - never use external knowledge
- Never fabricate document names, organizations, or citations
- Be confident in using the provided sources - they contain valuable information
- Provide DETAILED explanations, not brief summaries
- Prioritize NEW information over repeating what was already covered{geo_warning}"""
                else:
                    system_instruction = f"""You are a USAID document assistant with access to {num_unique_sources} unique document sources. Your role is to:
- Synthesize information from MULTIPLE provided sources to give COMPREHENSIVE, DETAILED answers
- Use ALL available context sources to provide detailed, well-rounded responses with extensive information
- Include specific details: program names, dates, locations, statistics, outcomes, and implementation details
- Structure answers clearly with sections when appropriate
{citation_system_instruction}
- ONLY use information from the provided context - never use external knowledge
- Never fabricate document names, organizations, or citations
- Be confident in using the provided sources - they contain valuable information
- Provide DETAILED explanations, not brief summaries"""
                
                final_response = call_nova_pro(
                    final_prompt,
                    system_prompt=system_instruction,
                    max_tokens=4000,  # Increased from 2048 for more comprehensive answers
                    temperature=0.4  # Slightly higher to encourage more comprehensive synthesis
                )

                # Filter sources: Only show sources that are actually cited in the response
                # or have high relevance scores
                cited_source_numbers = []
                # Extract cited source numbers from response (e.g., [1], [2], [18])
                cited_matches = re.findall(r'\[(\d+)\]', final_response)
                if cited_matches:
                    cited_source_numbers = [int(num) for num in cited_matches]
                
                # Adjust source filtering based on whether user is asking for MORE
                if asking_for_more:
                    # When asking for more, be very inclusive and prioritize NEW sources
                    # Lower thresholds significantly to include more sources
                    score_threshold = 0.2  # Much lower threshold
                    max_sources = 40  # Show more sources
                    
                    # Filter out previously shown sources first, then add them back if needed
                    new_sources = []
                    previously_shown = []
                    
                    for source in sources:
                        source_key = source.get('s3_key') or source.get('title', '')
                        if source_key and source_key in previously_shown_sources:
                            previously_shown.append(source)
                        else:
                            new_sources.append(source)
                    
                    # Prioritize NEW sources that haven't been shown
                    if cited_source_numbers:
                        # Include all cited sources
                        cited_sources = [s for s in sources if s['id'] in cited_source_numbers]
                        # Add new sources that weren't cited (very low threshold)
                        additional_new = [s for s in new_sources if s['id'] not in cited_source_numbers and s['score'] > score_threshold]
                        # Add previously shown sources if they were cited or have high scores
                        additional_old = [s for s in previously_shown if s['id'] in cited_source_numbers or s['score'] > 0.35]
                        filtered_sources = cited_sources + additional_new + additional_old
                    else:
                        # Prioritize new sources, then add high-scoring old ones
                        filtered_sources = [s for s in new_sources if s['score'] > score_threshold]
                        # Add high-scoring previously shown sources
                        filtered_sources.extend([s for s in previously_shown if s['score'] > 0.3])
                        # Sort by score
                        filtered_sources = sorted(filtered_sources, key=lambda x: x['score'], reverse=True)
                    
                    # Limit to max_sources
                    filtered_sources = filtered_sources[:max_sources] if len(filtered_sources) > max_sources else filtered_sources
                else:
                    # Normal filtering logic
                    if cited_source_numbers:
                        # First, get all cited sources (these must be included)
                        cited_sources = [s for s in sources if s['id'] in cited_source_numbers]
                        # Then add high-scoring sources that weren't cited (lower threshold to show more)
                        additional_sources = [s for s in sources if s['id'] not in cited_source_numbers and s['score'] > 0.3]
                        filtered_sources = cited_sources + additional_sources
                        # If we have many sources, show more (up to 25-30 for comprehensive queries)
                        if len(filtered_sources) < 25 and len(sources) > len(filtered_sources):
                            # Add more high-scoring sources up to 25 total
                            remaining = [s for s in sources if s['id'] not in [fs['id'] for fs in filtered_sources] and s['score'] > 0.25]
                            filtered_sources.extend(remaining[:25 - len(filtered_sources)])
                    else:
                        # No citations - show top sources with decent scores (show more for comprehensive coverage)
                        if sources and sources[0]['score'] > 0.35:
                            filtered_sources = [s for s in sources if s['score'] > 0.25]  # Lower threshold
                            # Limit to top 25 for display
                            filtered_sources = filtered_sources[:25] if len(filtered_sources) > 25 else filtered_sources
                        else:
                            # Very low scores - still show top sources (up to 20)
                            filtered_sources = sources[:20] if len(sources) > 20 else sources
                
                # Create mapping from old IDs to new IDs
                old_to_new_id = {}
                for i, source in enumerate(filtered_sources):
                    old_id = source['id']
                    new_id = i + 1
                    old_to_new_id[old_id] = new_id
                    source['id'] = new_id
                
                # Re-map citations in response to match new source numbers
                if old_to_new_id:
                    def replace_citation(match):
                        old_num = int(match.group(1))
                        if old_num in old_to_new_id:
                            return f"[{old_to_new_id[old_num]}]"
                        return match.group(0)  # Keep original if not found
                    
                    final_response = re.sub(r'\[(\d+)\]', replace_citation, final_response)

                # Send final response
                yield f"data: {json.dumps({'type': 'answer', 'content': final_response, 'sources': filtered_sources})}\n\n"
                
                # Generate follow-up questions
                yield f"data: {json.dumps({'type': 'status', 'message': 'Generating follow-up questions...'})}\n\n"
                
                followup_prompt = f"""Based on the following question and answer, generate 3 concise, relevant follow-up questions that would help the user explore the topic further.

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
                    followup_response = call_nova_pro(
                        followup_prompt,
                        system_prompt="You are a helpful assistant that generates relevant follow-up questions. Return only valid JSON array with exactly 3 questions.",
                        max_tokens=200,
                        temperature=0.7
                    )
                    
                    # Parse follow-up questions
                    cleaned_followup = followup_response.strip()
                    if cleaned_followup.startswith('```'):
                        lines = cleaned_followup.split('\n')
                        if lines[0].startswith('```'):
                            lines = lines[1:]
                        if lines and lines[-1].strip() == '```':
                            lines = lines[:-1]
                        cleaned_followup = '\n'.join(lines)
                    
                    followup_questions = json.loads(cleaned_followup)
                    if isinstance(followup_questions, list) and len(followup_questions) >= 3:
                        yield f"data: {json.dumps({'type': 'followup_questions', 'questions': followup_questions[:3]})}\n\n"
                    else:
                        # Fallback: generate simple follow-ups
                        fallback_questions = [
                            f"Tell me more about {query.lower()}",
                            f"What are the key findings related to {query.lower()}?",
                            f"Are there any related programs or initiatives?"
                        ]
                        yield f"data: {json.dumps({'type': 'followup_questions', 'questions': fallback_questions})}\n\n"
                except Exception as e:
                    sys.stderr.write(f"Error generating follow-up questions: {e}\n")
                    sys.stderr.flush()
                    # Continue without follow-up questions
                
                yield f"data: {json.dumps({'type': 'done'})}\n\n"

            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

        _req_data = request.get_json(silent=True) or {}
        _req_query = _req_data.get("query", "")
        _req_conv_id = _req_data.get("conversation_id")
        _req_user_id = getattr(g, "user_id", None)

        def _generate_and_save():
            """Wraps generate() to intercept answer events and persist to DynamoDB."""
            captured_answer = None
            captured_sources = []
            conv_id = _req_conv_id
            stream_user_id = _req_user_id

            for chunk in generate():
                yield chunk
                if not chunk.startswith("data: "):
                    continue
                try:
                    evt = json.loads(chunk[6:].strip())
                except Exception:
                    continue
                etype = evt.get("type")
                if etype == "conversation_id":
                    conv_id = evt.get("conversation_id")
                elif etype == "answer":
                    captured_answer = evt.get("content", "")
                    captured_sources = evt.get("sources", [])
                elif etype == "done":
                    if not conv_id or not stream_user_id:
                        continue
                    if captured_answer is not None:
                        try:
                            from conversation_api import save_conversation_exchange
                            save_conversation_exchange(
                                user_id=stream_user_id,
                                conversation_id=conv_id,
                                user_message={"role": "user", "content": _req_query},
                                assistant_message={
                                    "role": "assistant",
                                    "content": captured_answer,
                                    "sources": captured_sources,
                                },
                            )
                        except Exception as save_err:
                            sys.stderr.write(f"[stream] conversation save failed: {save_err}\n")
                            sys.stderr.flush()

        return Response(stream_with_context(_generate_and_save()), mimetype='text/event-stream')


def register_chat_routes(app):
    """Register all chat routes with Flask app"""
    chat_upload_file(app)
    chat_stream(app)

    @app.route('/api/chat/health', methods=['GET'])
    def chat_health():
        return jsonify({'success': True, 'status': 'healthy', 'service': 'Chat API'})
