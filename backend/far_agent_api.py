#!/usr/bin/env python3
"""
FAR Compliance Agent API

A comprehensive RAG-powered agent for Federal Acquisition Regulation (FAR) compliance:

Features:
1. Regulatory Q&A - Answer questions about FAR, DFARS, and contract clauses
2. Document Analysis - Analyze uploaded contracts/RFPs for compliance requirements
3. Allowability Determination - Check if costs/activities are allowable
4. Audit Preparation - Generate checklists and gap analysis
5. Compliance Monitoring - Track requirements and highlight obligations
6. Risk Identification - Flag high-risk clauses and provide mitigation guidance

Endpoints:
- POST /api/far/chat/stream - Stream chat responses (SSE)
- POST /api/far/analyze - Analyze uploaded documents
- POST /api/far/checklist - Generate compliance checklists
- POST /api/far/compare - Compare contract versions
- GET  /api/far/health - Health check
"""

import os
import json
import boto3
import time
import re
import sys
import hashlib
from datetime import datetime
from flask import jsonify, request, Response, stream_with_context
from werkzeug.utils import secure_filename
from typing import Dict, List, Optional, Tuple
from dotenv import load_dotenv
import PyPDF2
import docx
import io

load_dotenv()

# Try to import Pinecone and index builder
try:
    from pinecone import Pinecone
    from far_index_builder import FARIndexBuilder, FAR_INDEX_NAME
    PINECONE_AVAILABLE = True
except ImportError:
    PINECONE_AVAILABLE = False
    print("Warning: Pinecone not available for FAR Agent")

# Initialize AWS clients
bedrock_runtime = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'eu-north-1'))

# Model configuration - using EU inference profile for Nova Pro
NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
CLAUDE_MODEL = "anthropic.claude-3-sonnet-20240229-v1:0"

# File handling
ALLOWED_EXTENSIONS = {'pdf', 'docx', 'txt'}
MAX_FILE_SIZE = 25 * 1024 * 1024  # 25MB for contracts

# FAR-specific system prompts
FAR_SYSTEM_PROMPT = """You are an expert FAR (Federal Acquisition Regulation) compliance assistant. Your role is to help government contractors understand and comply with federal acquisition regulations.

Your expertise includes:
- FAR Parts 1-53 and all subparts
- DFARS (Defense Federal Acquisition Regulation Supplement)
- FAR Part 31 Cost Principles (allowable vs unallowable costs)
- FAR Part 52 Contract Clauses and Provisions
- Cost Accounting Standards (CAS)
- DCAA audit requirements
- DCMA contract administration
- CPSR (Contractor Purchasing System Review) requirements
- Small business subcontracting requirements
- Cybersecurity and CMMC requirements

When answering questions:
1. ALWAYS cite specific FAR sections, clauses, or regulations (e.g., "FAR 31.205-6(a)")
2. Be precise about what is allowable vs unallowable
3. Explain the practical implications for contractors
4. Highlight any exceptions or special circumstances
5. Reference related clauses or requirements when relevant
6. Use clear, professional language suitable for compliance officers

IMPORTANT: Only use information from the provided context. If the context doesn't contain relevant information, say so clearly. Do NOT make up FAR citations or regulations."""

DOCUMENT_ANALYSIS_PROMPT = """You are analyzing a government contract or solicitation document for FAR compliance requirements.

Your analysis should identify:
1. **Contract Type** - Fixed-price, cost-reimbursement, T&M, etc.
2. **Key FAR Clauses** - List all FAR/DFARS clauses with their implications
3. **Compliance Obligations** - What the contractor MUST do
4. **Reporting Requirements** - Deliverables, reports, certifications
5. **Cost/Pricing Requirements** - Any cost principles or pricing requirements
6. **Small Business Requirements** - Subcontracting goals, limitations
7. **Cybersecurity Requirements** - DFARS 252.204-7012, CMMC, etc.
8. **Key Personnel Requirements** - Any key personnel clauses
9. **Risk Areas** - High-risk clauses or unusual requirements
10. **Deadlines** - Important dates and milestones

Format your response with clear headers and bullet points. Be specific about clause numbers and their requirements."""

ALLOWABILITY_PROMPT = """You are determining the allowability of costs under FAR Part 31 Cost Principles.

For each cost item:
1. Identify the applicable FAR section (e.g., FAR 31.205-X)
2. State whether the cost is:
   - ALLOWABLE - fully allowable as a direct or indirect cost
   - UNALLOWABLE - expressly unallowable
   - CONDITIONALLY ALLOWABLE - allowable under specific conditions
   - REQUIRES ANALYSIS - needs more information to determine
3. Explain the specific FAR citation and reasoning
4. Note any documentation requirements
5. Highlight any common audit findings related to this cost type

Be conservative - when in doubt, err on the side of caution and recommend further review."""

CHECKLIST_PROMPT = """You are generating a compliance checklist for government contractor audit preparation.

Create a comprehensive checklist that includes:
1. **Documentation Requirements** - What records must be maintained
2. **Policy Requirements** - Required policies and procedures
3. **System Requirements** - Accounting, purchasing, estimating systems
4. **Training Requirements** - Required certifications and training
5. **Reporting Deadlines** - Key compliance dates
6. **Evidence Collection** - What auditors will want to see

For each item:
- Provide the specific FAR/DFARS reference
- Explain what is required
- Note common deficiencies
- Suggest best practices

Format as a structured checklist with checkboxes (using [ ])."""


class FARComplianceAgent:
    """FAR Compliance Agent with RAG-powered responses"""
    
    def __init__(self):
        self.index_builder = None
        if PINECONE_AVAILABLE:
            try:
                self.index_builder = FARIndexBuilder()
                self.index_builder.connect_to_index(FAR_INDEX_NAME)
                print("✓ FAR Agent connected to Pinecone index")
            except Exception as e:
                print(f"Warning: Could not connect to FAR index: {e}")
    
    def search_far_knowledge(self, query: str, top_k: int = 20, 
                             filters: Dict = None) -> List[Dict]:
        """Search FAR knowledge base"""
        if not self.index_builder:
            return []
        
        try:
            results = self.index_builder.search(query, top_k=top_k, filters=filters)
            return results
        except Exception as e:
            print(f"FAR search error: {e}")
            return []
    
    def call_nova_pro(self, prompt: str, system_prompt: str = None,
                      max_tokens: int = 4096, temperature: float = 0.3) -> str:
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
            return response['output']['message']['content'][0]['text']
        except Exception as e:
            print(f"Error calling Nova Pro: {e}")
            raise
    
    def extract_text_from_file(self, file_obj, filename: str) -> Tuple[str, int]:
        """Extract text from uploaded file"""
        ext = filename.rsplit('.', 1)[1].lower()
        
        try:
            if ext == 'txt':
                text = file_obj.read().decode('utf-8')
                num_pages = max(1, len(text) // 3000)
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
                text = "\n".join([p.text for p in doc.paragraphs])
                num_pages = max(1, len(text) // 3000)
                return text, num_pages
                
        except Exception as e:
            raise Exception(f"Error extracting text: {str(e)}")
        
        return "", 0
    
    def classify_query(self, query: str) -> Tuple[str, Optional[str], Optional[str]]:
        """
        Classify the type of FAR query and extract any specific part/section reference.
        
        Returns:
            Tuple of (query_type, part_filter, section_filter)
            part_filter is like "Part 1", "Part 31", etc. or None
            section_filter is like "2.201", "31.205-6", etc. or None
        """
        query_lower = query.lower()
        
        part_filter = None
        section_filter = None
        
        # Extract specific FAR Part reference (e.g., "part 1", "part 31", "far part 52")
        part_match = re.search(r'(?:far\s+)?part\s+(\d+)', query_lower)
        if part_match:
            part_num = part_match.group(1)
            part_filter = f"Part {part_num}"
        
        # Check for section references like "31.205-6", "52.212-4", "2.201"
        # Match patterns: X.XXX, X.XXX-X, XX.XXX, XX.XXX-XX
        section_match = re.search(r'(\d{1,2})\.(\d{1,3})(?:-(\d+))?', query_lower)
        if section_match:
            part_num = section_match.group(1)
            subpart = section_match.group(2)
            subsection = section_match.group(3)
            
            # Build section filter
            if subsection:
                section_filter = f"{part_num}.{subpart}-{subsection}"
            else:
                section_filter = f"{part_num}.{subpart}"
            
            # Also set part filter if not already set
            if not part_filter:
                part_filter = f"Part {part_num}"
            
            print(f"   📍 Detected section reference: {section_filter} (Part {part_num})")
        
        # Allowability questions
        if any(term in query_lower for term in ['allowable', 'unallowable', 'can i charge', 'is it allowable', 'cost principle']):
            return 'allowability', part_filter or 'Part 31', section_filter
        
        # Audit/compliance questions
        if any(term in query_lower for term in ['audit', 'dcaa', 'dcma', 'cpsr', 'checklist', 'prepare for']):
            return 'audit', part_filter, section_filter
        
        # Clause interpretation
        if any(term in query_lower for term in ['clause', 'far 52', 'dfars 252', 'provision']):
            return 'clause', part_filter or 'Part 52', section_filter
        
        # Cost accounting
        if any(term in query_lower for term in ['cas', 'cost accounting', 'indirect', 'direct cost', 'overhead', 'g&a']):
            return 'cost_accounting', part_filter, section_filter
        
        # General FAR question
        return 'general', part_filter, section_filter
    
    def build_context_from_results(self, results: List[Dict]) -> str:
        """Build context string from search results"""
        if not results:
            return ""
        
        context_parts = []
        for i, r in enumerate(results, 1):
            metadata = r.get('metadata', {})
            part = metadata.get('part', 'Unknown')
            section = metadata.get('section', '')
            title = metadata.get('title', '')
            text = metadata.get('text', '')
            
            section_ref = f"{part}"
            if section:
                section_ref += f" Section {section}"
            
            context_parts.append(f"""[Source {i}: {section_ref} - {title}]
{text}
""")
        
        return "\n---\n".join(context_parts)
    
    def answer_far_question(self, query: str, history: List[Dict] = None,
                            uploaded_content: str = None) -> Dict:
        """Answer a FAR compliance question using RAG"""
        
        # Classify query type and extract part/section filters
        query_type, part_filter, section_filter = self.classify_query(query)
        
        # Search FAR knowledge base
        # Build search query - include context from history if relevant
        search_query = query
        if history and len(history) > 0:
            recent_context = " ".join([
                msg.get('content', '')[:200] 
                for msg in history[-3:] 
                if msg.get('role') == 'assistant'
            ])
            if recent_context:
                search_query = f"{query} {recent_context[:300]}"
        
        # Add filters based on query type and detected part/section
        filters = None
        
        # Priority 1: If specific section is requested, filter by section
        if section_filter:
            filters = {'section': section_filter}
            print(f"   🎯 Filtering to section: {section_filter}")
        # Priority 2: If part is requested, filter by part
        elif part_filter:
            filters = {'part': part_filter}
            print(f"   🎯 Filtering to {part_filter}")
        # Priority 3: Type-based defaults
        elif query_type == 'clause':
            filters = {'clause_type': 'clause'}
        elif query_type == 'allowability':
            filters = {'part': 'Part 31'}
        
        # Search knowledge base
        results = self.search_far_knowledge(search_query, top_k=20, filters=filters)
        
        # If no results with section filter, try part filter
        if len(results) == 0 and section_filter and part_filter:
            print(f"   ⚠️ No results with section filter, trying part filter...")
            filters = {'part': part_filter}
            results = self.search_far_knowledge(search_query, top_k=20, filters=filters)
        
        # If still no results, try without filter
        if len(results) == 0 and filters:
            print(f"   ⚠️ No results with filter, searching without filter...")
            results = self.search_far_knowledge(search_query, top_k=20, filters=None)
        
        # Build context
        context = self.build_context_from_results(results)
        
        # Add uploaded document content if provided
        if uploaded_content:
            context = f"[Uploaded Document Content]\n{uploaded_content[:15000]}\n\n---\n\n{context}"
        
        # Select appropriate system prompt based on query type
        if query_type == 'allowability':
            system_prompt = FAR_SYSTEM_PROMPT + "\n\n" + ALLOWABILITY_PROMPT
        elif query_type == 'audit':
            system_prompt = FAR_SYSTEM_PROMPT + "\n\n" + CHECKLIST_PROMPT
        else:
            system_prompt = FAR_SYSTEM_PROMPT
        
        # Build conversation history context
        history_text = ""
        if history:
            history_parts = []
            for msg in history[-5:]:  # Last 5 messages
                role = msg.get('role', 'user').upper()
                content = msg.get('content', '')[:500]
                history_parts.append(f"{role}: {content}")
            history_text = "\n".join(history_parts) + "\n\n"
        
        # Build final prompt
        prompt = f"""Based on the FAR knowledge base context below, answer the user's question.

{history_text}User Question: {query}

FAR Knowledge Base Context:
{context if context else "No specific FAR context found. Answer based on general FAR knowledge, but note that specific citations may not be verified."}

Provide a comprehensive answer with specific FAR citations where applicable. Format your response clearly with headers and bullet points where appropriate."""

        # Generate response
        response = self.call_nova_pro(prompt, system_prompt=system_prompt)
        
        # Build sources list
        sources = []
        for i, r in enumerate(results[:10], 1):  # Top 10 sources
            metadata = r.get('metadata', {})
            sources.append({
                'id': i,
                'part': metadata.get('part', 'Unknown'),
                'section': metadata.get('section', ''),
                'title': metadata.get('title', 'Unknown'),
                'excerpt': metadata.get('text', '')[:200],
                'score': r.get('score', 0),
                'clause_type': metadata.get('clause_type', 'regulation')
            })
        
        return {
            'answer': response,
            'sources': sources,
            'query_type': query_type,
            'context_used': len(results)
        }
    
    def analyze_document(self, document_text: str, analysis_type: str = 'full') -> Dict:
        """Analyze a contract/RFP document for compliance requirements"""
        
        # Search for relevant FAR context
        # Extract key terms from document for better search
        doc_preview = document_text[:5000]
        results = self.search_far_knowledge(
            f"contract clauses requirements compliance {doc_preview[:500]}",
            top_k=30
        )
        
        context = self.build_context_from_results(results)
        
        prompt = f"""Analyze the following government contract/solicitation document for FAR compliance requirements.

Document Content:
{document_text[:30000]}

FAR Reference Context:
{context}

Provide a comprehensive compliance analysis following this structure:

1. **Document Overview**
   - Contract type identified
   - Contracting agency
   - Key dates and deadlines

2. **FAR/DFARS Clauses Identified**
   - List each clause by number
   - Explain the compliance requirement
   - Note any special conditions

3. **Compliance Obligations Summary**
   - What the contractor MUST do
   - Required certifications/representations
   - Reporting requirements

4. **Cost/Pricing Requirements**
   - Applicable cost principles
   - Pricing requirements
   - Audit provisions

5. **Risk Assessment**
   - High-risk clauses identified
   - Unusual requirements
   - Potential compliance challenges

6. **Recommended Actions**
   - Immediate steps needed
   - Policies/procedures to review
   - Documentation to prepare

Be specific with FAR citations and practical guidance."""

        response = self.call_nova_pro(
            prompt,
            system_prompt=DOCUMENT_ANALYSIS_PROMPT,
            max_tokens=6000,
            temperature=0.2
        )
        
        return {
            'analysis': response,
            'document_length': len(document_text),
            'far_sources_used': len(results),
            'analysis_type': analysis_type
        }
    
    def generate_checklist(self, audit_type: str, contract_info: str = None) -> Dict:
        """Generate a compliance checklist for a specific audit type"""
        
        # Map audit types to FAR areas
        audit_far_mapping = {
            'dcaa': 'FAR Part 31 cost principles indirect rates accounting system',
            'dcma': 'contract administration delivery quality',
            'cpsr': 'purchasing system subcontracting competition FAR Part 44',
            'property': 'government property FAR Part 45',
            'cyber': 'DFARS 252.204-7012 NIST 800-171 CMMC cybersecurity',
            'small_business': 'small business subcontracting plan FAR Part 19',
            'cas': 'cost accounting standards CAS disclosure statement',
            'estimating': 'estimating system proposal pricing FAR Part 15',
            'general': 'compliance contractor systems FAR requirements'
        }
        
        search_query = audit_far_mapping.get(audit_type.lower(), audit_far_mapping['general'])
        results = self.search_far_knowledge(search_query, top_k=25)
        context = self.build_context_from_results(results)
        
        contract_context = ""
        if contract_info:
            contract_context = f"\nContract/Company Context:\n{contract_info}\n"
        
        prompt = f"""Generate a concise, actionable compliance checklist for a {audit_type.upper()} audit/review.
{contract_context}
FAR Reference Context:
{context}

Requirements:
- Use markdown with checkboxes [ ] and subgroup bullets
- One line per item: Title — FAR/DFARS ref — What to verify — Evidence — Owner — Risk (High/Med/Low)
- Highlight high-risk with (High), medium with (Med)
- Be specific and citation-rich; avoid fluff

Structure:
## Pre-Audit Preparation
### Documentation Review
[ ] Title — FAR ref — Verify — Evidence — Owner — Risk
### Policy Verification
[ ] ...
### System Requirements
[ ] ...
### Training & Certifications
[ ] ...
### Internal Controls & Monitoring
[ ] ...
### Evidence Packages to Prepare
[ ] ...

## Field Audit/Review Support
### Entrance Conference
[ ] ...
### Walkthroughs & Interviews
[ ] ...
### Samples & Testing
[ ] ...
### Reports & Corrective Actions
[ ] ...

## Common Deficiencies to Avoid
- Bullet — FAR ref — How to prevent

## Best Practices
- Bullet — FAR ref — Why it helps

End with a short \"Top Risks / Must-Fix\" list (3 bullets, most critical first).
Be concise, specific, and action-oriented."""

        response = self.call_nova_pro(
            prompt,
            system_prompt=CHECKLIST_PROMPT,
            max_tokens=6000,
            temperature=0.2
        )
        
        return {
            'checklist': response,
            'audit_type': audit_type,
            'far_sources_used': len(results)
        }
    
    def check_allowability(self, cost_description: str, cost_type: str = None) -> Dict:
        """Check if a cost is allowable under FAR Part 31"""
        
        # Search specifically in Part 31
        search_query = f"allowable unallowable cost {cost_description}"
        if cost_type:
            search_query += f" {cost_type}"
        
        results = self.search_far_knowledge(
            search_query,
            top_k=15,
            filters={'part': 'Part 31'}
        )
        
        # Also search without filter for broader context
        general_results = self.search_far_knowledge(search_query, top_k=10)
        
        # Combine and deduplicate
        all_results = results + [r for r in general_results if r['id'] not in [x['id'] for x in results]]
        context = self.build_context_from_results(all_results[:20])
        
        prompt = f"""Determine the allowability of the following cost under FAR Part 31 Cost Principles.

Cost Description: {cost_description}
{f"Cost Type/Category: {cost_type}" if cost_type else ""}

FAR Reference Context:
{context}

Provide your analysis in this format:

## Allowability Determination

**Cost Item:** {cost_description}

**Determination:** [ALLOWABLE / UNALLOWABLE / CONDITIONALLY ALLOWABLE / REQUIRES FURTHER ANALYSIS]

**Applicable FAR Section:** FAR 31.XXX-X

**Analysis:**
[Detailed explanation of why this cost is or is not allowable]

**Conditions/Limitations:**
[Any conditions that must be met for allowability]

**Documentation Requirements:**
[What documentation should be maintained]

**Common Audit Issues:**
[Related audit findings or areas of scrutiny]

**Recommendations:**
[Practical guidance for the contractor]

Be conservative in your determination. When in doubt, recommend further review with legal/compliance counsel."""

        response = self.call_nova_pro(
            prompt,
            system_prompt=ALLOWABILITY_PROMPT,
            max_tokens=3000,
            temperature=0.1  # Lower temperature for more consistent determinations
        )
        
        return {
            'determination': response,
            'cost_description': cost_description,
            'cost_type': cost_type,
            'far_sources_used': len(all_results)
        }


# Global agent instance
far_agent = None


def get_far_agent() -> FARComplianceAgent:
    """Get or create FAR agent instance"""
    global far_agent
    if far_agent is None:
        far_agent = FARComplianceAgent()
    return far_agent


def register_far_routes(app):
    """Register FAR Agent routes with Flask app"""
    
    @app.route('/api/far/chat/stream', methods=['POST'])
    def far_chat_stream():
        """Streaming FAR chat endpoint with SSE"""
        def generate():
            try:
                data = request.get_json()
                query = data.get('query', '')
                history = data.get('history', [])
                uploaded_files = data.get('uploaded_files', [])
                
                if not query:
                    yield f"data: {json.dumps({'type': 'error', 'message': 'Query is required'})}\n\n"
                    return
                
                agent = get_far_agent()
                
                # Status update
                yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing your FAR compliance question...'})}\n\n"
                
                # Extract uploaded content if present
                uploaded_content = None
                if uploaded_files:
                    uploaded_parts = []
                    for uf in uploaded_files:
                        if 'text_content' in uf:
                            uploaded_parts.append(f"[{uf.get('filename', 'Document')}]\n{uf['text_content']}")
                    if uploaded_parts:
                        uploaded_content = "\n\n---\n\n".join(uploaded_parts)
                        yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing uploaded document with FAR knowledge base...'})}\n\n"
                
                # Search status
                yield f"data: {json.dumps({'type': 'status', 'message': 'Searching FAR knowledge base...'})}\n\n"
                
                # Get answer
                result = agent.answer_far_question(
                    query=query,
                    history=history,
                    uploaded_content=uploaded_content
                )
                
                context_count = result['context_used']
                yield f"data: {json.dumps({'type': 'status', 'message': f'Found {context_count} relevant FAR sections'})}\n\n"
                
                # Send answer
                yield f"data: {json.dumps({'type': 'answer', 'content': result['answer'], 'sources': result['sources'], 'query_type': result['query_type']})}\n\n"
                
                # Generate follow-up questions
                yield f"data: {json.dumps({'type': 'status', 'message': 'Generating follow-up questions...'})}\n\n"
                
                followup_prompt = f"""Based on this FAR compliance Q&A, generate 3 relevant follow-up questions:

Question: {query}
Answer Summary: {result['answer'][:500]}...

Generate 3 follow-up questions that would help the user:
1. Understand related regulations
2. Apply the guidance practically
3. Explore compliance implications

Return ONLY a JSON array: ["question 1", "question 2", "question 3"]"""

                try:
                    followup_response = agent.call_nova_pro(
                        followup_prompt,
                        system_prompt="Generate relevant FAR compliance follow-up questions. Return only valid JSON array.",
                        max_tokens=200,
                        temperature=0.7
                    )
                    
                    # Parse follow-ups
                    cleaned = followup_response.strip()
                    if cleaned.startswith('```'):
                        lines = cleaned.split('\n')
                        lines = [l for l in lines if not l.strip().startswith('```')]
                        cleaned = '\n'.join(lines)
                    
                    followups = json.loads(cleaned)
                    if isinstance(followups, list) and len(followups) >= 3:
                        yield f"data: {json.dumps({'type': 'followup_questions', 'questions': followups[:3]})}\n\n"
                except Exception as e:
                    sys.stderr.write(f"Error generating follow-ups: {e}\n")
                
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                
            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
        
        return Response(stream_with_context(generate()), mimetype='text/event-stream')
    
    @app.route('/api/far/analyze', methods=['POST'])
    def far_analyze_document():
        """Analyze uploaded document for FAR compliance"""
        try:
            agent = get_far_agent()
            
            # Handle file upload
            if 'file' in request.files:
                file = request.files['file']
                if file.filename == '':
                    return jsonify({'success': False, 'error': 'No file selected'}), 400
                
                filename = secure_filename(file.filename)
                ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
                
                if ext not in ALLOWED_EXTENSIONS:
                    return jsonify({'success': False, 'error': f'File type not allowed. Allowed: {ALLOWED_EXTENSIONS}'}), 400
                
                document_text, num_pages = agent.extract_text_from_file(file, filename)
                
            elif request.is_json:
                data = request.get_json()
                document_text = data.get('document_text', '')
                filename = data.get('filename', 'document.txt')
            else:
                return jsonify({'success': False, 'error': 'No document provided'}), 400
            
            if not document_text:
                return jsonify({'success': False, 'error': 'Could not extract text from document'}), 400
            
            analysis_type = request.args.get('type', 'full')
            
            # Perform analysis
            result = agent.analyze_document(document_text, analysis_type)
            
            return jsonify({
                'success': True,
                'filename': filename,
                'analysis': result['analysis'],
                'document_length': result['document_length'],
                'far_sources_used': result['far_sources_used']
            })
            
        except Exception as e:
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/far/checklist', methods=['POST'])
    def far_generate_checklist():
        """Generate compliance checklist"""
        try:
            data = request.get_json()
            audit_type = data.get('audit_type', 'general')
            contract_info = data.get('contract_info', '')
            
            agent = get_far_agent()
            result = agent.generate_checklist(audit_type, contract_info)
            
            return jsonify({
                'success': True,
                'checklist': result['checklist'],
                'audit_type': result['audit_type'],
                'far_sources_used': result['far_sources_used']
            })
            
        except Exception as e:
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/far/allowability', methods=['POST'])
    def far_check_allowability():
        """Check cost allowability under FAR Part 31"""
        try:
            data = request.get_json()
            cost_description = data.get('cost_description', '')
            cost_type = data.get('cost_type', None)
            
            if not cost_description:
                return jsonify({'success': False, 'error': 'cost_description is required'}), 400
            
            agent = get_far_agent()
            result = agent.check_allowability(cost_description, cost_type)
            
            return jsonify({
                'success': True,
                'determination': result['determination'],
                'cost_description': result['cost_description'],
                'far_sources_used': result['far_sources_used']
            })
            
        except Exception as e:
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/far/upload', methods=['POST'])
    def far_upload_file():
        """Upload file for FAR analysis"""
        try:
            if 'file' not in request.files:
                return jsonify({'success': False, 'error': 'No file provided'}), 400
            
            file = request.files['file']
            if file.filename == '':
                return jsonify({'success': False, 'error': 'No file selected'}), 400
            
            filename = secure_filename(file.filename)
            ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
            
            if ext not in ALLOWED_EXTENSIONS:
                return jsonify({
                    'success': False,
                    'error': f'File type not allowed. Allowed: {", ".join(ALLOWED_EXTENSIONS)}'
                }), 400
            
            # Check file size
            file.seek(0, 2)
            file_size = file.tell()
            file.seek(0)
            
            if file_size > MAX_FILE_SIZE:
                return jsonify({
                    'success': False,
                    'error': f'File too large. Maximum: {MAX_FILE_SIZE / 1024 / 1024}MB'
                }), 400
            
            agent = get_far_agent()
            text_content, num_pages = agent.extract_text_from_file(file, filename)
            
            file_id = hashlib.md5(f"{filename}{time.time()}".encode()).hexdigest()
            
            return jsonify({
                'success': True,
                'file': {
                    'id': file_id,
                    'filename': filename,
                    'size': file_size,
                    'num_pages': num_pages,
                    'text_content': text_content,
                    'text_preview': text_content[:1000] + '...' if len(text_content) > 1000 else text_content
                }
            })
            
        except Exception as e:
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/far/health', methods=['GET'])
    def far_health():
        """Health check for FAR Agent"""
        agent = get_far_agent()
        
        index_status = "disconnected"
        index_vectors = 0
        
        if agent.index_builder:
            try:
                stats = agent.index_builder.get_index_stats()
                index_status = "connected"
                index_vectors = stats.get('total_vectors', 0)
            except:
                pass
        
        return jsonify({
            'success': True,
            'status': 'healthy',
            'service': 'FAR Compliance Agent',
            'index_status': index_status,
            'index_vectors': index_vectors
        })
    
    print("✓ FAR Agent routes registered")


# Allow direct execution for testing
if __name__ == "__main__":
    from flask import Flask
    app = Flask(__name__)
    register_far_routes(app)
    
    print("\n🚀 FAR Compliance Agent API")
    print("=" * 50)
    print("Endpoints:")
    print("  POST /api/far/chat/stream   - Chat with FAR expert")
    print("  POST /api/far/analyze       - Analyze document")
    print("  POST /api/far/checklist     - Generate checklist")
    print("  POST /api/far/allowability  - Check cost allowability")
    print("  POST /api/far/upload        - Upload document")
    print("  GET  /api/far/health        - Health check")
    print("=" * 50)
    
    app.run(host='0.0.0.0', port=5001, debug=True)






