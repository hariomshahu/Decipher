"""
FAR Compliance Agent v2

Hybrid retrieval agent with:
1. Direct lookup for specific sections
2. Keyword search for FAR terminology
3. RAG for natural language queries
4. Always provides source links
"""

import os
import json
import boto3
from typing import Dict, List, Optional, Generator
from flask import jsonify, request, Response, stream_with_context
from .retrieval import FARHybridRetrieval, QueryRouter
from .models import FARSection, FAR_PART_TITLES
from .compliance_checker import FARComplianceChecker
from .document_analyzer import FARDocumentAnalyzer


# System prompts
FAR_SYSTEM_PROMPT = """You are an expert FAR (Federal Acquisition Regulation) compliance consultant with deep expertise in federal acquisition regulations. Your role is to provide comprehensive, actionable, and well-structured answers to help government contractors understand and comply with FAR requirements.

CORE PRINCIPLES:
1. **Be Comprehensive** - Provide complete, detailed answers that cover all aspects of the question
2. **Be Specific** - Always cite exact FAR section numbers with links (format: [FAR X.XXX-X](https://www.acquisition.gov/far/X.XXX-X))
3. **Be Practical** - Explain what regulations mean in real-world terms for contractors
4. **Be Structured** - Use clear headers, bullet points, and organized sections
5. **Be Actionable** - Provide specific guidance on what contractors should do

RESPONSE STRUCTURE:
Your answers should follow this structure:
1. **Direct Answer** - Start with a clear, concise answer to the question
2. **FAR Citations** - List all relevant FAR sections with links
3. **Key Requirements** - Detail the main requirements, obligations, or provisions
4. **Practical Implications** - Explain what this means for contractors
5. **When It Applies** - Specify conditions, thresholds, dollar amounts, or circumstances
6. **Compliance Considerations** - Highlight risks, common issues, or important notes
7. **Related Sections** - Mention other relevant FAR sections
8. **Examples** - Provide concrete examples when helpful

FORMATTING REQUIREMENTS:
- Use markdown headers (##, ###) for major sections
- Use bullet points for lists
- Use **bold** for important terms, section numbers, and key concepts
- Use *italic* for emphasis or notes
- Include clickable links to FAR sections
- Use code blocks for specific clause numbers or citations
- Organize information in logical, easy-to-scan sections

Your expertise includes:
- FAR Parts 1-53 and all subparts
- DFARS (Defense Federal Acquisition Regulation Supplement)
- FAR Part 31 Cost Principles (allowable vs unallowable costs)
- FAR Part 52 Contract Clauses and Provisions
- Cost Accounting Standards (CAS)
- DCAA audit requirements
- Contract administration and compliance"""


class FARAgentV2:
    """
    FAR Compliance Agent with Hybrid Retrieval.
    
    Features:
    - Direct lookup for specific sections (no LLM needed)
    - Keyword search for FAR terminology
    - RAG for natural language queries
    - Always provides official source links
    """
    
    def __init__(self, s3_bucket: str, s3_prefix: str = "far_v2/",
                 pinecone_index: str = "far-hybrid-index"):
        
        # Initialize hybrid retrieval
        self.retrieval = FARHybridRetrieval(
            s3_bucket=s3_bucket,
            s3_prefix=s3_prefix,
            pinecone_index_name=pinecone_index
        )
        
        # Initialize Bedrock for LLM
        self.bedrock = boto3.client(
            'bedrock-runtime',
            region_name=os.getenv('AWS_REGION', 'us-east-1')
        )
        
        region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
        self.model_id = f"{region_prefix}.amazon.nova-pro-v1:0"
        
        # Initialize compliance checker
        self.compliance_checker = FARComplianceChecker(self.retrieval)
        
        # Initialize document analyzer
        self.document_analyzer = FARDocumentAnalyzer(self.retrieval)
        
        print("✅ FAR Agent v2 initialized with hybrid retrieval, compliance checker, and document analyzer")
    
    def _get_comprehensive_rule_info(self, section: FARSection) -> Dict:
        """Get comprehensive information about a rule including all related sections"""
        
        # Get all outgoing references
        outgoing_refs = []
        for ref in section.references_out:
            ref_section = self.retrieval.storage.get_section(ref.id)
            if ref_section:
                outgoing_refs.append({
                    'section': ref_section,
                    'context': ref.context,
                    'type': ref.type
                })
        
        # Get all incoming references (what references this section)
        incoming_refs = []
        for ref in section.references_in:
            ref_section = self.retrieval.storage.get_section(ref.id)
            if ref_section:
                incoming_refs.append({
                    'section': ref_section,
                    'context': ref.context,
                    'type': ref.type
                })
        
        # Get parent section if exists
        parent_section = None
        if section.parent_section:
            parent_section = self.retrieval.storage.get_section(section.parent_section)
        
        # Get child sections
        child_sections = []
        for child_id in section.child_sections:
            child = self.retrieval.storage.get_section(child_id)
            if child:
                child_sections.append(child)
        
        # Get other sections in same subpart
        same_subpart_sections = []
        for section_id, section_info in self.retrieval.storage.sections_lookup.items():
            if (section_info.get('part') == section.part and 
                section_info.get('subpart') == section.subpart and
                section_id != section.section_number):
                same_subpart = self.retrieval.storage.get_section(section_id)
                if same_subpart:
                    same_subpart_sections.append(same_subpart)
        
        return {
            'main_section': section,
            'outgoing_references': outgoing_refs,
            'incoming_references': incoming_refs,
            'parent_section': parent_section,
            'child_sections': child_sections,
            'same_subpart_sections': same_subpart_sections
        }
    
    def _format_section_response(self, section: FARSection, comprehensive: bool = True) -> str:
        """Format a section for display with comprehensive information"""
        
        # Extract key information from full text
        full_text = section.full_text
        
        # Create a brief summary from the first few sentences
        try:
            # Split by sentence endings, but be careful with decimal numbers
            sentences = []
            current_sentence = ''
            for char in full_text:
                current_sentence += char
                if char in '.!?' and len(current_sentence.strip()) > 10:  # Minimum sentence length
                    sentences.append(current_sentence.strip())
                    current_sentence = ''
                    if len(sentences) >= 2:  # Get first 2 sentences
                        break
            if sentences:
                summary = ' '.join(sentences)
                if not summary.endswith(('.', '!', '?')):
                    summary += '.'
            else:
                summary = full_text[:200].strip() + '...' if len(full_text) > 200 else full_text.strip()
        except Exception:
            # Fallback to simple truncation
            summary = full_text[:200].strip() + '...' if len(full_text) > 200 else full_text.strip()
        
        response = f"""# 📋 {section.citation} - {section.title}

## 📍 Location & Context

- **Part**: [{section.part_title}]({section.part_url})
- **Subpart**: {section.subpart} - {section.subpart_title or 'N/A'}
- **Official Link**: [{section.official_url}]({section.official_url})

## 📝 Summary

{summary}

## 📖 Complete FAR Text

{full_text}

## 🔗 Related Information
"""
        
        if comprehensive:
            # Get comprehensive information
            rule_info = self._get_comprehensive_rule_info(section)
            
            # Add parent section if exists
            if rule_info['parent_section']:
                response += f"\n### 📂 Parent Section\n\n"
                response += f"- **[{rule_info['parent_section'].citation}]({rule_info['parent_section'].official_url})**: {rule_info['parent_section'].title}\n\n"
            
            # Add child sections
            if rule_info['child_sections']:
                response += f"\n### 📁 Sub-sections\n\n"
                for child in sorted(rule_info['child_sections'], key=lambda x: x.section_number):
                    response += f"- **[{child.citation}]({child.official_url})**: {child.title}\n"
                response += "\n"
            
            # Add sections in same subpart
            if rule_info['same_subpart_sections']:
                response += f"\n### 📚 Other Sections in Subpart {section.subpart}\n\n"
                for subpart_section in sorted(rule_info['same_subpart_sections'], key=lambda x: x.section_number)[:10]:  # Limit to 10
                    response += f"- **[{subpart_section.citation}]({subpart_section.official_url})**: {subpart_section.title}\n"
                if len(rule_info['same_subpart_sections']) > 10:
                    response += f"\n*... and {len(rule_info['same_subpart_sections']) - 10} more sections in this subpart*\n"
                response += "\n"
            
            # Add outgoing references (what this section references)
            if rule_info['outgoing_references']:
                response += f"\n### 🔗 Referenced Sections (This section references)\n\n"
                for ref_info in rule_info['outgoing_references']:
                    ref_section = ref_info['section']
                    context_preview = ref_info['context'][:150].replace('\n', ' ') if ref_info.get('context') else ''
                    response += f"- **[{ref_section.citation}]({ref_section.official_url})**: {ref_section.title}\n"
                    if context_preview:
                        response += f"  - *Context: {context_preview}...*\n"
            
            # Add incoming references (what references this section)
            if rule_info['incoming_references']:
                response += f"\n### 🔗 Referenced By (Other sections that reference this)\n\n"
                for ref_info in rule_info['incoming_references']:
                    ref_section = ref_info['section']
                    response += f"- **[{ref_section.citation}]({ref_section.official_url})**: {ref_section.title}\n"
        
        return response
    
    def _format_part_section_list(self, part_data: Dict) -> str:
        """Format just the section list for a part (used after comprehensive overview)"""
        
        part_num = part_data['part']
        
        response = f"""
---

## 📋 All Sections in FAR Part {part_num}

**Total Sections**: {part_data.get('section_count', 'N/A')} sections

"""
        
        # Fetch all sections for this part from S3
        all_sections = []
        try:
            # Get all sections from sections_lookup that belong to this part
            for section_id, section_info in self.retrieval.storage.sections_lookup.items():
                if section_info.get('part') == part_num:
                    section = self.retrieval.storage.get_section(section_id)
                    if section:
                        all_sections.append({
                            'section': section.section_number,
                            'title': section.title,
                            'url': section.official_url,
                            'subpart': section.subpart
                        })
        except Exception as e:
            print(f"Error fetching all sections: {e}")
            return response + "\n*Section list unavailable*"
        
        # Sort by section number
        all_sections.sort(key=lambda x: x['section'])
        
        # Group by subpart
        subparts_dict = {}
        for section in all_sections:
            subpart = section.get('subpart', f"{part_num}.0")
            if subpart not in subparts_dict:
                subparts_dict[subpart] = []
            subparts_dict[subpart].append(section)
        
        # Display by subpart
        for subpart_num in sorted(subparts_dict.keys()):
            sections_in_subpart = subparts_dict[subpart_num]
            if len(subparts_dict) > 1:
                response += f"\n#### Subpart {subpart_num}\n\n"
            
            for section in sections_in_subpart:
                response += f"- **[{section['section']}]({section['url']})**: {section['title']}\n"
        
        response += f"\n---\n**Source**: [FAR Part {part_num}]({part_data['url']})"
        
        return response
    
    def _format_part_response(self, part_data: Dict) -> str:
        """Format a part summary for display with ALL sections (fallback method)"""
        
        part_num = part_data['part']
        
        response = f"""## FAR Part {part_num} - {part_data['title']}

**Official Link**: [{part_data['url']}]({part_data['url']})  
**Total Sections**: {part_data.get('section_count', 'N/A')} sections

### Overview

{part_data.get('ai_summary', 'See official FAR for details.')}

### All Sections

"""
        
        # Use the section list formatter
        section_list = self._format_part_section_list(part_data)
        # Remove the header from section_list since we already have it
        if '## 📋 All Sections' in section_list:
            section_list_content = section_list.split('## 📋 All Sections')[1].split('\n', 1)[1] if '\n' in section_list.split('## 📋 All Sections')[1] else section_list.split('## 📋 All Sections')[1]
        else:
            section_list_content = section_list
        response += section_list_content
        
        return response
    
    def _build_context(self, results: List[Dict], query: str = None) -> str:
        """Build context string from retrieval results (enhanced version)"""
        return self._build_enhanced_context(results, query)
    
    def _build_enhanced_context(self, results: List[Dict], query: str = None) -> str:
        """Build enhanced context string with more comprehensive information (like analyze feature)"""
        
        context_parts = []
        
        # Primary sources (top results)
        for i, result in enumerate(results[:20], 1):  # Increased to 20 for better context
            if 'section' in result and result['section']:
                section = result['section']
                # Get full text (like analyze does)
                full_text = section.full_text[:4000] if len(section.full_text) > 4000 else section.full_text
                
                context_parts.append(f"""
[Source {i}: {section.citation} - {section.title}]
URL: {section.official_url}
Part: {section.part_title}
Subpart: {section.subpart} - {section.subpart_title or 'N/A'}

Complete FAR Text:
{full_text}

---
""")
            elif 'part_summary' in result:
                part = result['part_summary']
                context_parts.append(f"""
[Source {i}: FAR Part {part['part']} - {part['title']}]
URL: {part['url']}
Summary: {part.get('ai_summary', '')}
Total Sections: {part.get('total_sections', 'N/A')}

---
""")
            elif 'text' in result:
                text_content = result['text'][:4000] if len(result.get('text', '')) > 4000 else result.get('text', '')
                context_parts.append(f"""
[Source {i}: {result.get('section_number', 'Unknown')}]
{text_content}

---
""")
        
        # Add cross-reference information
        if query:
            # Extract section numbers mentioned in query for additional context
            import re
            section_pattern = r'\b(\d{1,2})\.(\d{1,3})(?:-(\d+))?\b'
            mentioned_sections = re.findall(section_pattern, query)
            for match in mentioned_sections[:3]:  # Top 3 mentioned
                part, subpart, subsection = match
                if subsection:
                    section_num = f"{part}.{subpart}-{subsection}"
                else:
                    section_num = f"{part}.{subpart}"
                
                section = self.retrieval.storage.get_section(section_num)
                if section and section_num not in [r.get('section', {}).section_number if r.get('section') else '' for r in results]:
                    context_parts.append(f"""
[Cross-Reference: {section.citation} - {section.title}]
URL: {section.official_url}
{section.full_text[:2000]}

---
""")
        
        return "\n\n".join(context_parts)
    
    def _build_sources_markdown(self, source_links: List[str]) -> str:
        """Build markdown sources section"""
        
        if not source_links:
            return ""
        
        sources = "\n\n---\n\n## 📚 Source References\n\n"
        for i, link in enumerate(source_links[:15], 1):  # Increased to 15
            # Extract section number from URL
            section = link.split('/')[-1] if '/' in link else link
            sources += f"{i}. [FAR {section}]({link})\n"
        
        if len(source_links) > 15:
            sources += f"\n*... and {len(source_links) - 15} more sources*\n"
        
        return sources
    
    def answer(self, query: str, history: List[Dict] = None) -> Dict:
        """
        Answer a FAR question using hybrid retrieval.
        
        Returns:
            {
                'answer': str,
                'sources': List[Dict],
                'source_links': List[str],
                'method': str
            }
        """
        
        # Retrieve relevant content
        retrieval_result = self.retrieval.retrieve(query)
        results = retrieval_result['results']
        method = retrieval_result['method']
        source_links = retrieval_result['source_links']
        
        # For direct lookups of specific sections, return comprehensive formatted content
        if method == 'direct' and results:
            section = results[0].get('section')
            if section:
                # Get comprehensive rule information
                rule_info = self._get_comprehensive_rule_info(section)
                
                # Build comprehensive answer
                answer = self._format_section_response(section, comprehensive=True)
                
                # Collect all source links
                all_source_links = [section.official_url]
                all_sources = [{'section': section.section_number, 'title': section.title, 'url': section.official_url}]
                
                # Add related sections
                for ref_info in rule_info['outgoing_references']:
                    ref_section = ref_info['section']
                    all_source_links.append(ref_section.official_url)
                    all_sources.append({
                        'section': ref_section.section_number,
                        'title': ref_section.title,
                        'url': ref_section.official_url,
                        'relationship': 'referenced_by'
                    })
                
                for ref_info in rule_info['incoming_references']:
                    ref_section = ref_info['section']
                    all_source_links.append(ref_section.official_url)
                    all_sources.append({
                        'section': ref_section.section_number,
                        'title': ref_section.title,
                        'url': ref_section.official_url,
                        'relationship': 'references_this'
                    })
                
                if rule_info['parent_section']:
                    all_source_links.append(rule_info['parent_section'].official_url)
                    all_sources.append({
                        'section': rule_info['parent_section'].section_number,
                        'title': rule_info['parent_section'].title,
                        'url': rule_info['parent_section'].official_url,
                        'relationship': 'parent'
                    })
                
                for child in rule_info['child_sections']:
                    all_source_links.append(child.official_url)
                    all_sources.append({
                        'section': child.section_number,
                        'title': child.title,
                        'url': child.official_url,
                        'relationship': 'child'
                    })
                
                return {
                    'answer': answer,
                    'sources': all_sources,
                    'source_links': list(dict.fromkeys(all_source_links)),
                    'method': method,
                    'skip_llm': True
                }
        
        # For part summaries
        if method == 'direct_part' and results:
            part_data = results[0].get('part_summary')
            if part_data:
                part_num = part_data['part']
                
                # Get all section URLs for this part
                all_section_urls = []
                all_sources = []
                try:
                    for section_id, section_info in self.retrieval.storage.sections_lookup.items():
                        if section_info.get('part') == part_num:
                            section_url = section_info.get('url', f"https://www.acquisition.gov/far/{section_id}")
                            all_section_urls.append(section_url)
                            all_sources.append({
                                'section': section_id,
                                'title': section_info.get('title', ''),
                                'url': section_url
                            })
                except Exception as e:
                    print(f"Error fetching section URLs: {e}")
                    all_section_urls = source_links
                    all_sources = [{'part': part_num, 'url': part_data['url']}]
                
                answer = self._format_part_response(part_data)
                return {
                    'answer': answer,
                    'sources': all_sources,
                    'source_links': [part_data['url']] + all_section_urls,
                    'method': method,
                    'skip_llm': True
                }
        
        # For other queries, use LLM with retrieved context
        context = self._build_context(results, query=query)
        
        # Check for greetings or non-FAR queries BEFORE building prompt
        query_lower = query.lower().strip()
        is_greeting = any(greeting in query_lower for greeting in ['hi', 'hello', 'hey', 'greetings', 'good morning', 'good afternoon', 'good evening', 'hii', 'hiii', 'hey there', 'hi there'])
        is_non_far = (len(query_lower) < 15 and 
                     not any(keyword in query_lower for keyword in ['far', 'dfars', 'contract', 'clause', 'regulation', 'compliance', 'cost', 'allowable', 'audit', 'dcaa', 'government', 'acquisition', 'federal', 'procurement', 'solicitation']))
        
        if is_greeting or (is_non_far and not query_lower.endswith('?')):
            # Return greeting response without LLM
            greeting_response = """Hello! 👋 I'm your FAR compliance assistant. I can help you with questions about:

• **Federal Acquisition Regulations (FAR)** - Understanding FAR rules and requirements
• **Contract Clauses** - FAR Part 52 clauses and provisions
• **Cost Allowability** - FAR Part 31 cost principles
• **Compliance Requirements** - What contractors need to know
• **Audit Preparation** - DCAA and compliance checklists
• **Document Analysis** - Analyzing contracts, RFPs, and modifications

What would you like to know about FAR today?"""
            
            return {
                'answer': greeting_response,
                'sources': [],
                'source_links': [],
                'method': 'greeting'
            }
        
        # Build prompt for actual FAR questions
            prompt = f"""You are an expert FAR compliance consultant. Answer the user's question comprehensively using the FAR knowledge base context provided.

**User Question:** {query}

**FAR Knowledge Base Context:**
{context if context else "No specific FAR context found. Use your knowledge of FAR regulations."}

**CRITICAL INSTRUCTIONS:**

1. **Start with a Direct Answer** - Begin with a clear, concise answer (2-3 sentences) that directly addresses the question. Be specific, not generic.

2. **Provide Comprehensive Details** - Expand on the answer with:
   - **FAR Citations**: Include ALL relevant FAR section numbers with clickable links
     - Format: [FAR X.XXX-X](https://www.acquisition.gov/far/X.XXX-X)
     - If multiple sections apply, list them all
   - **Key Requirements**: Detail what the regulation requires, prohibits, or mandates
   - **Practical Implications**: Explain what this means for contractors in real-world terms
   - **When It Applies**: Specify conditions, thresholds, dollar amounts, contract types, or circumstances
   - **Compliance Considerations**: Highlight risks, common mistakes, audit concerns, or important notes
   - **Related Sections**: Mention other FAR sections that may be relevant or interconnected

3. **Use the Provided Context** - Reference specific content from the FAR knowledge base context above. Quote relevant sections when appropriate.

4. **Structure Your Response:**
   ```
   ## Direct Answer
   [Clear, specific answer to the question]

   ## FAR Regulations
   [List relevant FAR sections with links]

   ## Key Requirements
   [Detailed requirements]

   ## Practical Implications
   [What this means for contractors]

   ## When This Applies
   [Conditions and circumstances]

   ## Compliance Considerations
   [Risks, common issues, important notes]

   ## Related Sections
   [Other relevant FAR sections]
   ```

5. **Be Specific and Actionable:**
   - Use exact FAR section numbers
   - Provide specific dollar thresholds if applicable
   - Give concrete examples
   - Explain step-by-step processes when relevant
   - Highlight what contractors MUST do vs. what they SHOULD do

6. **Formatting:**
   - Use markdown headers (##, ###) for sections
   - Use bullet points for lists
   - Use **bold** for important terms and section numbers
   - Use *italic* for emphasis
   - Include clickable links to all FAR sections mentioned

**IMPORTANT:** 
- Base your answer primarily on the FAR context provided above
- If the context doesn't fully answer the question, say so and provide what you can
- Always cite specific FAR sections with links
- DO NOT include a "Source References" section at the end - sources are handled separately
- Be comprehensive but organized - make it easy to scan and understand
"""

        # Build conversation
        messages = []
        if history:
            for msg in history[-5:]:
                messages.append({
                    "role": msg.get('role', 'user'),
                    "content": [{"text": msg.get('content', '')}]
                })
        
        messages.append({"role": "user", "content": [{"text": prompt}]})
        
        # Call LLM
        try:
            response = self.bedrock.converse(
                modelId=self.model_id,
                system=[{"text": FAR_SYSTEM_PROMPT}],
                messages=messages,
                inferenceConfig={"maxTokens": 4096, "temperature": 0.3}
            )
            
            answer = response['output']['message']['content'][0]['text']
            
            # Don't append sources here - they're handled separately in the response
            
        except Exception as e:
            answer = f"Error generating response: {e}"
        
        # Build sources list
        sources = []
        for r in results[:10]:
            if 'section' in r and r['section']:
                sources.append({
                    'section': r['section'].section_number,
                    'title': r['section'].title,
                    'url': r['section'].official_url,
                    'score': r.get('score', 0)
                })
        
        return {
            'answer': answer,
            'sources': sources,
            'source_links': source_links,
            'method': method
        }
    
    def answer_stream(self, query: str, history: List[Dict] = None) -> Generator:
        """
        Stream answer for SSE response.
        
        Yields:
            JSON-formatted SSE events
        """
        
        # Check for greetings or non-FAR queries BEFORE retrieval
        query_lower = query.lower().strip()
        is_greeting = any(greeting in query_lower for greeting in ['hi', 'hello', 'hey', 'greetings', 'good morning', 'good afternoon', 'good evening', 'hii', 'hiii', 'hey there', 'hi there'])
        is_non_far = (len(query_lower) < 15 and 
                     not any(keyword in query_lower for keyword in ['far', 'dfars', 'contract', 'clause', 'regulation', 'compliance', 'cost', 'allowable', 'audit', 'dcaa', 'government', 'acquisition', 'federal', 'procurement', 'solicitation']))
        
        # Handle greetings immediately without retrieval
        if is_greeting or (is_non_far and not query_lower.endswith('?')):
            greeting_response = """Hello! 👋 I'm your FAR compliance assistant. I can help you with questions about:

• **Federal Acquisition Regulations (FAR)** - Understanding FAR rules and requirements
• **Contract Clauses** - FAR Part 52 clauses and provisions
• **Cost Allowability** - FAR Part 31 cost principles
• **Compliance Requirements** - What contractors need to know
• **Audit Preparation** - DCAA and compliance checklists
• **Document Analysis** - Analyzing contracts, RFPs, and modifications

What would you like to know about FAR today?"""
            
            # Stream greeting response
            chunk_size = 50
            for i in range(0, len(greeting_response), chunk_size):
                chunk = greeting_response[i:i+chunk_size]
                yield f"data: {json.dumps({'type': 'content', 'text': chunk})}\n\n"
            
            yield f"data: {json.dumps({'type': 'sources', 'links': []})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return
        
        # Enhanced multi-step retrieval for actual FAR questions (like analyze feature)
        yield f"data: {json.dumps({'type': 'status', 'message': '🔍 Retrieving FAR content...'})}\n\n"
        
        # Step 1: Primary retrieval
        retrieval_result = self.retrieval.retrieve(query)
        results = retrieval_result['results']
        method = retrieval_result['method']
        source_links = retrieval_result['source_links']
        
        # Step 2: Additional RAG search for comprehensive context (like analyze does)
        additional_results = []
        if method != 'direct' and method != 'direct_part':
            yield f"data: {json.dumps({'type': 'status', 'message': '🧠 Semantic search for related content...'})}\n\n"
            try:
                rag_results = self.retrieval.rag_search(query, top_k=15, part_filter=None)
                additional_results.extend(rag_results[:10])  # Top 10 from RAG
            except Exception as e:
                print(f"RAG search error: {e}")
        
        # Step 3: Find cross-references from retrieved sections
        cross_ref_sections = {}  # Use dict keyed by section number (since FARSection is not hashable)
        for result in results[:5]:  # Check top 5 results
            if 'section' in result and result['section']:
                section = result['section']
                # Get references
                for ref in section.references_out[:3]:  # Top 3 outgoing refs
                    ref_section = self.retrieval.storage.get_section(ref.id)
                    if ref_section and ref_section.section_number not in cross_ref_sections:
                        cross_ref_sections[ref_section.section_number] = ref_section
                for ref in section.references_in[:3]:  # Top 3 incoming refs
                    ref_section = self.retrieval.storage.get_section(ref.id)
                    if ref_section and ref_section.section_number not in cross_ref_sections:
                        cross_ref_sections[ref_section.section_number] = ref_section
        
        # Combine all results
        all_results = results + additional_results + [{'section': s} for s in list(cross_ref_sections.values())[:5]]
        
        # Deduplicate by section number
        seen_sections = set()
        unique_results = []
        for r in all_results:
            section = r.get('section')
            if section:
                if section.section_number not in seen_sections:
                    seen_sections.add(section.section_number)
                    unique_results.append(r)
                    source_links.append(section.official_url)
            else:
                unique_results.append(r)
        
        # Update results
        results = unique_results[:20]  # Limit to top 20
        source_links = list(dict.fromkeys(source_links))  # Remove duplicates
        
        # Send retrieval info
        yield f"data: {json.dumps({'type': 'retrieval', 'method': method, 'count': len(results), 'enhanced': True})}\n\n"
        
        # For direct lookups, stream the comprehensive formatted content
        if method == 'direct' and results:
            section = results[0].get('section')
            if section:
                # Get comprehensive rule information
                rule_info = self._get_comprehensive_rule_info(section)
                answer = self._format_section_response(section, comprehensive=True)
                
                # Collect all source links
                all_source_links = [section.official_url]
                for ref_info in rule_info['outgoing_references']:
                    all_source_links.append(ref_info['section'].official_url)
                for ref_info in rule_info['incoming_references']:
                    all_source_links.append(ref_info['section'].official_url)
                if rule_info['parent_section']:
                    all_source_links.append(rule_info['parent_section'].official_url)
                for child in rule_info['child_sections']:
                    all_source_links.append(child.official_url)
                
                # Stream in chunks
                chunk_size = 100
                for i in range(0, len(answer), chunk_size):
                    chunk = answer[i:i+chunk_size]
                    yield f"data: {json.dumps({'type': 'content', 'text': chunk})}\n\n"
                
                yield f"data: {json.dumps({'type': 'sources', 'links': list(dict.fromkeys(all_source_links))})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return
        
        # For part summaries - enhance with comprehensive RAG and LLM analysis
        if method == 'direct_part' and results:
            part_data = results[0].get('part_summary')
            if part_data:
                part_num = part_data['part']
                
                # Enhanced: Get comprehensive content about this part using RAG
                yield f"data: {json.dumps({'type': 'status', 'message': '🧠 Retrieving comprehensive Part content...'})}\n\n"
                
                # Get key sections from this part for context
                part_sections = []
                try:
                    # Get top sections from this part using RAG
                    rag_results = self.retrieval.rag_search(
                        f"FAR Part {part_num} {part_data.get('title', '')}", 
                        top_k=20, 
                        part_filter=part_num
                    )
                    part_sections.extend(rag_results[:15])
                except Exception as e:
                    print(f"RAG search for part error: {e}")
                
                # Also get some key sections directly
                key_sections = []
                try:
                    for section_id, section_info in list(self.retrieval.storage.sections_lookup.items())[:100]:
                        if section_info.get('part') == part_num:
                            section = self.retrieval.storage.get_section(section_id)
                            if section and section_id not in [r.get('section', {}).section_number if r.get('section') else '' for r in part_sections]:
                                key_sections.append({'section': section})
                                if len(key_sections) >= 10:
                                    break
                except Exception as e:
                    print(f"Error getting key sections: {e}")
                
                # Combine all results
                all_part_results = part_sections + key_sections
                
                # Build comprehensive context
                yield f"data: {json.dumps({'type': 'status', 'message': '📚 Building comprehensive Part overview...'})}\n\n"
                context = self._build_enhanced_context(all_part_results, query=query)
                
                # Generate comprehensive answer using LLM
                yield f"data: {json.dumps({'type': 'status', 'message': '🤖 Generating comprehensive Part overview...'})}\n\n"
                
                part_prompt = f"""You are an expert FAR compliance consultant. Provide a comprehensive overview of FAR Part {part_num} based on the extensive context provided.

**User Question:** {query}

**FAR Part {part_num} Information:**
- **Title**: {part_data.get('title', 'N/A')}
- **Total Sections**: {part_data.get('section_count', 'N/A')}
- **Official Link**: {part_data.get('url', '')}

**Comprehensive FAR Part {part_num} Context:**
{context if context else part_data.get('ai_summary', 'No additional context available.')}

**CRITICAL INSTRUCTIONS - Provide a comprehensive overview:**

## 1. Direct Answer (REQUIRED)
Start with a clear, comprehensive answer about what FAR Part {part_num} is and what it covers (3-5 sentences).

## 2. Overview and Purpose (REQUIRED)
- What is the purpose of this Part?
- What does it regulate?
- Who does it apply to?
- What types of contracts/situations does it cover?

## 3. Key Principles and Concepts (REQUIRED)
- What are the main principles established in this Part?
- What are the key concepts contractors need to understand?
- What are the fundamental rules?

## 4. Important Sections (REQUIRED)
List and briefly describe the most important sections (top 10-15):
- Format: **[FAR X.XXX-X](https://www.acquisition.gov/far/X.XXX-X)**: Brief description
- Focus on sections that contractors most commonly need to know

## 5. Practical Implications (REQUIRED)
- How does this Part affect contractors in practice?
- What actions must contractors take?
- What are the operational impacts?

## 6. When This Applies (REQUIRED)
- What contract types does this Part apply to?
- Are there dollar thresholds?
- Are there exceptions or exemptions?

## 7. Compliance Considerations (REQUIRED)
- What are common compliance issues related to this Part?
- What should contractors watch out for?
- What are audit concerns?

## 8. Related Parts and Sections (RECOMMENDED)
- What other FAR Parts are related?
- What sections cross-reference this Part?

**Formatting:**
- Use markdown headers (##, ###)
- Use bullet points for lists
- Use **bold** for important terms
- Include clickable links to FAR sections
- Be comprehensive but organized

**IMPORTANT:**
- Base your answer on the provided FAR context
- Be specific and detailed
- Make it actionable for contractors
- Include actual FAR section numbers with links
"""
                
                messages = [{"role": "user", "content": [{"text": part_prompt}]}]
                
                try:
                    # Use streaming API
                    response = self.bedrock.converse_stream(
                        modelId=self.model_id,
                        system=[{"text": FAR_SYSTEM_PROMPT}],
                        messages=messages,
                        inferenceConfig={"maxTokens": 4096, "temperature": 0.3}
                    )
                    
                    for event in response['stream']:
                        if 'contentBlockDelta' in event:
                            delta = event['contentBlockDelta'].get('delta', {})
                            if 'text' in delta:
                                yield f"data: {json.dumps({'type': 'content', 'text': delta['text']})}\n\n"
                    
                    # Add section list at the end
                    section_list = self._format_part_section_list(part_data)
                    if section_list:
                        yield f"data: {json.dumps({'type': 'content', 'text': section_list})}\n\n"
                    
                    # Send sources
                    all_source_links = [part_data.get('url', '')]
                    for result in all_part_results[:20]:
                        if 'section' in result and result['section']:
                            all_source_links.append(result['section'].official_url)
                    
                    yield f"data: {json.dumps({'type': 'sources', 'links': list(dict.fromkeys(all_source_links))})}\n\n"
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    return
                    
                except Exception as e:
                    print(f"Error generating part overview: {e}")
                    # Fallback to basic format
                    answer = self._format_part_response(part_data)
                    chunk_size = 100
                    for i in range(0, len(answer), chunk_size):
                        chunk = answer[i:i+chunk_size]
                        yield f"data: {json.dumps({'type': 'content', 'text': chunk})}\n\n"
                    yield f"data: {json.dumps({'type': 'sources', 'links': source_links})}\n\n"
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    return
        
        # For LLM queries, stream the response with enhanced context
        yield f"data: {json.dumps({'type': 'status', 'message': '📚 Building comprehensive context...'})}\n\n"
        context = self._build_enhanced_context(results, query=query)
        
        yield f"data: {json.dumps({'type': 'status', 'message': '🤖 Generating comprehensive answer...'})}\n\n"
        
        # Build conversation history context
        history_context = ""
        if history and len(history) > 0:
            # Get last 3 exchanges for context (6 messages: 3 user + 3 assistant)
            recent_history = history[-6:] if len(history) > 6 else history
            history_context = "\n\n**Previous Conversation Context:**\n"
            for msg in recent_history:
                role = msg.get('role', 'user')
                content = msg.get('content', '')
                if role == 'user':
                    history_context += f"User: {content}\n"
                elif role == 'assistant':
                    # Summarize assistant responses to save tokens
                    history_context += f"Assistant: {content[:200]}...\n" if len(content) > 200 else f"Assistant: {content}\n"
            history_context += "\n**IMPORTANT:** The current question may refer to or build upon the previous conversation. Use the conversation history to understand the context and provide a coherent, contextual answer.\n"
        
        prompt = f"""You are an expert FAR compliance consultant. Answer the user's question comprehensively using the extensive FAR knowledge base context provided below. Make your response visually appealing and easy to read.

{history_context}

**User Question:** {query}

**FAR Knowledge Base Context (Comprehensive):**
{context if context else "No specific FAR context found. Use your knowledge of FAR regulations."}

**CRITICAL INSTRUCTIONS - Create a visually appealing, comprehensive answer:**

## 🎯 Direct Answer

Begin with a clear, specific, and direct answer to the question (2-4 sentences). Be precise and address the question directly. Do NOT be generic. Make it engaging.

---

## 📋 FAR Citations

List ALL relevant FAR sections with clickable links:
- Format: **• [FAR X.XXX-X](https://www.acquisition.gov/far/X.XXX-X)**: Brief description
- Include primary sections AND related sections
- Group by topic if multiple sections apply

---

## ⚖️ Key Requirements

Detail the main requirements, obligations, or provisions:
- What **MUST** contractors do?
- What are the specific obligations?
- What are the mandatory provisions?
- Use bullet points for clarity

---

## 💼 Practical Implications

Explain what this means for contractors in real-world terms:
- How does this affect day-to-day operations?
- What actions must contractors take?
- What are the operational impacts?
- Provide specific examples

---

## 📅 When This Applies

Specify conditions, thresholds, or circumstances:
- Dollar thresholds (if applicable)
- Contract types
- Specific circumstances
- Exceptions or exemptions

---

## 🔗 Related Sections

Mention other FAR sections that are interconnected:
- Cross-references from the context
- Related clauses or provisions
- Supporting regulations
- Format: **• [FAR X.XXX-X](https://www.acquisition.gov/far/X.XXX-X)**: Relationship

---

## 💡 Examples

Provide concrete, practical examples:
- Real-world scenarios
- Common use cases
- Specific situations
- Use bullet points: **• Example:** Description

---

## ⚠️ Compliance Considerations

Highlight compliance risks and important notes:
- Common mistakes to avoid
- Audit concerns
- Risk levels: (High), (Med), or (Low) where appropriate
- Best practices

---

**Formatting Requirements:**
- Use emojis for visual appeal (🎯, 📋, ⚖️, 💼, 📅, 🔗, 💡, ⚠️)
- Use markdown headers: ## for main sections, ### for subsections
- Use horizontal rules (---) between major sections
- Use bullet points (•) for lists
- Use **bold** for important terms, section numbers, and key concepts
- Use *italic* for emphasis
- Include clickable links to ALL FAR sections mentioned
- Use code blocks for specific clause numbers: `52.XXX-X`
- Add spacing between sections for readability

**Quality Standards:**
- Base your answer PRIMARILY on the provided FAR context
- Quote specific text from FAR sections when relevant
- Be comprehensive but organized
- Make it easy to scan and understand
- Be actionable - tell contractors what to DO
- Cite sources extensively

**IMPORTANT:** 
- If the context doesn't fully answer the question, say so clearly
- Always prioritize accuracy over completeness
- Use the exact FAR language when quoting requirements
- Make it visually appealing with proper spacing and formatting
"""

        # Build messages with conversation history
        messages = []
        if history:
            # Include last 5 exchanges (10 messages) for context
            for msg in history[-10:]:
                role = msg.get('role', 'user')
                content = msg.get('content', '')
                if role in ['user', 'assistant']:
                    messages.append({
                        "role": role,
                        "content": [{"text": content}]
                    })
        
        # Add current prompt
        messages.append({"role": "user", "content": [{"text": prompt}]})
        
        try:
            # Use streaming API
            response = self.bedrock.converse_stream(
                modelId=self.model_id,
                system=[{"text": FAR_SYSTEM_PROMPT}],
                messages=messages,
                inferenceConfig={"maxTokens": 4096, "temperature": 0.3}
            )
            
            for event in response['stream']:
                if 'contentBlockDelta' in event:
                    delta = event['contentBlockDelta'].get('delta', {})
                    if 'text' in delta:
                        yield f"data: {json.dumps({'type': 'content', 'text': delta['text']})}\n\n"
            
            # Send sources (don't duplicate in markdown - frontend handles display)
            yield f"data: {json.dumps({'type': 'sources', 'links': list(dict.fromkeys(source_links))})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"


def register_far_v2_routes(app, s3_bucket: str = "usaid-processed-files"):
    """Register FAR v2 routes with Flask app"""
    
    # Initialize agent
    agent = FARAgentV2(
        s3_bucket=s3_bucket,
        s3_prefix="far_v2/",
        pinecone_index="far-hybrid-index"
    )
    
    @app.route('/api/far/v2/chat', methods=['POST'])
    def far_v2_chat():
        """Non-streaming chat endpoint"""
        data = request.get_json()
        query = data.get('message', '')
        history = data.get('history', [])
        
        result = agent.answer(query, history)
        
        return jsonify({
            'success': True,
            'answer': result['answer'],
            'sources': result['sources'],
            'source_links': result['source_links'],
            'method': result['method']
        })
    
    @app.route('/api/far/v2/chat/stream', methods=['POST', 'OPTIONS'])
    def far_v2_chat_stream():
        """Streaming chat endpoint (SSE)"""
        # Handle CORS preflight
        if request.method == 'OPTIONS':
            response = Response()
            response.headers.add('Access-Control-Allow-Origin', '*')
            response.headers.add('Access-Control-Allow-Methods', 'POST, OPTIONS')
            response.headers.add('Access-Control-Allow-Headers', 'Content-Type')
            return response
        
        data = request.get_json()
        query = data.get('message', '') or data.get('query', '')  # Support both 'message' and 'query'
        history = data.get('history', [])
        
        if not query:
            return Response(
                json.dumps({'type': 'error', 'message': 'Query or message is required'}),
                mimetype='application/json',
                status=400,
                headers={
                    'Access-Control-Allow-Origin': '*',
                    'Access-Control-Allow-Methods': 'POST, OPTIONS',
                    'Access-Control-Allow-Headers': 'Content-Type'
                }
            )
        
        return Response(
            stream_with_context(agent.answer_stream(query, history)),
            mimetype='text/event-stream',
            headers={
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'X-Accel-Buffering': 'no',
                'Access-Control-Allow-Origin': '*',
                'Access-Control-Allow-Methods': 'POST, OPTIONS',
                'Access-Control-Allow-Headers': 'Content-Type'
            }
        )
    
    @app.route('/api/far/v2/lookup/<section_number>', methods=['GET'])
    def far_v2_lookup(section_number):
        """Direct section lookup endpoint"""
        section = agent.retrieval.storage.get_section(section_number)
        
        if section:
            return jsonify({
                'success': True,
                'section': section.to_dict()
            })
        else:
            return jsonify({
                'success': False,
                'error': f"Section {section_number} not found"
            }), 404
    
    @app.route('/api/far/v2/search', methods=['POST'])
    def far_v2_search():
        """Search endpoint"""
        data = request.get_json()
        query = data.get('query', '')
        top_k = data.get('top_k', 10)
        
        result = agent.retrieval.retrieve(query, top_k=top_k)
        
        # Serialize sections
        serialized_results = []
        for r in result['results']:
            if 'section' in r and r['section']:
                serialized_results.append({
                    'section': r['section'].to_dict(),
                    'method': r['method'],
                    'score': r.get('score', 0)
                })
        
        return jsonify({
            'success': True,
            'method': result['method'],
            'results': serialized_results,
            'source_links': result['source_links']
        })
    
    @app.route('/api/far/v2/compliance-check', methods=['POST'])
    def far_v2_compliance_check():
        """Comprehensive document compliance checker"""
        data = request.get_json()
        document_text = data.get('document_text', '')
        document_type = data.get('document_type', 'proposal')
        max_sections = data.get('max_sections', 50)
        
        if not document_text:
            return jsonify({
                'success': False,
                'error': 'document_text is required'
            }), 400
        
        try:
            result = agent.compliance_checker.check_document_compliance(
                document_text=document_text,
                document_type=document_type,
                max_sections=max_sections
            )
            
            return jsonify({
                'success': True,
                **result
            })
        except Exception as e:
            return jsonify({
                'success': False,
                'error': str(e)
            }), 500
    
    @app.route('/api/far/v2/analyze/stream', methods=['POST', 'OPTIONS'])
    def far_v2_analyze_stream():
        """Enhanced document analysis with multi-step progress and verification (SSE)"""
        from flask import Response, stream_with_context
        
        # Handle CORS preflight
        if request.method == 'OPTIONS':
            response = Response()
            response.headers.add('Access-Control-Allow-Origin', '*')
            response.headers.add('Access-Control-Allow-Methods', 'POST, OPTIONS')
            response.headers.add('Access-Control-Allow-Headers', 'Content-Type')
            return response
        
        try:
            data = request.get_json() or {}
            document_text = data.get('document_text', '')
        except Exception as e:
            def generate_error():
                yield f"data: {json.dumps({'type': 'error', 'message': f'Invalid JSON: {str(e)}'})}\n\n"
            return Response(
                stream_with_context(generate_error()),
                mimetype='text/event-stream',
                headers={
                    'Cache-Control': 'no-cache',
                    'X-Accel-Buffering': 'no',
                    'Access-Control-Allow-Origin': '*',
                    'Access-Control-Allow-Methods': 'POST, OPTIONS',
                    'Access-Control-Allow-Headers': 'Content-Type'
                }
            )
        
        def generate():
            if not document_text:
                yield f"data: {json.dumps({'type': 'error', 'message': 'document_text is required'})}\n\n"
                return
            import time
            start_time = time.time()
            
            try:
                TOTAL_STEPS = 14  # More comprehensive process
                
                # Step 1: Document Text Validation
                yield f"data: {json.dumps({'type': 'step', 'step': 1, 'total_steps': TOTAL_STEPS, 'title': 'Validating Document', 'status': 'in_progress', 'message': 'Checking document format and content...'})}\n\n"
                time.sleep(0.1)  # Small delay for UI update
                
                if not document_text or len(document_text.strip()) < 100:
                    yield f"data: {json.dumps({'type': 'error', 'message': 'Document text is too short or empty'})}\n\n"
                    return
                
                doc_length = len(document_text)
                doc_word_count = len(document_text.split())
                yield f"data: {json.dumps({'type': 'step', 'step': 1, 'total_steps': TOTAL_STEPS, 'title': 'Validating Document', 'status': 'completed', 'message': f'Document validated ({doc_length:,} characters, {doc_word_count:,} words)'})}\n\n"
                
                # Step 2: Contract Type Identification
                yield f"data: {json.dumps({'type': 'step', 'step': 2, 'total_steps': TOTAL_STEPS, 'title': 'Identifying Contract Type', 'status': 'in_progress', 'message': 'Analyzing document to determine contract type...'})}\n\n"
                
                contract_type = agent.document_analyzer._identify_contract_type(document_text)
                yield f"data: {json.dumps({'type': 'step', 'step': 2, 'total_steps': TOTAL_STEPS, 'title': 'Identifying Contract Type', 'status': 'completed', 'message': f'Contract type identified: {contract_type}'})}\n\n"
                
                # Step 3: Systematic FAR Reference Extraction
                yield f"data: {json.dumps({'type': 'step', 'step': 3, 'total_steps': TOTAL_STEPS, 'title': 'Extracting FAR References', 'status': 'in_progress', 'message': 'Scanning document for FAR clauses, sections, and parts using regex patterns...'})}\n\n"
                
                references = agent.document_analyzer.extract_far_references(document_text)
                clauses_count = len(references['clauses'])
                sections_count = len(references['sections'])
                parts_count = len(references['parts'])
                dfars_count = len(references['dfars_clauses'])
                
                yield f"data: {json.dumps({'type': 'step', 'step': 3, 'total_steps': TOTAL_STEPS, 'title': 'Extracting FAR References', 'status': 'completed', 'message': f'Found {clauses_count} clauses, {sections_count} sections, {parts_count} parts, {dfars_count} DFARS clauses'})}\n\n"
                
                # Step 4: Fetch Clause Details
                yield f"data: {json.dumps({'type': 'step', 'step': 4, 'total_steps': TOTAL_STEPS, 'title': 'Fetching Clause Details', 'status': 'in_progress', 'message': f'Retrieving titles and URLs for {clauses_count} clauses from database...'})}\n\n"
                
                clauses_with_details = []
                for i, clause in enumerate(references['clauses'], 1):
                    clause_info = agent.document_analyzer.get_clause_details(clause)
                    clauses_with_details.append({
                        'clause': clause,
                        'title': clause_info.get('title', f'FAR {clause}'),
                        'url': clause_info.get('url', f'https://www.acquisition.gov/far/{clause}'),
                        'found': clause_info.get('found', False)
                    })
                    if i % 20 == 0:
                        yield f"data: {json.dumps({'type': 'progress', 'current': i, 'total': clauses_count, 'message': f'Processed {i}/{clauses_count} clauses'})}\n\n"
                
                yield f"data: {json.dumps({'type': 'step', 'step': 4, 'total_steps': TOTAL_STEPS, 'title': 'Fetching Clause Details', 'status': 'completed', 'message': f'Retrieved details for {len(clauses_with_details)} clauses'})}\n\n"
                
                # Step 5: Organize and Categorize
                yield f"data: {json.dumps({'type': 'step', 'step': 5, 'total_steps': TOTAL_STEPS, 'title': 'Organizing Clauses', 'status': 'in_progress', 'message': 'Grouping clauses by category and building summary...'})}\n\n"
                
                clauses_by_category = {}
                for c in clauses_with_details:
                    category = c['clause'].rsplit('-', 1)[0] if '-' in c['clause'] else c['clause']
                    if category not in clauses_by_category:
                        clauses_by_category[category] = []
                    clauses_by_category[category].append(c)
                
                clauses_summary = f"ALL {clauses_count} FAR Clauses Found:\n\n"
                for category in sorted(clauses_by_category.keys()):
                    clauses_summary += f"{category} ({len(clauses_by_category[category])} clauses): "
                    clauses_summary += ", ".join([c['clause'] for c in clauses_by_category[category]]) + "\n"
                
                yield f"data: {json.dumps({'type': 'step', 'step': 5, 'total_steps': TOTAL_STEPS, 'title': 'Organizing Clauses', 'status': 'completed', 'message': f'Organized into {len(clauses_by_category)} categories'})}\n\n"
                
                # Step 6: Detect Missing Requirements (Rule-Based)
                yield f"data: {json.dumps({'type': 'step', 'step': 6, 'total_steps': TOTAL_STEPS, 'title': 'Detecting Missing Requirements', 'status': 'in_progress', 'message': 'Checking for missing clauses based on contract type and FAR requirements...'})}\n\n"
                
                analysis = agent.document_analyzer.analyze_document_comprehensive(document_text)
                missing_requirements = analysis.get('missing_requirements', [])
                missing_count = len(missing_requirements)
                
                yield f"data: {json.dumps({'type': 'step', 'step': 6, 'total_steps': TOTAL_STEPS, 'title': 'Detecting Missing Requirements', 'status': 'completed', 'message': f'Detected {missing_count} potentially missing requirements'})}\n\n"
                
                # Step 7: Retrieve Missing Clauses Content
                yield f"data: {json.dumps({'type': 'step', 'step': 7, 'total_steps': TOTAL_STEPS, 'title': 'Retrieving Missing Clauses Content', 'status': 'in_progress', 'message': 'Fetching actual FAR clause text for missing clauses...'})}\n\n"
                
                # Build missing requirements context
                found_clause_nums = {c['clause'] for c in clauses_with_details}
                contract_type_lower = contract_type.lower()
                
                missing_context = ""
                if missing_requirements and len(missing_requirements) > 0:
                    missing_context = f"\n\n⚠️ POTENTIALLY MISSING REQUIREMENTS DETECTED BY SYSTEM:\n"
                    for req in missing_requirements:
                        missing_context += f"- {req.get('reference', req.get('requirement', 'Unknown'))}: {req.get('reason', '')} (Severity: {req.get('severity', 'medium')})\n"
                else:
                    missing_context = "\n\n✅ SYSTEM CHECK: All standard required clauses for this contract type appear to be present."
                
                standard_required = []
                if 'cost' in contract_type_lower:
                    standard_required.extend([
                        ('52.216-7', 'Allowable Cost and Payment - Required for cost-reimbursement contracts'),
                        ('52.216-8', 'Fixed Fee - Required for cost-plus-fixed-fee contracts'),
                        ('52.232-20', 'Limitation of Cost - Required for cost-reimbursement contracts'),
                    ])
                if 'fixed' in contract_type_lower and 'cost' not in contract_type_lower:
                    standard_required.extend([
                        ('52.232-1', 'Payments - Required for fixed-price contracts'),
                        ('52.243-1', 'Changes - Fixed Price - Required for fixed-price contracts'),
                    ])
                
                missing_clauses_list = []
                for clause_num, reason in standard_required:
                    if clause_num not in found_clause_nums:
                        missing_clauses_list.append(f"- {clause_num}: {reason}")
                
                if missing_clauses_list:
                    missing_context += "\n\n⚠️ STANDARD REQUIRED CLAUSES NOT FOUND:\n"
                    missing_context += "\n".join(missing_clauses_list)
                
                # Always retrieve content for missing clauses
                missing_clause_nums = set()
                if missing_requirements:
                    for req in missing_requirements:
                        if req.get('type') == 'clause':
                            missing_clause_nums.add(req.get('reference'))
                
                # Add standard required clauses that might be missing
                for clause_num, _ in standard_required:
                    if clause_num not in found_clause_nums:
                        missing_clause_nums.add(clause_num)
                
                # Retrieve content for missing clauses
                missing_clauses_content = {}
                for clause_num in missing_clause_nums:
                    section = agent.retrieval.storage.get_section(clause_num)
                    if section:
                        missing_clauses_content[clause_num] = {
                            'title': section.title,
                            'content': section.full_text[:3000],  # First 3000 chars
                            'url': section.official_url
                        }
                
                yield f"data: {json.dumps({'type': 'step', 'step': 7, 'total_steps': TOTAL_STEPS, 'title': 'Retrieving Missing Clauses Content', 'status': 'completed', 'message': f'Retrieved content for {len(missing_clauses_content)} missing clauses'})}\n\n"
                
                # Step 8: Retrieve Key Found Clauses Content
                yield f"data: {json.dumps({'type': 'step', 'step': 8, 'total_steps': TOTAL_STEPS, 'title': 'Retrieving Key Clauses Content', 'status': 'in_progress', 'message': 'Fetching content for critical clauses (cost reimbursement, payment, audit)...'})}\n\n"
                
                # Identify key found clauses to retrieve (cost reimbursement, payment, audit, etc.)
                key_categories = ['52.216', '52.232', '52.215', '52.203', '52.243', '52.242', '52.249']
                key_found_clauses = []
                for clause in clauses_with_details:
                    category = clause['clause'].rsplit('-', 1)[0] if '-' in clause['clause'] else clause['clause']
                    if category in key_categories:
                        key_found_clauses.append(clause['clause'])
                
                # Limit to top 15 key clauses to avoid prompt bloat
                key_found_clauses = key_found_clauses[:15]
                
                # Retrieve content for key found clauses
                key_clauses_content = {}
                for clause_num in key_found_clauses:
                    section = agent.retrieval.storage.get_section(clause_num)
                    if section:
                        key_clauses_content[clause_num] = {
                            'title': section.title,
                            'content': section.full_text[:2000],  # First 2000 chars for found clauses
                            'url': section.official_url
                        }
                
                yield f"data: {json.dumps({'type': 'step', 'step': 8, 'total_steps': TOTAL_STEPS, 'title': 'Retrieving Key Clauses Content', 'status': 'completed', 'message': f'Retrieved content for {len(key_clauses_content)} key clauses'})}\n\n"
                
                # Step 9: Semantic Search for Related Clauses (RAG)
                yield f"data: {json.dumps({'type': 'step', 'step': 9, 'total_steps': TOTAL_STEPS, 'title': 'Finding Related Clauses', 'status': 'in_progress', 'message': 'Using semantic search to find related FAR clauses...'})}\n\n"
                
                # Use RAG to find related clauses based on document content
                doc_summary = f"{contract_type} contract with {clauses_count} FAR clauses. " + document_text[:500]
                rag_results = agent.retrieval.rag_search(doc_summary, top_k=5)
                
                # Extract related clauses from RAG results
                related_clauses_content = {}
                for result in rag_results[:5]:  # Top 5 related
                    section_obj = result.get('section')
                    if section_obj:
                        clause_num = section_obj.section_number
                        if clause_num and clause_num not in key_clauses_content and clause_num not in missing_clauses_content:
                            related_clauses_content[clause_num] = {
                                'title': section_obj.title,
                                'content': section_obj.full_text[:1500],  # First 1500 chars
                                'url': section_obj.official_url,
                                'relevance_score': result.get('score', 0)
                            }
                    elif result.get('section_number'):
                        # Fallback for results without section object
                        clause_num = result.get('section_number')
                        if clause_num and clause_num not in key_clauses_content and clause_num not in missing_clauses_content:
                            section = agent.retrieval.storage.get_section(clause_num)
                            if section:
                                related_clauses_content[clause_num] = {
                                    'title': section.title,
                                    'content': section.full_text[:1500],
                                    'url': section.official_url,
                                    'relevance_score': result.get('score', 0)
                                }
                
                yield f"data: {json.dumps({'type': 'step', 'step': 9, 'total_steps': TOTAL_STEPS, 'title': 'Finding Related Clauses', 'status': 'completed', 'message': f'Found {len(related_clauses_content)} semantically related clauses'})}\n\n"
                
                # Step 10: Cross-Reference Analysis
                yield f"data: {json.dumps({'type': 'step', 'step': 10, 'total_steps': TOTAL_STEPS, 'title': 'Cross-Reference Analysis', 'status': 'in_progress', 'message': 'Checking clause dependencies and cross-references...'})}\n\n"
                
                # Check for clause dependencies (e.g., if 52.215-14 present, should have 52.215-2)
                cross_ref_issues = []
                found_clause_set = set([c['clause'] for c in clauses_with_details])
                
                # Check audit clause dependencies
                if '52.215-14' in found_clause_set and '52.215-2' not in found_clause_set:
                    cross_ref_issues.append('52.215-14 found but 52.215-2 missing (should be present together)')
                
                # Check small business dependencies
                if ('52.219-8' in found_clause_set or '52.219-9' in found_clause_set) and 'subcontracting plan' not in document_text.lower():
                    cross_ref_issues.append('Small business clauses found but subcontracting plan not mentioned')
                
                cross_ref_status = 'No issues found' if len(cross_ref_issues) == 0 else f'Found {len(cross_ref_issues)} dependency issues'
                yield f"data: {json.dumps({'type': 'step', 'step': 10, 'total_steps': TOTAL_STEPS, 'title': 'Cross-Reference Analysis', 'status': 'completed', 'message': cross_ref_status})}\n\n"
                
                # Step 11: Compliance Scoring
                yield f"data: {json.dumps({'type': 'step', 'step': 11, 'total_steps': TOTAL_STEPS, 'title': 'Calculating Compliance Score', 'status': 'in_progress', 'message': 'Computing compliance score based on found and missing clauses...'})}\n\n"
                
                # Calculate compliance score
                total_required = len(standard_required) + len(missing_clause_nums)
                found_required = sum(1 for clause_num, _ in standard_required if clause_num in found_clause_nums)
                compliance_score = (found_required / total_required * 100) if total_required > 0 else 100.0
                
                # Adjust score based on missing requirements
                if missing_requirements:
                    high_severity_missing = sum(1 for req in missing_requirements if req.get('severity') == 'high')
                    medium_severity_missing = sum(1 for req in missing_requirements if req.get('severity') == 'medium')
                    compliance_score -= (high_severity_missing * 10 + medium_severity_missing * 5)
                    compliance_score = max(0, compliance_score)
                
                compliance_level = 'Excellent' if compliance_score >= 90 else 'Good' if compliance_score >= 75 else 'Fair' if compliance_score >= 60 else 'Poor'
                
                yield f"data: {json.dumps({'type': 'step', 'step': 11, 'total_steps': TOTAL_STEPS, 'title': 'Calculating Compliance Score', 'status': 'completed', 'message': f'Compliance score: {compliance_score:.1f}% ({compliance_level})'})}\n\n"
                
                # Step 12: LLM Analysis
                yield f"data: {json.dumps({'type': 'step', 'step': 12, 'total_steps': TOTAL_STEPS, 'title': 'Generating Compliance Analysis', 'status': 'in_progress', 'message': 'Calling AI model for comprehensive analysis with RAG-retrieved clause content (this may take 30-60 seconds)...'})}\n\n"
                
                import boto3
                bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
                region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
                model_id = f"{region_prefix}.amazon.nova-pro-v1:0"
                
                all_found_clauses_list = sorted([c['clause'] for c in clauses_with_details])
                clauses_chunk1 = ', '.join(all_found_clauses_list[:50])
                clauses_chunk2 = ', '.join(all_found_clauses_list[50:100]) if len(all_found_clauses_list) > 50 else ''
                clauses_chunk3 = ', '.join(all_found_clauses_list[100:]) if len(all_found_clauses_list) > 100 else ''
                
                found_clauses_reference = f"""COMPLETE LIST OF ALL {len(all_found_clauses_list)} CLAUSES FOUND IN DOCUMENT:
{clauses_chunk1}
{clauses_chunk2 if clauses_chunk2 else ''}
{clauses_chunk3 if clauses_chunk3 else ''}

⚠️ CRITICAL: Before identifying ANY clause as missing, verify it is NOT in the list above."""
                
                # Build FAR clause content section for prompt
                far_content_section = ""
                
                # Add key found clauses content
                if key_clauses_content:
                    far_content_section += "\n\n📋 KEY FAR CLAUSES FOUND IN DOCUMENT (with actual clause text from RAG):\n\n"
                    for clause_num, clause_data in sorted(key_clauses_content.items()):
                        far_content_section += f"**{clause_num}: {clause_data['title']}**\n"
                        far_content_section += f"Content: {clause_data['content']}\n"
                        far_content_section += f"URL: {clause_data['url']}\n\n"
                
                # Add missing clauses content
                if missing_clauses_content:
                    far_content_section += "\n\n⚠️ MISSING FAR CLAUSES (with actual clause text from RAG to explain what's missing):\n\n"
                    for clause_num, clause_data in sorted(missing_clauses_content.items()):
                        far_content_section += f"**{clause_num}: {clause_data['title']}**\n"
                        far_content_section += f"Content: {clause_data['content']}\n"
                        far_content_section += f"URL: {clause_data['url']}\n"
                        far_content_section += f"⚠️ This clause is MISSING from the document but should be present.\n\n"
                
                # Add related clauses from RAG
                if related_clauses_content:
                    far_content_section += "\n\n🔍 RELATED FAR CLAUSES (semantically related to document content via RAG):\n\n"
                    for clause_num, clause_data in sorted(related_clauses_content.items(), key=lambda x: x[1].get('relevance_score', 0), reverse=True):
                        far_content_section += f"**{clause_num}: {clause_data['title']}** (Relevance Score: {clause_data.get('relevance_score', 0):.2f})\n"
                        far_content_section += f"Content: {clause_data['content']}\n"
                        far_content_section += f"URL: {clause_data['url']}\n\n"
                
                prompt = f"""Analyze this government contract document. I've systematically extracted ALL {clauses_count} FAR clauses and retrieved actual FAR clause content using RAG (Retrieval Augmented Generation).

Document Type: {contract_type}
Compliance Score: {compliance_score:.1f}% ({compliance_level})

{found_clauses_reference}

Clauses Found (organized by category):
{clauses_summary}
{missing_context}
{far_content_section}

Document Content (first 15000 chars):
{document_text[:15000]}

Provide a comprehensive compliance analysis with:

1. **Document Overview** (contract type, agency, key dates, ceiling price)

2. **FAR Clauses Summary** - Note: All {clauses_count} clauses are already listed in the systematic extraction above. In this section, provide a brief summary of key clause categories (e.g., Cost Reimbursement clauses 52.216-X, Payment clauses 52.232-X, Labor Standards 52.222-X) and their overall importance, but DO NOT repeat the full detailed list of all individual clauses.

3. **⚠️ MISSING REQUIREMENTS ANALYSIS** (CRITICAL - THIS IS THE MOST IMPORTANT SECTION):
   You MUST include this section in your response. Based on the contract type ({contract_type}) and standard FAR requirements:
   
   a) **Missing FAR Clauses:**
      - ⚠️ CRITICAL: Check the "COMPLETE LIST OF ALL CLAUSES FOUND" above BEFORE identifying any clause as missing
      - DO NOT list clauses that are already in the found list above
      - Examples: If 52.232-20, 52.231-71, or 52.231-72 appear in the found list, they are NOT missing
      - Compare against standard FAR requirements for {contract_type} contracts
      - Identify ONLY clauses that SHOULD be present but are NOT in the found list above
      - For EACH missing clause, provide COMPREHENSIVE DETAILED information:
        * **Clause Number and Full Title** (e.g., "52.215-2: Audit and Records - Negotiation")
        * **Why it's Required**: Detailed explanation of why this clause is required for this specific contract type, including FAR references
        * **What the Clause Does**: Use the actual clause content provided above (in the "MISSING FAR CLAUSES" section) to provide a comprehensive explanation of the clause's purpose, requirements, contractor obligations, and government rights. Reference the actual clause text, not just general knowledge.
        * **Risk Level**: [High/Medium/Low] with detailed justification explaining why this risk level was assigned
        * **Impact if Missing**: Provide specific consequences in these categories:
          - Financial: Specific financial risks (cost overruns, unallowable costs, payment issues, etc.)
          - Legal: Legal/compliance risks (violations, penalties, contract disputes, etc.)
          - Audit: Audit and documentation risks (DCAA issues, record-keeping problems, etc.)
          - Operational: Operational and process risks (workflow issues, change management problems, etc.)
        * **When it Should be Included**: Specific conditions, thresholds, or circumstances that trigger this clause requirement per FAR
        * **Recommended Action**: Specific steps to address the missing clause, including:
          - Who should take action (contracting officer, contractor, etc.)
          - What needs to be done (add clause, modify contract, etc.)
          - Timeline considerations (immediate, before contract execution, etc.)
          - Any prerequisites or dependencies
      - Common potentially missing clauses for {contract_type} contracts (check if present first):
        * Cost-reimbursement: 52.216-7 (Allowable Cost), 52.216-8 (Fixed Fee), 52.232-20 (Limitation of Cost)
        * Fixed-price: 52.232-1 (Payments), 52.243-1 (Changes)
        * All contracts: 52.203-3 (Gratuities), 52.203-5 (Covenant Against Contingent Fees), 52.215-2 (Audit)
      - If a clause is in the found list above, explicitly state it is PRESENT, not missing
   
   b) **Incomplete Requirements:**
      - Are there references to requirements (e.g., "per FAR Part 31") without the actual clause?
      - Are there mentions of certifications or documentation that should have specific clauses?
      - Any gaps in required clauses for this contract type?
      - For each incomplete requirement, provide:
        * What requirement is referenced but not fully specified
        * What clause(s) should be included to complete the requirement
        * Why the specific clause is needed
        * Impact of the incompleteness (what problems could arise)
        * Recommended action to complete the requirement
   
   c) **Standard Requirements Not Found:**
      - Compare against FAR Part 52 standard clauses for {contract_type} contracts
      - Identify mandatory clauses that are typically required but missing
      - For each, explain:
        * Why it's standard for this contract type
        * What it covers and protects
        * When it's typically required
        * Impact of its absence
   
   **FORMAT THIS SECTION AS:**
   ### ⚠️ Missing Requirements Analysis
   
   **Missing FAR Clauses:**
   
   For each missing clause, use this detailed format:
   
   - **52.XXX-X: [Full Clause Title]**
     - **Why Required**: [Detailed explanation of why this clause is required for this contract type, including FAR part/subpart references]
     - **What It Does**: [Comprehensive explanation of the clause's purpose, requirements, contractor obligations, government rights, and key provisions]
     - **Risk Level**: [High/Medium/Low] - [Detailed justification for the risk level, explaining the severity and likelihood of issues]
     - **Impact if Missing**: 
       * **Financial**: [Specific financial risks - cost overruns, unallowable costs, payment disputes, etc.]
       * **Legal**: [Legal/compliance risks - violations, penalties, contract disputes, termination risks, etc.]
       * **Audit**: [Audit and documentation risks - DCAA issues, record-keeping problems, audit findings, etc.]
       * **Operational**: [Operational and process risks - workflow issues, change management problems, communication gaps, etc.]
     - **When Required**: [Specific conditions, thresholds, dollar amounts, or circumstances that trigger this clause requirement per FAR]
     - **Recommended Action**: [Specific steps to add this clause, including who should take action, what needs to be done, timeline, and any prerequisites]
   
   - OR state: "✅ All standard required clauses for {contract_type} contracts are present."
   
   **Incomplete Requirements:**
   - [For each incomplete requirement, provide detailed explanation of what's missing, why it matters, and how to fix it]
   - OR state: "✅ No incomplete requirements detected."
   
   **Standard Requirements Not Found:**
   - [For each standard requirement, explain why it's standard, what it covers, and what the impact of absence is]
   - OR state: "✅ All standard requirements are present."
   
   **IMPORTANT:** Even if you find NO missing requirements, you MUST still include this section and explicitly state that all requirements are present. Be extremely detailed, specific, and comprehensive in your analysis. This is the most critical section for compliance.

4. **Compliance Obligations Summary** - What the contractor MUST do

5. **Cost/Pricing Requirements** - Applicable cost principles and pricing requirements

6. **Risk Assessment** - High and moderate risks, including risks from missing requirements

7. **Recommended Actions** - Immediate steps, including addressing any missing requirements

IMPORTANT: 
- List ALL {clauses_count} clauses found
- CRITICALLY analyze what's MISSING - this is essential for compliance
- Be specific about missing clause numbers and why they should be present"""

                try:
                    response = bedrock.converse(
                        modelId=model_id,
                        messages=[{"role": "user", "content": [{"text": prompt}]}],
                        system=[{"text": FAR_SYSTEM_PROMPT}],
                        inferenceConfig={"maxTokens": 10000, "temperature": 0.2}
                    )
                    
                    llm_analysis = response['output']['message']['content'][0]['text']
                    yield f"data: {json.dumps({'type': 'step', 'step': 12, 'total_steps': TOTAL_STEPS, 'title': 'Generating Compliance Analysis', 'status': 'completed', 'message': 'AI analysis complete'})}\n\n"
                except Exception as e:
                    yield f"data: {json.dumps({'type': 'step', 'step': 12, 'total_steps': TOTAL_STEPS, 'title': 'Generating Compliance Analysis', 'status': 'error', 'message': f'LLM error: {str(e)}'})}\n\n"
                    llm_analysis = f"""## Document Analysis

**Contract Type:** {contract_type}
**Total FAR Clauses Found:** {clauses_count}
**Compliance Score:** {compliance_score:.1f}% ({compliance_level})

### All FAR Clauses Identified

The document contains {clauses_count} FAR clauses. For detailed compliance requirements for each clause, please refer to the official FAR at https://www.acquisition.gov/far.

**Clauses by Category:**
{chr(10).join([f"- {cat}: {len(clauses)} clauses" for cat, clauses in clauses_by_category.items()])}

### Compliance Obligations

This contract requires compliance with all {clauses_count} incorporated FAR clauses."""
                
                # Step 13: Verification
                yield f"data: {json.dumps({'type': 'step', 'step': 13, 'total_steps': TOTAL_STEPS, 'title': 'Verifying Analysis', 'status': 'in_progress', 'message': 'Cross-checking results for accuracy and completeness...'})}\n\n"
                
                verification_results = {
                    'clause_count_match': len(clauses_with_details) == clauses_count,
                    'all_clauses_have_details': all(c.get('title') for c in clauses_with_details),
                    'missing_requirements_detected': len(missing_requirements) > 0,
                    'contract_type_identified': bool(contract_type),
                    'llm_analysis_complete': bool(llm_analysis and len(llm_analysis) > 100),
                    'rag_content_retrieved': len(key_clauses_content) > 0 or len(missing_clauses_content) > 0,
                    'compliance_score_calculated': compliance_score >= 0,
                    'cross_references_checked': True,
                    'issues': []
                }
                
                if not verification_results['clause_count_match']:
                    verification_results['issues'].append('Clause count mismatch between extraction and details')
                
                if not verification_results['all_clauses_have_details']:
                    missing_details = [c['clause'] for c in clauses_with_details if not c.get('title')]
                    verification_results['issues'].append(f'{len(missing_details)} clauses missing titles')
                
                if not verification_results['llm_analysis_complete']:
                    verification_results['issues'].append('LLM analysis appears incomplete')
                
                if not verification_results['rag_content_retrieved']:
                    verification_results['issues'].append('No RAG content retrieved')
                
                verification_status = 'passed' if len(verification_results['issues']) == 0 else 'warning'
                verification_message = 'All checks passed' if verification_status == 'passed' else f"Found {len(verification_results['issues'])} minor issues"
                
                yield f"data: {json.dumps({'type': 'step', 'step': 13, 'total_steps': TOTAL_STEPS, 'title': 'Verifying Analysis', 'status': 'completed', 'message': verification_message, 'verification': verification_results})}\n\n"
                
                # Step 14: Finalizing Results
                yield f"data: {json.dumps({'type': 'step', 'step': 14, 'total_steps': TOTAL_STEPS, 'title': 'Finalizing Results', 'status': 'in_progress', 'message': 'Preparing comprehensive final report...'})}\n\n"
                
                total_time = time.time() - start_time
                
                final_result = {
                    'success': True,
                    'analysis': llm_analysis,
                    'systematic_extraction': {
                        'total_clauses': clauses_count,
                        'total_sections': sections_count,
                        'total_parts': parts_count,
                        'total_dfars': dfars_count,
                        'contract_type': contract_type,
                        'clauses_list': [c['clause'] for c in clauses_with_details],
                        'clauses_with_details': clauses_with_details,
                        'clauses_by_category': {k: [{'clause': c['clause'], 'title': c['title'], 'url': c['url']} 
                                                     for c in v] for k, v in clauses_by_category.items()},
                        'missing_requirements': missing_requirements
                    },
                    'compliance_metrics': {
                        'compliance_score': round(compliance_score, 1),
                        'compliance_level': compliance_level,
                        'missing_clauses_count': len(missing_clause_nums),
                        'found_required_count': found_required,
                        'total_required_count': total_required,
                        'cross_reference_issues': cross_ref_issues
                    },
                    'rag_retrieval': {
                        'key_clauses_retrieved': len(key_clauses_content),
                        'missing_clauses_retrieved': len(missing_clauses_content),
                        'related_clauses_found': len(related_clauses_content)
                    },
                    'verification': verification_results,
                    'document_length': doc_length,
                    'document_word_count': doc_word_count,
                    'processing_time': round(total_time, 2)
                }
                
                yield f"data: {json.dumps({'type': 'step', 'step': 14, 'total_steps': TOTAL_STEPS, 'title': 'Finalizing Results', 'status': 'completed', 'message': f'Analysis complete in {total_time:.1f}s - Compliance Score: {compliance_score:.1f}%'})}\n\n"
                yield f"data: {json.dumps({'type': 'result', 'result': final_result})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                
            except Exception as e:
                import traceback
                error_trace = traceback.format_exc()
                yield f"data: {json.dumps({'type': 'error', 'message': str(e), 'traceback': error_trace})}\n\n"
        
        return Response(
            stream_with_context(generate()),
            mimetype='text/event-stream',
            headers={
                'Cache-Control': 'no-cache',
                'X-Accel-Buffering': 'no',
                'Access-Control-Allow-Origin': '*',
                'Access-Control-Allow-Methods': 'POST, OPTIONS',
                'Access-Control-Allow-Headers': 'Content-Type'
            }
        )
    
    @app.route('/api/far/v2/analyze', methods=['POST'])
    def far_v2_analyze():
        """Legacy endpoint - redirects to streaming version"""
        return jsonify({
            'success': False,
            'error': 'This endpoint is deprecated. Please use /api/far/v2/analyze/stream'
        }), 410
        
        try:
            print(f"\n{'='*60}")
            print(f"📄 Starting document analysis")
            print(f"{'='*60}")
            
            # Step 1: Systematic extraction of all FAR references
            print("Step 1: Extracting FAR references...")
            analysis = agent.document_analyzer.analyze_document_comprehensive(document_text)
            print(f"✅ Extraction complete in {time.time() - start_time:.1f}s")
            
            # Step 2: Generate comprehensive report using LLM
            import boto3
            bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
            region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
            model_id = f"{region_prefix}.amazon.nova-pro-v1:0"
            
            # Build clause details structure (use already fetched data, no additional S3 calls)
            clauses_with_details = []
            print(f"   Building clause details structure...")
            for clause_info in analysis['clauses']:
                clauses_with_details.append({
                    'clause': clause_info['clause'],
                    'title': clause_info.get('title', f'FAR {clause_info["clause"]}'),
                    'url': clause_info.get('url', f'https://www.acquisition.gov/far/{clause_info["clause"]}'),
                    'found': clause_info.get('found', False)
                })
            print(f"   ✅ Built details for {len(clauses_with_details)} clauses")
            
            # Group clauses by category for better organization
            clauses_by_category = {}
            for c in clauses_with_details:
                # Extract category from clause number (e.g., 52.216-7 -> 52.216)
                category = c['clause'].rsplit('-', 1)[0] if '-' in c['clause'] else c['clause']
                if category not in clauses_by_category:
                    clauses_by_category[category] = []
                clauses_by_category[category].append(c)
            
            # Build organized clauses summary (optimized - just list, no content previews)
            clauses_summary = f"ALL {analysis['total_clauses_found']} FAR Clauses Found:\n\n"
            for category in sorted(clauses_by_category.keys()):
                clauses_summary += f"{category} ({len(clauses_by_category[category])} clauses): "
                clauses_summary += ", ".join([c['clause'] for c in clauses_by_category[category]]) + "\n"
            
            print(f"   Generating LLM analysis for {analysis['total_clauses_found']} clauses...")
            
            # Build missing requirements context from systematic analysis
            missing_context = ""
            if analysis.get('missing_requirements') and len(analysis['missing_requirements']) > 0:
                missing_context = f"\n\n⚠️ POTENTIALLY MISSING REQUIREMENTS DETECTED BY SYSTEM:\n"
                for req in analysis['missing_requirements']:
                    missing_context += f"- {req.get('reference', req.get('requirement', 'Unknown'))}: {req.get('reason', '')} (Severity: {req.get('severity', 'medium')})\n"
            else:
                missing_context = "\n\n✅ SYSTEM CHECK: All standard required clauses for this contract type appear to be present."
            
            # Also check for common missing clauses based on contract type
            found_clause_nums = {c['clause'] for c in clauses_with_details}
            contract_type_lower = analysis['contract_type'].lower()
            
            # Standard required clauses by contract type
            standard_required = []
            if 'cost' in contract_type_lower:
                standard_required.extend([
                    ('52.216-7', 'Allowable Cost and Payment - Required for cost-reimbursement contracts'),
                    ('52.216-8', 'Fixed Fee - Required for cost-plus-fixed-fee contracts'),
                    ('52.232-20', 'Limitation of Cost - Required for cost-reimbursement contracts'),
                ])
            if 'fixed' in contract_type_lower and 'cost' not in contract_type_lower:
                standard_required.extend([
                    ('52.232-1', 'Payments - Required for fixed-price contracts'),
                    ('52.243-1', 'Changes - Fixed Price - Required for fixed-price contracts'),
                ])
            
            missing_clauses_list = []
            for clause_num, reason in standard_required:
                if clause_num not in found_clause_nums:
                    missing_clauses_list.append(f"- {clause_num}: {reason}")
            
            if missing_clauses_list:
                missing_context += "\n\n⚠️ STANDARD REQUIRED CLAUSES NOT FOUND:\n"
                missing_context += "\n".join(missing_clauses_list)
            
            # Build a complete list of all found clause numbers for the LLM to reference
            all_found_clauses_list = sorted([c['clause'] for c in clauses_with_details])
            # Split into chunks for readability
            clauses_chunk1 = ', '.join(all_found_clauses_list[:50])
            clauses_chunk2 = ', '.join(all_found_clauses_list[50:100]) if len(all_found_clauses_list) > 50 else ''
            clauses_chunk3 = ', '.join(all_found_clauses_list[100:]) if len(all_found_clauses_list) > 100 else ''
            
            found_clauses_reference = f"""COMPLETE LIST OF ALL {len(all_found_clauses_list)} CLAUSES FOUND IN DOCUMENT:
{clauses_chunk1}
{clauses_chunk2 if clauses_chunk2 else ''}
{clauses_chunk3 if clauses_chunk3 else ''}

⚠️ CRITICAL: Before identifying ANY clause as missing, verify it is NOT in the list above."""
            
            prompt = f"""Analyze this government contract document. I've systematically extracted ALL {analysis['total_clauses_found']} FAR clauses.

Document Type: {analysis['contract_type']}

{found_clauses_reference}

Clauses Found (organized by category):
{clauses_summary}
{missing_context}

Document Content (first 15000 chars):
{document_text[:15000]}

Provide a comprehensive compliance analysis with:

1. **Document Overview** (contract type, agency, key dates, ceiling price)

2. **ALL FAR Clauses Identified** - List all {analysis['total_clauses_found']} clauses with their compliance requirements

3. **⚠️ MISSING REQUIREMENTS ANALYSIS** (CRITICAL - THIS IS THE MOST IMPORTANT SECTION):
   You MUST include this section in your response. Based on the contract type ({analysis['contract_type']}) and standard FAR requirements:
   
   a) **Missing FAR Clauses:**
      - ⚠️ CRITICAL: Check the "COMPLETE LIST OF ALL CLAUSES FOUND" above BEFORE identifying any clause as missing
      - DO NOT list clauses that are already in the found list above
      - Examples: If 52.232-20, 52.231-71, or 52.231-72 appear in the found list, they are NOT missing
      - Compare against standard FAR requirements for {contract_type} contracts
      - Identify ONLY clauses that SHOULD be present but are NOT in the found list above
      - For each missing clause, provide: clause number, why it's required, risk level (High/Medium/Low), and impact
      - Common potentially missing clauses for {contract_type} contracts (check if present first):
        * Cost-reimbursement: 52.216-7 (Allowable Cost), 52.216-8 (Fixed Fee), 52.232-20 (Limitation of Cost)
        * Fixed-price: 52.232-1 (Payments), 52.243-1 (Changes)
        * All contracts: 52.203-3 (Gratuities), 52.203-5 (Covenant Against Contingent Fees), 52.215-2 (Audit)
      - If a clause is in the found list above, explicitly state it is PRESENT, not missing
   
   b) **Incomplete Requirements:**
      - Are there references to requirements (e.g., "per FAR Part 31") without the actual clause?
      - Are there mentions of certifications or documentation that should have specific clauses?
      - Any gaps in required clauses for this contract type?
   
   c) **Standard Requirements Not Found:**
      - Compare against FAR Part 52 standard clauses for {contract_type} contracts
      - Identify mandatory clauses that are typically required but missing
   
   **FORMAT THIS SECTION AS:**
   ### ⚠️ Missing Requirements Analysis
   
   **Missing FAR Clauses:**
   - [List each missing clause with number, reason, risk level, and impact]
   - OR state: "✅ All standard required clauses for {contract_type} contracts are present."
   
   **Incomplete Requirements:**
   - [List any incomplete requirements]
   - OR state: "✅ No incomplete requirements detected."
   
   **Standard Requirements Not Found:**
   - [List any standard requirements not found]
   - OR state: "✅ All standard requirements are present."
   
   **IMPORTANT:** Even if you find NO missing requirements, you MUST still include this section and explicitly state that all requirements are present.

4. **Compliance Obligations Summary** - What the contractor MUST do

5. **Cost/Pricing Requirements** - Applicable cost principles and pricing requirements

6. **Risk Assessment** - High and moderate risks, including risks from missing requirements

7. **Recommended Actions** - Immediate steps, including addressing any missing requirements

IMPORTANT: 
- List ALL {clauses_count} clauses found
- CRITICALLY analyze what's MISSING - this is essential for compliance
- Be specific about missing clause numbers and why they should be present"""

            try:
                print(f"   Calling LLM (this may take 30-60 seconds for {analysis['total_clauses_found']} clauses)...")
                response = bedrock.converse(
                    modelId=model_id,
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                    system=[{"text": FAR_SYSTEM_PROMPT}],
                    inferenceConfig={"maxTokens": 10000, "temperature": 0.2}
                )
                
                llm_analysis = response['output']['message']['content'][0]['text']
                print(f"   ✅ LLM analysis complete")
            except Exception as e:
                print(f"   ⚠️ LLM error: {e}")
                # Fallback: generate basic analysis without LLM
                llm_analysis = f"""## Document Analysis

**Contract Type:** {analysis['contract_type']}
**Total FAR Clauses Found:** {analysis['total_clauses_found']}

### All FAR Clauses Identified

The document contains {analysis['total_clauses_found']} FAR clauses. For detailed compliance requirements for each clause, please refer to the official FAR at https://www.acquisition.gov/far.

**Clauses by Category:**
{chr(10).join([f"- {cat}: {len(clauses)} clauses" for cat, clauses in clauses_by_category.items()])}

### Compliance Obligations

This contract requires compliance with all {analysis['total_clauses_found']} incorporated FAR clauses. Key areas include:
- Cost reimbursement and payment terms
- Labor standards and equal opportunity
- Small business subcontracting
- Contract administration
- Government property
- Quality assurance
- Termination procedures

### Recommended Actions

1. Review all {analysis['total_clauses_found']} FAR clauses incorporated by reference
2. Ensure compliance with each clause's specific requirements
3. Maintain proper documentation for audit purposes
4. Establish compliance monitoring procedures"""
            
            total_time = time.time() - start_time
            print(f"✅ Analysis complete in {total_time:.1f}s total")
            print(f"{'='*60}\n")
            
            return jsonify({
                'success': True,
                'analysis': llm_analysis,
                'systematic_extraction': {
                    'total_clauses': analysis['total_clauses_found'],
                    'total_sections': analysis['total_sections_found'],
                    'contract_type': analysis['contract_type'],
                    'clauses_list': [c['clause'] for c in analysis['clauses']],
                    'clauses_with_details': clauses_with_details,  # Full details for each clause
                    'clauses_by_category': {k: [{'clause': c['clause'], 'title': c['title'], 'url': c['url']} 
                                                 for c in v] for k, v in clauses_by_category.items()},
                    'missing_requirements': analysis['missing_requirements']
                },
                'document_length': len(document_text),
                'processing_time': round(total_time, 2)
            })
            
        except Exception as e:
            import traceback
            error_trace = traceback.format_exc()
            print(f"❌ Error in analysis: {e}")
            print(error_trace)
            return jsonify({
                'success': False,
                'error': str(e),
                'traceback': error_trace
            }), 500
    
    @app.route('/api/far/v2/compliance-check/stream', methods=['POST'])
    def far_v2_compliance_check_stream():
        """Streaming compliance check (SSE)"""
        data = request.get_json()
        document_text = data.get('document_text', '')
        document_type = data.get('document_type', 'proposal')
        max_sections = data.get('max_sections', 50)
        
        if not document_text:
            return jsonify({'success': False, 'error': 'document_text is required'}), 400
        
        def generate():
            try:
                # Get relevant sections
                relevant_sections = agent.compliance_checker.get_relevant_far_sections(document_type)
                
                if len(relevant_sections) > max_sections:
                    # Prioritize important sections
                    prioritized = [s for s in relevant_sections if s.part in [52, 31, 19, 15]]
                    remaining = max_sections - len(prioritized)
                    for section in relevant_sections:
                        if section not in prioritized and remaining > 0:
                            prioritized.append(section)
                            remaining -= 1
                    relevant_sections = prioritized
                
                total = len(relevant_sections)
                yield f"data: {json.dumps({'type': 'start', 'total_sections': total})}\n\n"
                
                compliant_count = 0
                non_compliant_count = 0
                results = []
                
                for i, section in enumerate(relevant_sections, 1):
                    yield f"data: {json.dumps({'type': 'progress', 'current': i, 'total': total, 'section': section.section_number})}\n\n"
                    
                    check_result = agent.compliance_checker.check_section_compliance(section, document_text)
                    results.append(check_result)
                    
                    if check_result['compliant'] is True:
                        compliant_count += 1
                    elif check_result['compliant'] is False:
                        non_compliant_count += 1
                    
                    yield f"data: {json.dumps({'type': 'result', 'result': check_result})}\n\n"
                
                # Final summary
                compliance_score = compliant_count / total if total > 0 else 0.0
                summary = {
                    'total_sections_checked': total,
                    'compliant_sections': compliant_count,
                    'non_compliant_sections': non_compliant_count,
                    'compliance_score': compliance_score,
                    'missing_requirements': [r for r in results if not r.get('compliant', True)]
                }
                
                yield f"data: {json.dumps({'type': 'summary', 'summary': summary})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                
            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
        
        return Response(
            stream_with_context(generate()),
            mimetype='text/event-stream',
            headers={
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'X-Accel-Buffering': 'no'
            }
        )
    
    @app.route('/api/far/v2/checklist', methods=['POST'])
    def far_v2_generate_checklist():
        """Generate compliance checklist using v2 hybrid retrieval"""
        try:
            data = request.get_json()
            audit_type = data.get('audit_type', 'general')
            contract_info = data.get('contract_info', '')
            
            # Map audit types to FAR search queries (more targeted for higher-quality context)
            audit_far_mapping = {
                'dcaa': 'FAR Part 31 cost principles indirect rates accounting system DCAA audit allowability invoicing indirect rates incurred cost submissions',
                'dcma': 'FAR 42 contract administration DCMA surveillance acceptance inspection quality assurance COR CDRL DD250 contract modifications GFP property management payment review',
                'cpsr': 'purchasing system subcontracting competition FAR Part 44 CPSR flowdowns supplier surveillance',
                'property': 'government property FAR Part 45 property management GFP inventory records stewardship DCMA property',
                'cyber': 'DFARS 252.204-7012 NIST 800-171 CMMC cybersecurity incident reporting SSP POA&M',
                'small_business': 'small business subcontracting plan FAR Part 19 limitations on subcontracting goals reporting',
                'cas': 'cost accounting standards CAS disclosure statement CAS compliance CAS 401 402 405 406',
                'estimating': 'estimating system proposal pricing FAR Part 15 basis of estimate certified cost or pricing data TINA',
                'general': 'compliance contractor systems FAR requirements contract administration surveillance'
            }
            
            search_query = audit_far_mapping.get(audit_type.lower(), audit_far_mapping['general'])
            
            # Use hybrid retrieval to get relevant FAR content
            rag_results = agent.retrieval.rag_search(search_query, top_k=30)
            
            # Build context from RAG results
            context_parts = []
            far_sources = set()
            
            for result in rag_results:
                section = result.get('section')
                if section:
                    context_parts.append(f"**{section.section_number}: {section.title}**\n{section.full_text[:2000]}\nURL: {section.official_url}\n")
                    far_sources.add(section.section_number)
                elif result.get('section_number'):
                    section_obj = agent.retrieval.storage.get_section(result.get('section_number'))
                    if section_obj:
                        context_parts.append(f"**{section_obj.section_number}: {section_obj.title}**\n{section_obj.full_text[:2000]}\nURL: {section_obj.official_url}\n")
                        far_sources.add(section_obj.section_number)
            
            context = "\n\n".join(context_parts[:25])  # Limit to top 25 sections
            
            contract_context = ""
            if contract_info:
                contract_context = f"\n\nContract/Company Context:\n{contract_info[:3000]}\n"
            
            # Enhanced prompt for better checklist generation
            prompt = f"""Generate a comprehensive, actionable compliance checklist for a {audit_type.upper()} audit/review.

{contract_context}

FAR Reference Context (from official FAR knowledge base):
{context}

Requirements:
- Every checklist line MUST start with a checkbox: [ ]
- Format STRICTLY: [ ] Item Title — FAR/DFARS ref — What to verify — Evidence — Owner — Risk (High/Med/Low)
- Include FAR/DFARS citations with links when available
- Be specific about what to verify, what evidence is needed, who owns it, and the risk level
- Use (High), (Med), (Low) at the end for risk; highlight high-risk items
- Keep items concise but complete; no fluff

Structure your checklist as follows:

## Pre-Audit Preparation

### Documentation Review
[ ] Item — FAR ref — Verify — Evidence — Owner — Risk (High/Med/Low)

### Policy Verification  
[ ] Item — FAR ref — Verify — Evidence — Owner — Risk (High/Med/Low)

### System Requirements
[ ] Item — FAR ref — Verify — Evidence — Owner — Risk (High/Med/Low)

### Training & Certifications
[ ] Item — FAR ref — Verify — Evidence — Owner — Risk (High/Med/Low)

### Internal Controls & Monitoring
[ ] Item — FAR ref — Verify — Evidence — Owner — Risk (High/Med/Low)

### Evidence Packages to Prepare
[ ] Item — FAR ref — What to gather — Format — Owner — Risk (High/Med/Low)

## Field Audit/Review Support

### Entrance Conference
[ ] Item — FAR ref — Prepare — Evidence — Owner — Risk (High/Med/Low)

### Walkthroughs & Interviews
[ ] Item — FAR ref — Prepare — Evidence — Owner — Risk (High/Med/Low)

### Samples & Testing
[ ] Item — FAR ref — Prepare — Evidence — Owner — Risk (High/Med/Low)

### Reports & Corrective Actions
[ ] Item — FAR ref — Prepare — Evidence — Owner — Risk (High/Med/Low)

## Common Deficiencies to Avoid
- Deficiency description — FAR ref — How to prevent it (High/Med/Low)

## Best Practices
- Practice description — FAR ref — Why it helps — Evidence — Owner

## Top Risks / Must-Fix Items
1. Most critical risk — FAR ref — Why critical — Action needed — Owner — Risk (High)
2. Second critical risk — FAR ref — Why critical — Action needed — Owner — Risk (High/Med)  
3. Third critical risk — FAR ref — Why critical — Action needed — Owner — Risk (High/Med)

Be specific, citation-rich, and action-oriented. Include actual FAR section numbers and links when available."""

            # Call LLM
            import boto3
            bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
            region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
            model_id = f"{region_prefix}.amazon.nova-pro-v1:0"
            
            CHECKLIST_SYSTEM_PROMPT = """You are an expert FAR compliance consultant generating audit preparation checklists for government contractors.

Your checklists must be:
- Actionable and specific
- Well-organized with clear sections
- Rich in FAR citations
- Focused on practical compliance steps
- Risk-aware (highlighting high-risk areas)

Format responses in clean markdown with proper headers, checkboxes, and bullet points."""
            
            response = bedrock.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                system=[{"text": CHECKLIST_SYSTEM_PROMPT}],
                inferenceConfig={"maxTokens": 8000, "temperature": 0.2}
            )
            
            checklist_text = response['output']['message']['content'][0]['text']
            
            return jsonify({
                'success': True,
                'checklist': checklist_text,
                'audit_type': audit_type,
                'far_sources_used': len(far_sources),
                'sources': sorted(list(far_sources))[:20]  # Top 20 sources
            })
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/far/v2/allowability', methods=['POST'])
    def far_v2_check_allowability():
        """Check cost allowability using v2 hybrid retrieval"""
        try:
            data = request.get_json()
            cost_description = data.get('cost_description', '')
            cost_type = data.get('cost_type', None)
            
            if not cost_description:
                return jsonify({'success': False, 'error': 'cost_description is required'}), 400
            
            # Use hybrid retrieval to get relevant FAR Part 31 content
            search_query = f"FAR Part 31 cost principles allowability {cost_description}"
            if cost_type:
                search_query += f" {cost_type}"
            
            # Search specifically for Part 31 sections
            rag_results = agent.retrieval.rag_search(search_query, top_k=25, part_filter=31)
            
            # Also try keyword search for specific cost types
            if cost_type:
                keyword_results = agent.retrieval.keyword_search([cost_type, 'allowable', 'unallowable'], limit=10)
            else:
                keyword_results = []
            
            # Build context from RAG results
            context_parts = []
            far_sources = set()
            
            for result in rag_results:
                section = result.get('section')
                if section:
                    context_parts.append(f"**{section.section_number}: {section.title}**\n{section.full_text[:2500]}\nURL: {section.official_url}\n")
                    far_sources.add(section.section_number)
                elif result.get('section_number'):
                    section_obj = agent.retrieval.storage.get_section(result.get('section_number'))
                    if section_obj:
                        context_parts.append(f"**{section_obj.section_number}: {section_obj.title}**\n{section_obj.full_text[:2500]}\nURL: {section_obj.official_url}\n")
                        far_sources.add(section_obj.section_number)
            
            # Add keyword results if not already included
            for result in keyword_results:
                section = result.get('section')
                if section and section.section_number not in far_sources:
                    context_parts.append(f"**{section.section_number}: {section.title}**\n{section.full_text[:2000]}\nURL: {section.official_url}\n")
                    far_sources.add(section.section_number)
            
            context = "\n\n".join(context_parts[:20])  # Limit to top 20 sections
            
            # Enhanced prompt for better allowability determination
            prompt = f"""Determine the allowability of the following cost under FAR Part 31 Cost Principles.

Cost Description: {cost_description}
{f"Cost Type/Category: {cost_type}" if cost_type else ""}

FAR Reference Context (from official FAR knowledge base):
{context}

Provide your analysis in this EXACT format:

## Allowability Determination

**Cost Item:** {cost_description}

**Determination:** [ALLOWABLE / UNALLOWABLE / CONDITIONALLY ALLOWABLE / REQUIRES FURTHER ANALYSIS]

**Applicable FAR Section:** FAR 31.XXX-X (include specific subsection)

**Analysis:**
[Detailed explanation of why this cost is or is not allowable. Reference the specific FAR section text provided above. Be specific about the regulation language.]

**Conditions/Limitations:**
[Any conditions that must be met for allowability. If unallowable, state clearly why. If conditionally allowable, list all conditions.]

**Documentation Requirements:**
[What documentation should be maintained to support this cost or demonstrate it was not charged to government contracts]

**Common Audit Issues:**
[Related audit findings or areas of scrutiny for this type of cost]

**Recommendations:**
[Practical guidance for the contractor - what they should do, what to avoid, when to seek further review]

**Source Links:**
[List relevant FAR section links from the context above]

Be conservative in your determination. When in doubt, recommend further review with legal/compliance counsel. Always cite specific FAR sections with links."""

            # Call LLM
            import boto3
            bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
            region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
            model_id = f"{region_prefix}.amazon.nova-pro-v1:0"
            
            ALLOWABILITY_SYSTEM_PROMPT = """You are an expert FAR compliance consultant determining cost allowability under FAR Part 31 Cost Principles.

Your determinations must be:
- Based strictly on FAR Part 31 regulations
- Conservative - when in doubt, err on the side of caution
- Specific with FAR citations and links
- Practical with actionable recommendations
- Clear about conditions and limitations

Always cite the specific FAR section number and provide the official link."""
            
            response = bedrock.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                system=[{"text": ALLOWABILITY_SYSTEM_PROMPT}],
                inferenceConfig={"maxTokens": 4000, "temperature": 0.1}  # Low temperature for consistent determinations
            )
            
            determination_text = response['output']['message']['content'][0]['text']
            
            # Extract determination status from response
            determination_status = "REQUIRES FURTHER ANALYSIS"
            if "**Determination:**" in determination_text:
                determination_line = [line for line in determination_text.split('\n') if '**Determination:**' in line]
                if determination_line:
                    determination_status = determination_line[0].split('**Determination:**')[1].strip().strip('[]').strip()
            
            return jsonify({
                'success': True,
                'determination': determination_text,
                'determination_status': determination_status,
                'cost_description': cost_description,
                'cost_type': cost_type,
                'far_sources_used': len(far_sources),
                'sources': sorted(list(far_sources))[:15]  # Top 15 sources
            })
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/far/v2/health', methods=['GET'])
    def far_v2_health():
        """Health check"""
        return jsonify({
            'success': True,
            'service': 'FAR Compliance Agent v2',
            'status': 'healthy',
            'features': {
                'direct_lookup': True,
                'keyword_search': True,
                'rag_search': agent.retrieval.index is not None,
                'source_links': True,
                'comprehensive_rule_info': True,
                'compliance_checker': True,
                'checklist_generation': True,
                'allowability_checker': True
            }
        })
    
    print("✅ FAR v2 routes registered")




