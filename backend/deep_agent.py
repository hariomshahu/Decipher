"""
DeepAgent - Claude Code–style Document Analysis System

A sophisticated multi-agent system for deep document analysis featuring:
- Planning & dynamic todo list
- Session-based workspace/scratchpad
- Specialized sub-agents
- Cross-document analysis
- Citation-aware answers
- Advanced query rewriting
- Suggested follow-up queries
"""

import os
import json
import uuid
import shutil
from datetime import datetime
from typing import Dict, List, Any, Generator, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import re

# ==========================================
# WORKSPACE MANAGER
# Session-based virtual file system for agent scratchpad
# ==========================================

class WorkspaceManager:
    """Manages session-based workspaces for agent scratchpad and artifacts"""
    
    BASE_DIR = "/tmp/analysis_workspaces"
    
    def __init__(self, session_id: str = None):
        self.session_id = session_id or str(uuid.uuid4())[:8]
        self.workspace_path = os.path.join(self.BASE_DIR, self.session_id)
        self._ensure_workspace()
    
    def _ensure_workspace(self):
        """Create workspace directory structure"""
        os.makedirs(self.workspace_path, exist_ok=True)
        os.makedirs(os.path.join(self.workspace_path, "summaries"), exist_ok=True)
        os.makedirs(os.path.join(self.workspace_path, "extractions"), exist_ok=True)
        os.makedirs(os.path.join(self.workspace_path, "artifacts"), exist_ok=True)
        
        # Initialize plan.json
        if not os.path.exists(self.get_path("plan.json")):
            self.write_file("plan.json", json.dumps({
                "session_id": self.session_id,
                "created_at": datetime.now().isoformat(),
                "query": "",
                "todos": [],
                "status": "initialized"
            }, indent=2))
        
        # Initialize notes.md
        if not os.path.exists(self.get_path("notes.md")):
            self.write_file("notes.md", f"# Analysis Notes\n\nSession: {self.session_id}\nCreated: {datetime.now().isoformat()}\n\n---\n\n")
    
    def get_path(self, relative_path: str) -> str:
        """Get absolute path for a workspace file"""
        return os.path.join(self.workspace_path, relative_path)
    
    def write_file(self, relative_path: str, content: str) -> str:
        """Write content to a workspace file"""
        full_path = self.get_path(relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True) if os.path.dirname(relative_path) else None
        with open(full_path, 'w', encoding='utf-8') as f:
            f.write(content)
        return full_path
    
    def read_file(self, relative_path: str) -> Optional[str]:
        """Read content from a workspace file"""
        full_path = self.get_path(relative_path)
        if os.path.exists(full_path):
            with open(full_path, 'r', encoding='utf-8') as f:
                return f.read()
        return None
    
    def append_file(self, relative_path: str, content: str):
        """Append content to a workspace file"""
        full_path = self.get_path(relative_path)
        with open(full_path, 'a', encoding='utf-8') as f:
            f.write(content)
    
    def list_files(self, subdir: str = "") -> List[str]:
        """List files in workspace or subdirectory"""
        target_dir = os.path.join(self.workspace_path, subdir) if subdir else self.workspace_path
        if os.path.exists(target_dir):
            return os.listdir(target_dir)
        return []
    
    def write_json(self, relative_path: str, data: dict):
        """Write JSON data to a workspace file"""
        self.write_file(relative_path, json.dumps(data, indent=2, default=str))
    
    def read_json(self, relative_path: str) -> Optional[dict]:
        """Read JSON data from a workspace file"""
        content = self.read_file(relative_path)
        if content:
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                return None
        return None
    
    def append_notes(self, note: str, section: str = None):
        """Append a note to notes.md"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        if section:
            self.append_file("notes.md", f"\n## {section} [{timestamp}]\n\n{note}\n")
        else:
            self.append_file("notes.md", f"\n[{timestamp}] {note}\n")
    
    def update_plan(self, updates: dict):
        """Update the plan.json file"""
        plan = self.read_json("plan.json") or {}
        plan.update(updates)
        self.write_json("plan.json", plan)
    
    def add_todo(self, todo_id: str, content: str, status: str = "pending"):
        """Add a todo item to the plan"""
        plan = self.read_json("plan.json") or {"todos": []}
        plan["todos"].append({
            "id": todo_id,
            "content": content,
            "status": status,
            "created_at": datetime.now().isoformat()
        })
        self.write_json("plan.json", plan)
    
    def update_todo(self, todo_id: str, status: str, result: str = None):
        """Update a todo item's status"""
        plan = self.read_json("plan.json") or {"todos": []}
        for todo in plan.get("todos", []):
            if todo["id"] == todo_id:
                todo["status"] = status
                if result:
                    todo["result"] = result
                todo["updated_at"] = datetime.now().isoformat()
        self.write_json("plan.json", plan)
    
    def get_all_artifacts(self) -> List[dict]:
        """Get list of all generated artifacts"""
        artifacts = []
        for subdir in ["summaries", "extractions", "artifacts"]:
            for fname in self.list_files(subdir):
                fpath = os.path.join(subdir, fname)
                artifacts.append({
                    "name": fname,
                    "path": fpath,
                    "type": subdir,
                    "size": os.path.getsize(self.get_path(fpath))
                })
        return artifacts
    
    def get_research_insights(self) -> dict:
        """Get aggregated research insights from all workspace artifacts"""
        insights = {
            "survey": None,
            "document_summaries": [],
            "cross_doc_analysis": None,
            "totals": {
                "findings": 0,
                "data_points": 0,
                "actors": 0,
                "quotes": 0,
                "recommendations": 0,
                "gaps": 0,
                "critical_findings": 0,
                "high_importance_findings": 0
            },
            "all_themes": [],
            "top_data_points": [],
            "key_actors_across_docs": []
        }
        
        # Get survey results
        survey = self.read_json("survey_results.json")
        if survey:
            insights["survey"] = {
                "total": survey.get("total_documents", 0),
                "high_relevance": len(survey.get("high_relevance", [])),
                "medium_relevance": len(survey.get("medium_relevance", [])),
                "low_relevance": survey.get("total_documents", 0) - len(survey.get("high_relevance", [])) - len(survey.get("medium_relevance", []))
            }
        
        # Collect actors and data points across all documents
        all_actors_map = {}
        all_data_points_list = []
        all_themes_set = set()
        
        # Get per-document summary insights
        for fname in self.list_files("summaries"):
            summary = self.read_json(f"summaries/{fname}")
            if summary:
                # Extract quick summary if available (new format)
                quick_summary = summary.get("quick_summary", {})
                highlights = summary.get("highlights", {})
                
                # Build document insight with enhanced structure
                doc_insight = {
                    "document": summary.get("document", fname),
                    "type": summary.get("document_type", "Unknown"),
                    "date": summary.get("date_context", ""),
                    "relevance_to_query": summary.get("relevance_to_query", "medium"),
                    
                    # Quick overview section (new)
                    "quick_summary": {
                        "one_liner": quick_summary.get("one_liner", ""),
                        "key_takeaway": quick_summary.get("key_takeaway", summary.get("executive_summary", "")[:200]),
                        "relevance_explanation": quick_summary.get("relevance_explanation", "")
                    },
                    
                    # Highlights for quick scanning (new)
                    "highlights": {
                        "top_stat": highlights.get("top_stat", {}),
                        "key_actor": highlights.get("key_actor", {}),
                        "standout_quote": highlights.get("standout_quote", "")
                    },
                    
                    "executive_summary": summary.get("executive_summary", ""),
                    
                    # Counts for badges/chips
                    "counts": {
                        "findings": len(summary.get("key_findings", [])),
                        "data_points": len(summary.get("data_points", [])),
                        "actors": len(summary.get("actors_mentioned", [])),
                        "quotes": len(summary.get("key_quotes", [])),
                        "recommendations": len(summary.get("recommendations", [])),
                        "challenges": len(summary.get("challenges_gaps", summary.get("gaps_limitations", [])))
                    },
                    
                    # Critical/high importance items for priority display
                    "priority_items": {
                        "critical_findings": [f for f in summary.get("key_findings", []) if f.get("importance") == "critical"],
                        "high_importance_findings": [f for f in summary.get("key_findings", []) if f.get("importance") == "high"],
                        "high_priority_recommendations": [r for r in summary.get("recommendations", []) if isinstance(r, dict) and r.get("priority") == "high"]
                    },
                    
                    # Top items preview
                    "top_finding": summary.get("key_findings", [{}])[0].get("finding", "") if summary.get("key_findings") else "",
                    "top_actors": [a.get("actor", "") for a in summary.get("actors_mentioned", [])[:3]],
                    
                    # Full data for modal/expanded view
                    "key_findings": summary.get("key_findings", []),
                    "data_points": summary.get("data_points", []),
                    "actors_mentioned": summary.get("actors_mentioned", []),
                    "key_quotes": summary.get("key_quotes", []),
                    "recommendations": summary.get("recommendations", []),
                    "challenges_gaps": summary.get("challenges_gaps", summary.get("gaps_limitations", [])),
                    "themes": summary.get("themes", []),
                    "unique_contribution": summary.get("unique_contribution", ""),
                    "connections": summary.get("connections", {})
                }
                
                # Legacy support - map old structure to new
                if not doc_insight["challenges_gaps"] and summary.get("gaps_limitations"):
                    doc_insight["challenges_gaps"] = [
                        {"type": "gap", "description": g, "severity": "moderate"} 
                        if isinstance(g, str) else g 
                        for g in summary.get("gaps_limitations", [])
                    ]
                
                insights["document_summaries"].append(doc_insight)
                
                # Aggregate totals
                insights["totals"]["findings"] += doc_insight["counts"]["findings"]
                insights["totals"]["data_points"] += doc_insight["counts"]["data_points"]
                insights["totals"]["actors"] += doc_insight["counts"]["actors"]
                insights["totals"]["quotes"] += doc_insight["counts"]["quotes"]
                insights["totals"]["recommendations"] += doc_insight["counts"]["recommendations"]
                insights["totals"]["gaps"] += doc_insight["counts"]["challenges"]
                insights["totals"]["critical_findings"] += len(doc_insight["priority_items"]["critical_findings"])
                insights["totals"]["high_importance_findings"] += len(doc_insight["priority_items"]["high_importance_findings"])
                
                # Collect themes across documents
                for theme in summary.get("themes", []):
                    all_themes_set.add(theme)
                
                # Collect actors for cross-doc analysis
                for actor in summary.get("actors_mentioned", []):
                    actor_name = actor.get("actor", "")
                    if actor_name:
                        if actor_name not in all_actors_map:
                            all_actors_map[actor_name] = {
                                "actor": actor_name,
                                "actor_type": actor.get("actor_type", "unknown"),
                                "documents": [],
                                "roles": []
                            }
                        all_actors_map[actor_name]["documents"].append(summary.get("document", fname))
                        if actor.get("role"):
                            all_actors_map[actor_name]["roles"].append(actor.get("role"))
                
                # Collect data points for cross-doc comparison
                for dp in summary.get("data_points", []):
                    dp_copy = dict(dp)
                    dp_copy["source_document"] = summary.get("document", fname)
                    all_data_points_list.append(dp_copy)
        
        # Add aggregated themes
        insights["all_themes"] = list(all_themes_set)
        
        # Add top data points (most significant across docs)
        insights["top_data_points"] = sorted(
            all_data_points_list,
            key=lambda x: 1 if x.get("category") == "financial" else 2
        )[:10]
        
        # Add key actors that appear in multiple documents
        insights["key_actors_across_docs"] = sorted(
            [a for a in all_actors_map.values() if len(a["documents"]) > 1],
            key=lambda x: len(x["documents"]),
            reverse=True
        )[:15]
        
        # Get cross-document analysis
        comparison = self.read_json("cross_doc_comparison.json")
        if comparison:
            insights["cross_doc_analysis"] = {
                "themes_count": len(comparison.get("common_themes", [])),
                "themes": [t.get("theme", "") for t in comparison.get("common_themes", [])[:5]],
                "contradictions_count": len(comparison.get("contradictions", [])),
                "contradictions": comparison.get("contradictions", [])[:3],
                "consensus_count": len(comparison.get("consensus_findings", [])),
                "consensus_findings": comparison.get("consensus_findings", [])[:5],
                "patterns": comparison.get("key_patterns", [])[:5],
                "actor_relationships": comparison.get("actor_relationships", [])[:5],
                "data_synthesis": comparison.get("data_synthesis", [])[:5]
            }
        
        return insights
    
    def cleanup(self):
        """Remove the workspace directory"""
        if os.path.exists(self.workspace_path):
            shutil.rmtree(self.workspace_path)


# ==========================================
# SUB-AGENTS
# Specialized agents for specific tasks
# ==========================================

class BaseAgent:
    """Base class for all sub-agents"""
    
    def __init__(self, workspace: WorkspaceManager, llm_caller, embedding_func):
        self.workspace = workspace
        self.call_llm = llm_caller
        self.get_embedding = embedding_func
        self.agent_name = self.__class__.__name__
    
    def log(self, message: str):
        """Log agent activity to notes"""
        self.workspace.append_notes(message, section=self.agent_name)
    
    def run(self, *args, **kwargs) -> dict:
        """Run the agent - override in subclass"""
        raise NotImplementedError


class QueryRewriteAgent(BaseAgent):
    """
    Advanced query rewriting agent that transforms user queries into
    optimized, disambiguated, and expanded research queries.
    
    Features:
    - Clarifies ambiguous terms
    - Expands abbreviations and acronyms
    - Decomposes complex queries
    - Identifies implicit sub-questions
    - Adds relevant context and scope
    - Reformulates for better document retrieval
    """
    
    def run(self, original_query: str, documents: List[str], context: str = "") -> dict:
        """
        Rewrite and enhance the user's query for better analysis.
        
        Returns:
            - rewritten_query: The enhanced main query
            - query_variants: Alternative formulations for retrieval
            - implicit_questions: Hidden questions the user might want answered
            - clarifications: Terms that were clarified/expanded
            - scope_definition: Explicit scope boundaries
            - search_keywords: Key terms for document retrieval
        """
        
        # Sample document names for context
        doc_sample = "\n".join([f"- {d}" for d in documents[:15]])
        
        prompt = f"""You are an expert research query optimizer. Your task is to transform a user's query into an enhanced, comprehensive research query that will yield better analysis results.

ORIGINAL USER QUERY:
"{original_query}"

AVAILABLE DOCUMENTS ({len(documents)} total):
{doc_sample}
{'... and ' + str(len(documents) - 15) + ' more' if len(documents) > 15 else ''}

PROJECT CONTEXT:
{context if context else 'General document analysis'}

═══════════════════════════════════════════════════════════════════
QUERY ENHANCEMENT TASKS:
═══════════════════════════════════════════════════════════════════

1. **CLARIFY AMBIGUITIES**: Identify vague terms and make them specific
2. **EXPAND ABBREVIATIONS**: Spell out acronyms and abbreviations
3. **DECOMPOSE COMPLEXITY**: Break complex questions into analyzable parts
4. **IDENTIFY IMPLICIT QUESTIONS**: What does the user REALLY want to know?
5. **ADD TEMPORAL SCOPE**: Define time boundaries if relevant
6. **ADD ENTITY SCOPE**: Define organizational/geographic boundaries
7. **OPTIMIZE FOR RETRIEVAL**: Create keyword-rich formulations

═══════════════════════════════════════════════════════════════════
EXAMPLES:
═══════════════════════════════════════════════════════════════════

Original: "What's happening with climate funding?"
Enhanced: "What are the current trends, mechanisms, and challenges in international climate finance, including funding flows from multilateral development banks, bilateral aid, and private sector investment for climate mitigation and adaptation projects?"

Original: "Who are the key players?"
Enhanced: "Which organizations, institutions, and individuals hold significant influence, decision-making authority, or resource control in [domain inferred from documents], and what are their roles, relationships, and strategic positions?"

Original: "Compare the policies"
Enhanced: "What are the key similarities, differences, and evolution patterns across the policy documents, including their stated objectives, implementation mechanisms, target populations, and measurable outcomes?"

═══════════════════════════════════════════════════════════════════

Return a detailed JSON response:
{{
    "original_query": "{original_query}",
    "rewritten_query": "The enhanced, comprehensive main query (2-4 sentences, specific and actionable)",
    "query_variants": [
        "Alternative formulation 1 for different retrieval angles",
        "Alternative formulation 2 focusing on different aspects",
        "Alternative formulation 3 with different keywords"
    ],
    "implicit_questions": [
        "Question the user probably wants answered but didn't explicitly ask",
        "Another implicit question based on context",
        "A deeper question that follows from the surface query"
    ],
    "clarifications": [
        {{"original_term": "vague term", "clarified_as": "specific interpretation", "reasoning": "why this interpretation"}},
        {{"original_term": "abbreviation", "clarified_as": "full form", "reasoning": "standard expansion"}}
    ],
    "scope_definition": {{
        "temporal": "Time period this query should cover (e.g., '2020-present', 'historical', 'unspecified')",
        "geographic": "Geographic scope (e.g., 'global', 'specific regions', 'unspecified')",
        "organizational": "Organizational scope (e.g., 'all actors', 'specific sector', 'unspecified')",
        "thematic": "Thematic boundaries (what's in scope vs out of scope)"
    }},
    "search_keywords": [
        "keyword1", "keyword2", "keyword3", "keyword4", "keyword5",
        "related_term1", "related_term2"
    ],
    "query_type": "analytical|extraction|comparison|trend_analysis|summary|exploratory",
    "complexity_score": 1-10,
    "enhancement_notes": "Brief explanation of key enhancements made"
}}"""

        response = self.call_llm(prompt, "Rewrite and enhance the query for better analysis. Return JSON.", max_tokens=2000)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                result = json.loads(json_match.group())
                
                # Save to workspace
                self.workspace.write_json("query_rewrite.json", result)
                self.log(f"Query rewritten: {len(result.get('implicit_questions', []))} implicit questions identified")
                
                return result
        except Exception as e:
            self.log(f"Error rewriting query: {e}")
            # Return minimal result with original query
            return {
                "original_query": original_query,
                "rewritten_query": original_query,
                "query_variants": [],
                "implicit_questions": [],
                "clarifications": [],
                "scope_definition": {},
                "search_keywords": original_query.split()[:10],
                "error": str(e)
            }
        
        return {
            "original_query": original_query,
            "rewritten_query": original_query,
            "query_variants": [],
            "implicit_questions": [],
            "search_keywords": original_query.split()[:10]
        }


class SuggestedQueriesAgent(BaseAgent):
    """
    Generates intelligent follow-up query suggestions based on:
    - The original query and analysis results
    - Gaps identified in the research
    - Related topics that emerged
    - Natural follow-up questions
    - Areas requiring deeper exploration
    """
    
    def run(self, original_query: str, analysis_summary: str, 
            research_insights: dict, gaps: List[str] = None) -> dict:
        """
        Generate suggested follow-up queries for the user.
        
        Returns:
            - suggested_queries: List of follow-up query suggestions
            - query_categories: Categorized suggestions (deeper_dive, related_topic, etc.)
            - exploration_paths: Different directions the user could explore
        """
        
        # Extract key information from research insights
        themes = []
        if research_insights.get("cross_doc_analysis"):
            themes = research_insights["cross_doc_analysis"].get("themes", [])[:5]
        
        actors = []
        for doc_summary in research_insights.get("document_summaries", [])[:5]:
            actors.extend(doc_summary.get("top_actors", []))
        actors = list(set(actors))[:10]
        
        totals = research_insights.get("totals", {})
        
        prompt = f"""You are an expert research assistant helping users explore a topic more deeply.
Based on the completed analysis, generate intelligent follow-up query suggestions.

═══════════════════════════════════════════════════════════════════
ORIGINAL QUERY:
═══════════════════════════════════════════════════════════════════
"{original_query}"

═══════════════════════════════════════════════════════════════════
ANALYSIS SUMMARY (excerpt):
═══════════════════════════════════════════════════════════════════
{analysis_summary[:3000]}

═══════════════════════════════════════════════════════════════════
KEY THEMES IDENTIFIED:
═══════════════════════════════════════════════════════════════════
{chr(10).join(['- ' + t for t in themes]) if themes else 'No themes extracted'}

═══════════════════════════════════════════════════════════════════
KEY ACTORS MENTIONED:
═══════════════════════════════════════════════════════════════════
{', '.join(actors) if actors else 'No actors extracted'}

═══════════════════════════════════════════════════════════════════
RESEARCH STATISTICS:
═══════════════════════════════════════════════════════════════════
- Findings extracted: {totals.get('findings', 0)}
- Data points: {totals.get('data_points', 0)}
- Actors identified: {totals.get('actors', 0)}
- Recommendations: {totals.get('recommendations', 0)}
- Gaps identified: {totals.get('gaps', 0)}

═══════════════════════════════════════════════════════════════════
GAPS IN CURRENT ANALYSIS:
═══════════════════════════════════════════════════════════════════
{chr(10).join(['- ' + g for g in (gaps or [])]) if gaps else 'No specific gaps flagged'}

═══════════════════════════════════════════════════════════════════
TASK: Generate Intelligent Follow-up Queries
═══════════════════════════════════════════════════════════════════

Create follow-up query suggestions in these categories:

1. **DEEPER DIVE** (2-3 queries): Go deeper into specific aspects of the current topic
2. **RELATED TOPICS** (2-3 queries): Explore related but distinct areas
3. **ACTOR-FOCUSED** (1-2 queries): Investigate specific actors/organizations in detail
4. **COMPARATIVE** (1-2 queries): Compare aspects, time periods, or entities
5. **GAP-FILLING** (1-2 queries): Address gaps or limitations in the current analysis
6. **FUTURE-ORIENTED** (1 query): Explore implications, trends, or predictions

IMPORTANT GUIDELINES:
- Make queries SPECIFIC and ACTIONABLE (not vague)
- Each query should be standalone (user can ask it directly)
- Vary the complexity (some quick, some deep)
- Make them genuinely useful for understanding the topic better
- Reference specific themes, actors, or data points when relevant

Return JSON:
{{
    "suggested_queries": [
        {{
            "query": "The full suggested query text",
            "category": "deeper_dive|related_topic|actor_focused|comparative|gap_filling|future_oriented",
            "rationale": "Brief explanation of why this query would be valuable",
            "complexity": "quick|moderate|deep",
            "builds_on": "What aspect of the current analysis this builds on"
        }}
    ],
    "exploration_paths": [
        {{
            "path_name": "Name of exploration direction",
            "description": "What this path would help the user understand",
            "suggested_sequence": ["First query", "Follow-up query", "Deep dive query"]
        }}
    ],
    "quick_questions": [
        "Short, simple follow-up question 1",
        "Short, simple follow-up question 2",
        "Short, simple follow-up question 3"
    ],
    "research_directions": {{
        "if_policy_focused": "Suggested query for policy analysis",
        "if_actor_focused": "Suggested query for actor/stakeholder analysis",
        "if_data_focused": "Suggested query for quantitative deep dive",
        "if_timeline_focused": "Suggested query for temporal/evolution analysis"
    }}
}}"""

        response = self.call_llm(prompt, "Generate intelligent follow-up query suggestions. Return JSON.", max_tokens=2500)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                result = json.loads(json_match.group())
                
                # Save to workspace
                self.workspace.write_json("suggested_queries.json", result)
                self.log(f"Generated {len(result.get('suggested_queries', []))} suggested queries")
                
                return result
        except Exception as e:
            self.log(f"Error generating suggested queries: {e}")
            return {
                "suggested_queries": [],
                "quick_questions": [
                    f"What are the main challenges related to {original_query.split()[0] if original_query.split() else 'this topic'}?",
                    "Which actors have the most influence?",
                    "What has changed over time?"
                ],
                "error": str(e)
            }
        
        return {
            "suggested_queries": [],
            "quick_questions": [],
            "exploration_paths": []
        }


class PlannerAgent(BaseAgent):
    """
    Creates and manages the analysis plan/todo list.
    Analyzes the query and breaks it down into actionable steps.
    """
    
    def run(self, query: str, documents: List[str], context: str = "") -> dict:
        """Create a plan for analyzing the query"""
        
        prompt = f"""You are a research planning agent. Analyze this query and create a detailed execution plan.

QUERY: {query}

AVAILABLE DOCUMENTS ({len(documents)} total):
{chr(10).join(['- ' + d for d in documents[:20]])}
{'... and ' + str(len(documents) - 20) + ' more' if len(documents) > 20 else ''}

PROJECT CONTEXT:
{context if context else 'General document analysis'}

Create a comprehensive plan. Return JSON:
{{
    "query_type": "summary|comparison|extraction|trend_analysis|qa|multi_aspect",
    "query_understanding": "1-2 sentence interpretation of what user wants",
    "key_entities": ["entity1", "entity2"],
    "sub_questions": ["specific question 1", "specific question 2", "..."],
    "todos": [
        {{"id": "1", "task": "survey_documents", "description": "Survey all documents to identify relevance", "priority": 1}},
        {{"id": "2", "task": "per_doc_analysis", "description": "Analyze each relevant document individually", "priority": 2}},
        {{"id": "3", "task": "...", "description": "...", "priority": N}}
    ],
    "required_agents": ["DocumentSurveyAgent", "PerDocSummarizerAgent", "..."],
    "expected_outputs": ["summary per doc", "comparison table", "final synthesis"]
}}

Include tasks like:
- survey_documents: Identify which docs are relevant
- per_doc_analysis: Analyze each doc individually
- data_extraction: Extract specific data points
- cross_doc_comparison: Compare findings across docs
- trend_analysis: Identify changes over time
- synthesis: Create final comprehensive answer
- citation_check: Ensure all claims are cited"""

        response = self.call_llm(prompt, "Create analysis plan. Return JSON.", max_tokens=2000)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                plan = json.loads(json_match.group())
                
                # Save plan to workspace
                self.workspace.update_plan({
                    "query": query,
                    "query_type": plan.get("query_type"),
                    "query_understanding": plan.get("query_understanding"),
                    "sub_questions": plan.get("sub_questions", []),
                    "todos": plan.get("todos", []),
                    "required_agents": plan.get("required_agents", []),
                    "status": "planned"
                })
                
                self.log(f"Created plan with {len(plan.get('todos', []))} tasks")
                return plan
        except Exception as e:
            self.log(f"Error creating plan: {e}")
            return {"error": str(e)}
        
        return {}


class DocumentSurveyAgent(BaseAgent):
    """
    Surveys all documents to classify relevance and identify key characteristics.
    Writes survey results to workspace.
    """
    
    def run(self, query: str, documents: List[dict], index, namespace: str) -> dict:
        """Survey documents and classify relevance"""
        
        survey_results = []
        
        for doc in documents:
            doc_name = doc.get('filename', 'Unknown')
            
            try:
                # Get sample chunks from doc
                doc_embedding = self.get_embedding(f"summary of {doc_name}")
                if doc_embedding:
                    results = index.query(
                        vector=doc_embedding,
                        top_k=5,
                        include_metadata=True,
                        namespace=namespace,
                        filter={"filename": {"$eq": doc_name}}
                    )
                    
                    sample_text = " ".join([
                        m.get('metadata', {}).get('text', '')[:500]
                        for m in results.get('matches', [])
                    ])[:2500]
                    
                    # Classify document
                    classify_prompt = f"""Quickly classify this document's relevance to the query.

QUERY: {query}
DOCUMENT: {doc_name}
SAMPLE CONTENT: {sample_text}

Return JSON:
{{"relevance": "high|medium|low|none", "doc_type": "report|policy|email|news|presentation|other", "key_topics": ["topic1", "topic2"], "date_context": "year or period mentioned", "summary": "1 sentence summary"}}"""
                    
                    classify_response = self.call_llm(classify_prompt, "Classify document. Return JSON.", max_tokens=300)
                    
                    try:
                        json_match = re.search(r'\{[\s\S]*?\}', classify_response)
                        if json_match:
                            classification = json.loads(json_match.group())
                            classification['document'] = doc_name
                            classification['chunks_available'] = doc.get('chunks', 0)
                            survey_results.append(classification)
                    except:
                        survey_results.append({
                            'document': doc_name,
                            'relevance': 'medium',
                            'doc_type': 'unknown',
                            'key_topics': [],
                            'summary': 'Classification failed'
                        })
            except Exception as e:
                self.log(f"Error surveying {doc_name}: {e}")
        
        # Save survey results
        self.workspace.write_json("survey_results.json", {
            "query": query,
            "total_documents": len(documents),
            "surveyed": len(survey_results),
            "results": survey_results,
            "high_relevance": [r['document'] for r in survey_results if r.get('relevance') == 'high'],
            "medium_relevance": [r['document'] for r in survey_results if r.get('relevance') == 'medium']
        })
        
        self.log(f"Surveyed {len(survey_results)} documents")
        
        return {
            "surveyed": len(survey_results),
            "high_relevance": len([r for r in survey_results if r.get('relevance') == 'high']),
            "medium_relevance": len([r for r in survey_results if r.get('relevance') == 'medium']),
            "results": survey_results
        }


class PerDocSummarizerAgent(BaseAgent):
    """
    Creates structured summaries for each document.
    Writes summaries to workspace/summaries/
    Extracts detailed data points, quotes, and actor information.
    Enhanced with better organization for frontend display.
    """
    
    def run(self, doc_name: str, chunks: List[str], query: str, sub_questions: List[str]) -> dict:
        """Create a structured summary of a single document"""
        
        # Combine chunks into context - use more chunks for better coverage
        context = "\n\n---\n\n".join(chunks[:80])  # First 80 chunks for comprehensive analysis
        
        prompt = f"""You are a research analyst extracting detailed information from a document.

DOCUMENT: {doc_name}
RESEARCH QUERY: {query}

SUB-QUESTIONS TO ADDRESS:
{chr(10).join(['- ' + q for q in sub_questions])}

DOCUMENT CONTENT:
{context}

═══════════════════════════════════════════════════════════════════
EXTRACTION INSTRUCTIONS:
═══════════════════════════════════════════════════════════════════

Extract COMPREHENSIVE information. Be thorough and specific:
- Include ALL specific numbers, percentages, dollar amounts, and dates
- Extract VERBATIM quotes (important statements exactly as written)
- Identify ALL actors/organizations mentioned and their specific roles
- Note any recommendations, conclusions, or action items
- Identify gaps, limitations, or areas needing further research

Return a detailed JSON structure optimized for visual display:

{{
    "document": "{doc_name}",
    "document_type": "specific type (e.g., 'Policy Report', 'Evaluation Study', 'Strategy Document', 'Meeting Minutes', 'Research Paper')",
    "date_context": "specific dates, time period covered, or publication date if mentioned",
    "relevance_to_query": "high|medium|low",
    
    "quick_summary": {{
        "one_liner": "Single sentence capturing the document's core message (max 20 words)",
        "key_takeaway": "The most important insight from this document in 1-2 sentences",
        "relevance_explanation": "Why this document matters for the research query (1 sentence)"
    }},
    
    "executive_summary": "3-4 sentence comprehensive overview of main content",
    
    "highlights": {{
        "top_stat": {{"label": "Most significant metric name", "value": "The number/percentage", "context": "Brief context"}},
        "key_actor": {{"name": "Most important actor/org", "role": "Their primary role"}},
        "standout_quote": "Single most impactful quote from document"
    }},
    
    "key_findings": [
        {{
            "id": 1,
            "finding": "Specific finding statement",
            "category": "outcome|process|challenge|success|recommendation|data",
            "importance": "critical|high|medium",
            "evidence": "Direct quote or specific data supporting this finding",
            "relevance": "How this directly addresses the research query"
        }}
    ],
    
    "data_points": [
        {{
            "id": 1,
            "category": "financial|impact|participation|timeline|comparison",
            "metric": "What was measured/reported",
            "value": "Specific number/percentage/amount (e.g., '$1.5 billion', '45%', '2023-2025')",
            "time_period": "When this was measured (e.g., '2018-2022', 'As of 2024', 'Annual')",
            "scope": "Geographic/organizational scope (e.g., 'Global', 'LMICs', 'G20 countries')",
            "trend": "increasing|decreasing|stable|new|null if unknown"
        }}
    ],
    
    "actors_mentioned": [
        {{
            "id": 1,
            "actor": "Name of organization/country/person",
            "actor_type": "organization|government|ngo|multilateral|private_sector|individual|coalition",
            "role": "Specific role, action, or position described in the document",
            "influence_level": "primary|secondary|mentioned",
            "relationship": "How they relate to other actors (if mentioned)"
        }}
    ],
    
    "recommendations": [
        {{
            "id": 1,
            "recommendation": "Specific recommendation statement",
            "target_audience": "Who should act on this",
            "priority": "high|medium|low",
            "timeframe": "immediate|short-term|long-term|unspecified"
        }}
    ],
    
    "challenges_gaps": [
        {{
            "id": 1,
            "type": "challenge|gap|limitation|risk",
            "description": "Specific challenge or gap identified",
            "severity": "critical|significant|moderate|minor"
        }}
    ],
    
    "key_quotes": [
        {{
            "id": 1,
            "quote": "Exact verbatim quote from the document",
            "context": "Brief context about what this quote refers to",
            "significance": "Why this quote matters"
        }}
    ],
    
    "themes": ["theme1", "theme2", "theme3"],
    
    "unique_contribution": "What specific information does this document provide that might not be in other documents?",
    
    "connections": {{
        "related_topics": ["topic that connects to broader research"],
        "follow_up_questions": ["Question this document raises but doesn't answer"]
    }}
}}

IMPORTANT GUIDELINES:
- Extract at least 5-7 key findings if the document is substantial
- Include at least 3-5 specific data points (numbers, $, %, dates)
- List ALL significant actors/organizations with their roles
- Include at least 3-5 verbatim quotes with context
- Assign appropriate categories and importance levels
- The "highlights" section should capture the most impactful elements at a glance
- Be specific and detailed in all extractions"""

        response = self.call_llm(prompt, "Extract detailed structured summary. Return JSON with specific data, quotes, and actor information.", max_tokens=4000)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                summary = json.loads(json_match.group())
                
                # Save to workspace
                safe_name = re.sub(r'[^\w\-.]', '_', doc_name)[:50]
                self.workspace.write_json(f"summaries/{safe_name}.json", summary)
                
                self.log(f"Summarized {doc_name}: {len(summary.get('key_findings', []))} findings")
                return summary
        except Exception as e:
            self.log(f"Error summarizing {doc_name}: {e}")
            return {"document": doc_name, "error": str(e)}
        
        return {"document": doc_name, "error": "Failed to parse summary"}


class CrossDocCompareAgent(BaseAgent):
    """
    Compares findings across multiple documents.
    Identifies patterns, contradictions, evolution, and cross-cutting themes.
    """
    
    def run(self, query: str) -> dict:
        """Compare findings across all summarized documents"""
        
        # Read all summaries from workspace
        summary_files = self.workspace.list_files("summaries")
        all_summaries = []
        
        for fname in summary_files:
            summary = self.workspace.read_json(f"summaries/{fname}")
            if summary:
                all_summaries.append(summary)
        
        if not all_summaries:
            return {"error": "No summaries available for comparison"}
        
        # Prepare comprehensive comparison context
        summaries_text = ""
        all_actors = set()
        all_data_metrics = []
        
        for idx, s in enumerate(all_summaries):
            doc_num = idx + 1
            summaries_text += f"\n\n═══ [{doc_num}] {s.get('document', 'Unknown')} ═══\n"
            summaries_text += f"Type: {s.get('document_type', 'Unknown')}\n"
            summaries_text += f"Date/Period: {s.get('date_context', 'Unknown')}\n"
            summaries_text += f"Summary: {s.get('executive_summary', 'N/A')}\n"
            summaries_text += f"Key Findings:\n"
            for kf in s.get('key_findings', []):
                summaries_text += f"  • {kf.get('finding', '')}\n"
            summaries_text += f"Data Points:\n"
            for dp in s.get('data_points', []):
                summaries_text += f"  • {dp.get('metric', '')}: {dp.get('value', '')}\n"
                all_data_metrics.append(dp)
            summaries_text += f"Actors: {[a.get('actor', '') for a in s.get('actors_mentioned', [])]}\n"
            for a in s.get('actors_mentioned', []):
                all_actors.add(a.get('actor', ''))
            summaries_text += f"Recommendations: {s.get('recommendations', [])}\n"
            summaries_text += f"Gaps: {s.get('gaps_limitations', [])}\n"
        
        prompt = f"""You are a senior research analyst performing cross-document comparison.

RESEARCH QUERY: {query}

DOCUMENTS ANALYZED ({len(all_summaries)} documents):
{summaries_text[:15000]}

═══════════════════════════════════════════════════════════════════
COMPARISON TASK:
═══════════════════════════════════════════════════════════════════

Perform COMPREHENSIVE cross-document analysis to identify:
1. Common themes that appear across multiple documents
2. Any contradictions or tensions between documents
3. Evolution of topics/positions over time (if dates allow)
4. Unique contributions from each document
5. Areas of consensus
6. Data trends and patterns
7. Collective gaps in the corpus

Return detailed JSON:
{{
    "common_themes": [
        {{
            "theme": "Theme name (be specific)",
            "description": "Detailed description of this theme",
            "documents": ["list of document numbers where this appears"],
            "evidence": "Specific evidence from the documents"
        }}
    ],
    "contradictions": [
        {{
            "issue": "What the contradiction is about",
            "details": "Detailed explanation of the conflicting positions",
            "documents_involved": ["doc numbers involved"],
            "resolution_possible": "Can this be resolved? How?"
        }}
    ],
    "evolution_over_time": [
        {{
            "aspect": "What changed",
            "timeline": "Description of how it evolved",
            "documents": ["doc numbers showing this evolution"]
        }}
    ],
    "unique_contributions": [
        {{
            "document": "Document number",
            "unique_insight": "What this document uniquely provides"
        }}
    ],
    "consensus_findings": [
        "Finding that multiple documents agree on (be specific)"
    ],
    "data_synthesis": [
        "Key data trend or aggregation across documents"
    ],
    "actor_relationships": [
        {{
            "actor1": "Actor name",
            "actor2": "Actor name", 
            "relationship": "How they relate (collaborates, funds, influences, etc.)",
            "documents": ["doc numbers mentioning this"]
        }}
    ],
    "gaps_across_docs": [
        "What information is missing from ALL documents collectively"
    ],
    "key_patterns": [
        "Important pattern identified across the corpus"
    ]
}}

Be thorough - identify at least 5 common themes, all contradictions, and comprehensive consensus findings."""

        response = self.call_llm(prompt, "Perform comprehensive cross-document comparison. Return detailed JSON.", max_tokens=5000)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                comparison = json.loads(json_match.group())
                
                # Save comparison to workspace
                self.workspace.write_json("cross_doc_comparison.json", comparison)
                
                self.log(f"Compared {len(all_summaries)} documents: {len(comparison.get('common_themes', []))} themes, {len(comparison.get('contradictions', []))} contradictions")
                return comparison
        except Exception as e:
            self.log(f"Error in cross-doc comparison: {e}")
            return {"error": str(e)}
        
        return {"error": "Failed to parse comparison"}


class CitationAgent(BaseAgent):
    """
    Ensures all claims in the final answer are properly cited.
    Validates citations against source documents.
    """
    
    def run(self, draft_answer: str, summaries: List[dict]) -> dict:
        """Review and enhance citations in the answer"""
        
        # Build source reference
        source_map = {}
        for idx, s in enumerate(summaries):
            doc_name = s.get('document', f'Document {idx+1}')
            source_map[idx+1] = {
                'name': doc_name,
                'summary': s.get('executive_summary', ''),
                'key_findings': s.get('key_findings', [])
            }
        
        prompt = f"""Review this answer and ensure all claims are properly cited.

DRAFT ANSWER:
{draft_answer[:8000]}

SOURCE DOCUMENTS:
{json.dumps(source_map, indent=2)[:4000]}

Review the answer and:
1. Identify any uncited claims
2. Add missing citations where possible
3. Flag claims that cannot be verified from sources

Return JSON:
{{
    "uncited_claims": ["claim without citation"],
    "added_citations": [{{"claim": "the claim", "source": "doc name or number", "quote": "supporting quote"}}],
    "unverifiable_claims": ["claims that cannot be verified from available sources"],
    "citation_quality_score": 0-100,
    "suggestions": ["how to improve citations"]
}}"""

        response = self.call_llm(prompt, "Review citations. Return JSON.", max_tokens=2000)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                review = json.loads(json_match.group())
                
                self.workspace.write_json("citation_review.json", review)
                self.log(f"Citation review: {review.get('citation_quality_score', 0)}% quality score")
                return review
        except Exception as e:
            self.log(f"Error in citation review: {e}")
            return {"error": str(e)}
        
        return {"error": "Failed to parse citation review"}


class SynthesisAgent(BaseAgent):
    """
    Creates the final comprehensive answer by synthesizing all agent outputs.
    Generates research-grade, analytically rigorous reports with explicit frameworks.
    """
    
    # Keywords that indicate extraction/list queries (simple output needed)
    EXTRACTION_KEYWORDS = [
        'list all', 'list the', 'list of',
        'what organizations', 'what programs', 'what entities', 'what actors',
        'who are the', 'who is mentioned', 'who are mentioned',
        'which organizations', 'which programs', 'which entities',
        'name all', 'name the',
        'enumerate', 'give me a list'
    ]
    
    # Keywords that indicate ANALYTICAL queries (should NOT be extraction)
    ANALYTICAL_KEYWORDS = [
        'pattern', 'patterns', 'theme', 'themes', 'trend', 'trends',
        'analyze', 'analysis', 'relationship', 'relationships',
        'compare', 'comparison', 'evolution', 'change', 'changes',
        'dynamics', 'mechanism', 'mechanisms', 'impact', 'influence',
        'how', 'why', 'explain', 'assess', 'evaluate', 'implications',
        'strategic', 'gaps', 'tensions', 'contradictions'
    ]
    
    def _is_extraction_query(self, query: str, query_type: str) -> bool:
        """Detect if this is a simple extraction query that needs list-style output."""
        query_lower = query.lower().strip()
        
        # FIRST: Check if query contains analytical keywords - these are NEVER extraction
        for keyword in self.ANALYTICAL_KEYWORDS:
            if keyword in query_lower:
                return False
        
        if query_type == 'extraction':
            return True
        
        for keyword in self.EXTRACTION_KEYWORDS:
            if keyword in query_lower:
                return True
        
        extraction_patterns = [
            r'^what\s+(specific\s+)?(organizations|programs|entities|actors|people|names)\b',
            r'^who\s+(are|is)\s+(mentioned|involved|participating)',
            r'^list\s+(all\s+)?(the\s+)?',
            r'^name\s+(all\s+)?(the\s+)?',
        ]
        
        for pattern in extraction_patterns:
            if re.search(pattern, query_lower):
                return True
        
        return False
    
    def _build_extraction_prompt(self, query: str, all_summaries: list, 
                                  source_mapping: dict, all_actors: list,
                                  all_data_points: list) -> dict:
        """Build a simple, focused prompt for extraction queries."""
        
        source_list = "\n".join([f"[{idx}] {info['document']}" for idx, info in source_mapping.items()])
        
        actors_by_doc = {}
        for actor in all_actors:
            doc_num = actor.get('source', 1)
            if doc_num not in actors_by_doc:
                actors_by_doc[doc_num] = []
            actors_by_doc[doc_num].append({
                'actor': actor.get('actor', ''),
                'role': actor.get('role', '')
            })
        
        actors_section = ""
        for doc_num, actors in actors_by_doc.items():
            doc_name = source_mapping.get(doc_num, {}).get('document', f'Doc {doc_num}')
            actors_section += f"\nFrom [{doc_num}] {doc_name}:\n"
            for a in actors:
                actors_section += f"  • {a['actor']}: {a['role']}\n"
        
        findings_section = ""
        for idx, s in enumerate(all_summaries):
            doc_num = idx + 1
            doc_name = s.get('document', f'Document {doc_num}')
            findings_section += f"\n[{doc_num}] {doc_name}:\n"
            for kf in s.get('key_findings', [])[:8]:
                findings_section += f"  • {kf.get('finding', '')}\n"
        
        prompt = f"""QUERY: {query}

SOURCE DOCUMENTS:
{source_list}

ACTORS/ENTITIES EXTRACTED:
{actors_section}

KEY FINDINGS BY DOCUMENT:
{findings_section}

The user is asking for a LIST/EXTRACTION, not a deep analysis.

Your response should be:
1. CONCISE - Just answer the question directly
2. LIST FORMAT - Use bullet points or tables for easy scanning
3. CITE SOURCES - Use [1], [2], etc. to show which document each item comes from
4. NO FLUFF - Skip methodology sections, analytical frameworks

REQUIRED FORMAT:

## Summary
1-2 sentences summarizing what you found.

## [Relevant Section]
| Item | Description | Source |
|------|-------------|--------|
| ... | ... | [1], [2] |

## Sources
1. Document name
2. Document name
..."""

        system_prompt = """You are a helpful assistant. When the user asks for a list or extraction:
- Be direct and concise
- Use tables or bullet points
- Cite sources with [1], [2] format  
- Skip methodology/framework sections"""

        return {
            "prompt": prompt,
            "system": system_prompt,
            "is_extraction": True
        }
    
    def run(self, query: str, sub_questions: List[str], doc_number_map: dict = None) -> dict:
        """Synthesize all findings into final answer with research-grade rigor
        
        Args:
            query: The analysis query
            sub_questions: List of sub-questions from planning
            doc_number_map: Mapping of document filename -> citation number for consistency
        """
        
        plan = self.workspace.read_json("plan.json") or {}
        survey = self.workspace.read_json("survey_results.json") or {}
        comparison = self.workspace.read_json("cross_doc_comparison.json") or {}
        
        query_type = plan.get('query_type', 'analytical')
        
        summary_files = self.workspace.list_files("summaries")
        all_summaries = []
        for fname in summary_files:
            summary = self.workspace.read_json(f"summaries/{fname}")
            if summary:
                all_summaries.append(summary)
        
        # Build source_mapping using provided doc_number_map for consistent citations
        source_mapping = {}
        doc_type_counts = {}
        for s in all_summaries:
            doc_name = s.get('document', 'Unknown')
            doc_type = s.get('document_type', 'Unknown')
            doc_type_counts[doc_type] = doc_type_counts.get(doc_type, 0) + 1
            
            # Use provided doc_number_map or fall back to sequential numbering
            if doc_number_map and doc_name in doc_number_map:
                doc_num = doc_number_map[doc_name]
            else:
                # Fallback: assign based on position in all_summaries
                doc_num = len(source_mapping) + 1
            
            source_mapping[doc_num] = {
                'document': doc_name,
                'type': doc_type,
                'summary': s.get('executive_summary', '')
            }
        
        source_list = "\n".join([f"[{idx}] {info['document']} ({info['type']})" for idx, info in sorted(source_mapping.items())])
        source_type_summary = ", ".join([f"{count} {dtype}" for dtype, count in doc_type_counts.items()])
        
        is_single_doc = len(all_summaries) == 1
        is_extraction_query = self._is_extraction_query(query, query_type)
        
        all_data_points = []
        all_quotes = []
        all_actors = []
        quotes_by_source = {}
        
        for s in all_summaries:
            doc_name = s.get('document', 'Unknown')
            # Use consistent doc_num from mapping
            doc_num = doc_number_map.get(doc_name, 1) if doc_number_map else 1
            quotes_by_source[doc_num] = []
            
            for dp in s.get('data_points', []):
                dp['source'] = doc_num
                all_data_points.append(dp)
            for q in s.get('key_quotes', []):
                all_quotes.append({'quote': q, 'source': doc_num})
                quotes_by_source[doc_num].append(q)
            for a in s.get('actors_mentioned', []):
                a['source'] = doc_num
                all_actors.append(a)
        
        sources_with_quotes = [src for src, quotes in quotes_by_source.items() if len(quotes) > 0]
        
        if is_extraction_query:
            return self._build_extraction_prompt(
                query=query,
                all_summaries=all_summaries,
                source_mapping=source_mapping,
                all_actors=all_actors,
                all_data_points=all_data_points
            )
        
        if is_single_doc:
            single_doc_info = all_summaries[0]
            prompt = f"""You are an analyst providing a DIRECT and CONCISE answer based on a single document.

RESEARCH QUERY: {query}

SOURCE DOCUMENT:
[1] {single_doc_info.get('document', 'Document')} ({single_doc_info.get('document_type', 'Unknown type')})

DOCUMENT SUMMARY:
{single_doc_info.get('executive_summary', 'N/A')}

KEY FINDINGS FROM DOCUMENT:
{chr(10).join(['• ' + kf.get('finding', '') for kf in single_doc_info.get('key_findings', [])[:10]])}

DATA POINTS:
{chr(10).join(['• ' + dp.get('metric', '') + ': ' + str(dp.get('value', '')) for dp in single_doc_info.get('data_points', [])[:10]])}

ACTORS/ENTITIES MENTIONED:
{chr(10).join(['• ' + a.get('actor', '') + ': ' + a.get('role', '') for a in single_doc_info.get('actors_mentioned', [])[:15]])}

KEY QUOTES:
{chr(10).join(['"' + (q.get('quote', q) if isinstance(q, dict) else q)[:300] + '..."' for q in single_doc_info.get('key_quotes', [])[:5]])}

Provide a direct, focused answer. Cite as [1] for all references."""

            system_prompt = """You are a helpful analyst. When analyzing a SINGLE document:
- Be direct and concise
- Focus on answering the specific question
- Extract specific names, numbers, and facts
- Acknowledge that findings are from a single source"""

            return {
                "prompt": prompt,
                "system": system_prompt,
                "docs_analyzed": 1,
                "source_mapping": source_mapping,
                "is_single_doc": True
            }
        
        # Multi-document analytical synthesis
        synthesis_context = f"""
RESEARCH QUERY: {query}

SUB-QUESTIONS INVESTIGATED:
{chr(10).join(['  • ' + q for q in sub_questions])}

SOURCE DOCUMENTS:
{source_list}

DOCUMENT SURVEY:
- Total documents: {survey.get('total_documents', 0)}
- High relevance: {len(survey.get('high_relevance', []))}
- Medium relevance: {len(survey.get('medium_relevance', []))}

PER-DOCUMENT SUMMARIES:
"""
        
        for idx, s in enumerate(all_summaries):
            doc_num = idx + 1
            synthesis_context += f"\n[{doc_num}] {s.get('document', 'Unknown')}\n"
            synthesis_context += f"Type: {s.get('document_type', 'Unknown')}\n"
            synthesis_context += f"Summary: {s.get('executive_summary', 'N/A')}\n"
            synthesis_context += f"Key Findings:\n"
            for kf in s.get('key_findings', [])[:5]:
                synthesis_context += f"  • {kf.get('finding', '')}\n"
        
        synthesis_context += f"\nCROSS-DOCUMENT THEMES:\n"
        for theme in comparison.get('common_themes', [])[:5]:
            synthesis_context += f"  • {theme.get('theme', '')}\n"
        
        synthesis_context += f"\nCONSENSUS FINDINGS:\n"
        for cf in comparison.get('consensus_findings', [])[:5]:
            synthesis_context += f"  • {cf}\n"
        
        prompt = f"""You are a senior research analyst producing a comprehensive analytical report.

{synthesis_context[:20000]}

Create a thorough research report with:
1. Executive Summary
2. Key Findings (organized by theme/mechanism)
3. Quantitative Evidence Summary (table)
4. Cross-Document Patterns
5. Evidence Gaps
6. Key Quotes (from multiple sources)
7. Conclusion

Use [1], [2], [3] format for ALL citations. Cite from multiple sources throughout."""

        system_prompt = """You are a senior research analyst. Your reports must:
- Cite from multiple different sources
- Organize findings around mechanisms, not just categories
- Acknowledge source limitations
- Be thorough and specific"""

        return {
            "prompt": prompt,
            "system": system_prompt,
            "docs_analyzed": len(all_summaries),
            "source_mapping": source_mapping,
            "sources_with_quotes": sources_with_quotes
        }


# ==========================================
# AGENTIC RESEARCH SYSTEM
# ==========================================

class ReflectionAgent(BaseAgent):
    """Evaluates answer quality and identifies gaps."""
    
    def run(self, query: str, current_answer: str, sources_used: list, iteration: int) -> dict:
        prompt = f"""You are a critical research reviewer evaluating an AI-generated answer.

ORIGINAL QUERY: {query}

CURRENT ANSWER (Iteration {iteration}):
{current_answer[:8000]}

SOURCES USED: {len(sources_used)} documents

Rate the answer on:
1. COMPLETENESS (0-100): Does it fully answer the query?
2. SPECIFICITY (0-100): Does it provide concrete details?
3. ACCURACY (0-100): Is it well-supported by sources?
4. ACTIONABILITY (0-100): Is it useful for the user?

If OVERALL SCORE >= 80 AND no critical gaps → Answer is SATISFACTORY
If OVERALL SCORE < 80 OR critical gaps exist → Need MORE RESEARCH

Return JSON:
{{
    "is_satisfactory": true/false,
    "quality_score": 0-100,
    "scores": {{"completeness": 0-100, "specificity": 0-100, "accuracy": 0-100, "actionability": 0-100}},
    "critique": "2-3 sentence evaluation",
    "gaps": [{{"gap": "description", "severity": "critical/moderate/minor"}}],
    "follow_up_questions": ["specific question to fill gap"],
    "strengths": ["what the answer does well"],
    "recommendation": "one sentence on what to do next"
}}"""

        response = self.call_llm(prompt, "Evaluate answer quality. Return JSON.", max_tokens=2000)
        
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                result = json.loads(json_match.group())
                self.log(f"Reflection: score={result.get('quality_score', 0)}, satisfactory={result.get('is_satisfactory', False)}")
                return result
        except Exception as e:
            self.log(f"Error parsing reflection: {e}")
        
        return {
            "is_satisfactory": False,
            "quality_score": 50,
            "gaps": [{"gap": "Unable to evaluate", "severity": "moderate"}],
            "follow_up_questions": [],
            "critique": "Unable to evaluate answer quality"
        }


class GapFillerAgent(BaseAgent):
    """Investigates specific questions to fill gaps in the analysis."""
    
    def run(self, question: str, documents: list, index, namespace: str) -> dict:
        q_embedding = self.get_embedding(question)
        if not q_embedding:
            return {"question": question, "findings": [], "error": "Failed to embed question"}
        
        results = index.query(
            vector=q_embedding,
            top_k=15,
            include_metadata=True,
            namespace=namespace
        )
        
        chunks_text = []
        sources = set()
        for match in results.get('matches', []):
            text = match.get('metadata', {}).get('text', '')
            filename = match.get('metadata', {}).get('filename', 'Unknown')
            if text:
                chunks_text.append(f"[{filename}]: {text}")
                sources.add(filename)
        
        if not chunks_text:
            return {"question": question, "findings": [], "sources": [], "answer": "No relevant information found"}
        
        context = "\n\n---\n\n".join(chunks_text[:10])
        
        prompt = f"""Based on the following document excerpts, answer this specific question:

QUESTION: {question}

DOCUMENT EXCERPTS:
{context}

Provide a FOCUSED, SPECIFIC answer that directly addresses the question.
Include specific names, numbers, dates, and facts where available."""

        answer = self.call_llm(prompt, "Answer the question based on documents.", max_tokens=1500)
        
        return {
            "question": question,
            "answer": answer,
            "sources": list(sources),
            "chunks_analyzed": len(chunks_text)
        }


class IterativeResearcher:
    """Coordinates iterative research with self-questioning and reflection."""
    
    MAX_ITERATIONS = 3
    
    def __init__(self, workspace, llm_caller, embedding_func, index, namespace):
        self.workspace = workspace
        self.call_llm = llm_caller
        self.get_embedding = embedding_func
        self.index = index
        self.namespace = namespace
        
        self.reflection_agent = ReflectionAgent(workspace, llm_caller, embedding_func)
        self.gap_filler = GapFillerAgent(workspace, llm_caller, embedding_func)
        self.iteration_history = []
    
    def research(self, query: str, initial_answer: str, sources: list, 
                 documents: list, synthesizer) -> Generator:
        current_answer = initial_answer
        current_sources = sources
        iteration = 1
        
        while iteration <= self.MAX_ITERATIONS:
            yield {"type": "iteration_start", "iteration": iteration, "message": f"🔄 Research iteration {iteration}/{self.MAX_ITERATIONS}"}
            yield {"type": "reflection_start", "message": "🤔 Evaluating answer quality..."}
            
            reflection = self.reflection_agent.run(query=query, current_answer=current_answer, sources_used=current_sources, iteration=iteration)
            
            yield {
                "type": "reflection_result",
                "quality_score": reflection.get("quality_score", 0),
                "is_satisfactory": reflection.get("is_satisfactory", False),
                "critique": reflection.get("critique", ""),
                "gaps": reflection.get("gaps", []),
                "follow_up_questions": reflection.get("follow_up_questions", [])
            }
            
            self.iteration_history.append({
                "iteration": iteration,
                "quality_score": reflection.get("quality_score", 0),
                "gaps_found": len(reflection.get("gaps", [])),
                "questions_generated": len(reflection.get("follow_up_questions", []))
            })
            
            if reflection.get("is_satisfactory", False):
                yield {"type": "research_complete", "message": f"✅ Answer satisfactory after {iteration} iteration(s)", "final_score": reflection.get("quality_score", 0), "iterations": iteration}
                return current_answer
            
            follow_up_questions = reflection.get("follow_up_questions", [])[:3]
            
            if not follow_up_questions:
                yield {"type": "no_questions", "message": "No follow-up questions generated"}
                return current_answer
            
            gap_findings = []
            for q_idx, question in enumerate(follow_up_questions):
                yield {"type": "investigating", "question": question, "question_num": q_idx + 1, "total_questions": len(follow_up_questions), "message": f"🔍 Investigating: {question[:100]}..."}
                
                finding = self.gap_filler.run(question=question, documents=documents, index=self.index, namespace=self.namespace)
                gap_findings.append(finding)
                
                yield {"type": "finding", "question": question, "sources_found": len(finding.get("sources", [])), "preview": finding.get("answer", "")[:200] + "..."}
            
            yield {"type": "enhancing", "message": "📝 Enhancing answer with new findings..."}
            
            enhancement_context = "\n\n".join([f"**Q: {f['question']}**\nA: {f['answer']}" for f in gap_findings if f.get('answer')])
            
            enhance_prompt = f"""Enhance this answer with new research findings.

ORIGINAL QUERY: {query}

CURRENT ANSWER:
{current_answer[:6000]}

NEW RESEARCH FINDINGS:
{enhancement_context}

GAPS IDENTIFIED:
{json.dumps(reflection.get('gaps', []), indent=2)}

Create an ENHANCED version incorporating new findings while maintaining structure."""

            enhanced_answer = self.call_llm(enhance_prompt, "Enhance the answer with new findings.", max_tokens=4000)
            
            current_answer = enhanced_answer
            iteration += 1
            
            yield {"type": "iteration_complete", "iteration": iteration - 1, "answer_length": len(current_answer)}
        
        yield {"type": "max_iterations", "message": f"⚠️ Max iterations ({self.MAX_ITERATIONS}) reached", "final_score": reflection.get("quality_score", 0)}
        
        return current_answer


# ==========================================
# ORCHESTRATOR
# ==========================================

# Utility query patterns - these should NOT run the full analysis pipeline
UTILITY_QUERY_PATTERNS = [
    'list all documents', 'list the documents', 'show all documents',
    'provide citations', 'bibliography', 'footnote format', 'references format',
    'mla format', 'apa format', 'chicago format', 'format as',
    'list sources', 'list files', 'which documents have', 'what documents contain',
    'export as', 'create a list of documents', 'table of documents',
    'how many documents', 'count of documents', 'number of documents',
    'document names', 'file names', 'list of files'
]

class DeepAgentOrchestrator:
    """Main orchestrator that coordinates all sub-agents."""
    
    def __init__(self, llm_caller, llm_streamer, embedding_func, index, namespace: str):
        self.call_llm = llm_caller
        self.stream_llm = llm_streamer
        self.get_embedding = embedding_func
        self.index = index
        self.namespace = namespace
        self.workspace = None
    
    def _is_utility_query(self, query: str) -> bool:
        """Detect if query is a utility/listing request that doesn't need full analysis.
        Uses pattern matching OR LLM classification.
        """
        query_lower = query.lower().strip()
        
        # Method 1: Pattern matching (fast)
        for pattern in UTILITY_QUERY_PATTERNS:
            if pattern in query_lower:
                print(f"[UTILITY-DETECT] Pattern match: '{pattern}' in query")
                return True
        
        # Method 2: LLM classification (more intelligent)
        try:
            classification_prompt = f"""Classify this query into ONE of these categories:

QUERY: "{query}"

CATEGORIES:
1. UTILITY - Simple requests like:
   - Listing/counting documents or files
   - Formatting requests (citations, bibliography, MLA/APA format)
   - Document metadata questions (which documents have X, how many pages)
   - Export/conversion requests
   - Simple yes/no questions about document properties

2. ANALYTICAL - Complex requests requiring deep analysis like:
   - Finding patterns, themes, or trends across documents
   - Comparing and contrasting information
   - Identifying relationships, actors, or dynamics
   - Synthesizing findings or drawing conclusions
   - Answering "how" or "why" questions requiring interpretation

Return ONLY one word: UTILITY or ANALYTICAL"""

            response = self.call_llm(classification_prompt, "Classify the query. Return only UTILITY or ANALYTICAL.", max_tokens=10)
            response_clean = response.strip().upper()
            
            if "UTILITY" in response_clean:
                print(f"[UTILITY-DETECT] LLM classified as UTILITY")
                return True
            else:
                print(f"[UTILITY-DETECT] LLM classified as ANALYTICAL")
                return False
        except Exception as e:
            print(f"[UTILITY-DETECT] LLM classification failed: {e}, defaulting to analytical")
            return False
    
    def _handle_utility_query(self, query: str, documents: List[dict]) -> Generator:
        """Handle utility queries directly without full analysis pipeline."""
        session_id = self.workspace.session_id
        doc_names = [d.get('filename', 'Unknown') for d in documents]
        
        yield self._event("status", {"message": "Processing document listing request..."})
        yield self._event("phase", {"phase": 1, "name": "Document Analysis", "status": "running"})
        
        # Build document info by scanning each document
        doc_info_list = []
        for idx, doc in enumerate(documents):
            doc_name = doc.get('filename', f'Document {idx+1}')
            doc_pages = doc.get('pages', 'Unknown')
            doc_chunks = doc.get('chunks', 0)
            
            # Get sample content to analyze format
            try:
                doc_embedding = self.get_embedding(f"citations references footnotes from {doc_name}")
                if doc_embedding:
                    doc_results = self.index.query(
                        vector=doc_embedding,
                        top_k=20,
                        include_metadata=True,
                        namespace=self.namespace,
                        filter={"filename": {"$eq": doc_name}}
                    )
                    sample_chunks = [m.get('metadata', {}).get('text', '')[:500] for m in doc_results.get('matches', [])]
                    sample_text = "\n".join(sample_chunks)[:3000]
                else:
                    sample_text = ""
            except Exception as e:
                sample_text = ""
            
            doc_info_list.append({
                "name": doc_name,
                "pages": doc_pages,
                "chunks": doc_chunks,
                "sample": sample_text
            })
            
            yield self._event("progress", {"current": idx + 1, "total": len(documents), "document": doc_name})
        
        yield self._event("phase", {"phase": 1, "name": "Document Analysis", "status": "complete"})
        yield self._event("phase", {"phase": 2, "name": "Generating Response", "status": "running"})
        
        # Build the prompt for the LLM
        doc_details = "\n".join([
            f"[{idx+1}] {d['name']} ({d['pages']} pages, {d['chunks']} chunks)\nSample content:\n{d['sample'][:1500]}\n"
            for idx, d in enumerate(doc_info_list)
        ])
        
        prompt = f"""USER REQUEST: "{query}"

DOCUMENTS AVAILABLE ({len(doc_info_list)} total):
{doc_details}

═══════════════════════════════════════════════════════════════════
YOUR TASK
═══════════════════════════════════════════════════════════════════

Answer the user's request EXACTLY as they asked. 

CRITICAL INSTRUCTIONS:
1. Examine ALL {len(doc_info_list)} documents - do not skip any
2. Answer PRECISELY what the user asked for - nothing more, nothing less
3. If the user asks for a specific format (e.g., "list", "table", "footnote format", "citations"), use THAT format
4. If the user asks about document properties (citations, footnotes, formats), check the sample content for evidence
5. Be specific about what you find in EACH document
6. If a document doesn't have what the user is looking for, say so explicitly

FORMAT GUIDELINES:
- Match the format the user requested (if they say "list" use bullets, if they say "table" use a table)
- If no specific format requested, use whatever format best answers the question
- For counting/listing: use clear numbered or bulleted lists
- For comparisons: use tables
- For yes/no questions: give direct answer first, then details

DO NOT:
- Add executive summaries or analytical commentary unless asked
- Skip documents without mentioning them
- Use a fixed format if the user asked for something different"""

        system_prompt = """You are a precise document assistant. Your job is to answer the user's question EXACTLY as they asked it.

Key principles:
1. Answer what was asked, in the format requested
2. Check ALL documents, report on ALL of them
3. Be specific and concrete - give names, numbers, details
4. If a document doesn't match the criteria, explicitly say so
5. Don't add unsolicited analysis or summaries

You are NOT doing deep analysis - you are providing direct, factual responses about the documents."""

        # Stream the response
        full_response = ""
        for chunk in self.stream_llm(prompt, system_prompt, max_tokens=3000):
            full_response += chunk
            yield self._event("content", {"content": chunk})
        
        yield self._event("phase", {"phase": 2, "name": "Generating Response", "status": "complete"})
        
        # Build minimal research insights for consistency
        research_insights = {
            "totals": {
                "findings": len(documents),
                "data_points": 0,
                "actors": 0,
                "quotes": 0,
                "recommendations": 0,
                "gaps": 0
            },
            "survey": {
                "total": len(documents),
                "high_relevance": len(documents),
                "medium_relevance": 0,
                "low_relevance": 0
            },
            "document_summaries": [],
            "cross_doc_analysis": {"themes": [], "contradictions": [], "consensus": []}
        }
        
        # Send sources - use doc_number_map for consistent citation numbers
        sources_list = [
            {"number": self.doc_number_map.get(d.get('filename'), idx+1), "document": d.get('filename', f'Doc {idx+1}')} 
            for idx, d in enumerate(documents)
        ]
        # Sort by number for consistent display
        sources_list.sort(key=lambda x: x["number"])
        yield self._event("sources", {"sources": sources_list})
        
        yield self._event("artifacts", {"files": [], "notes_preview": "", "insights": research_insights})
        yield self._event("complete", {
            "session_id": session_id,
            "docs_analyzed": len(documents),
            "artifacts_generated": 0,
            "suggested_queries": [],
            "quick_questions": [],
            "analysis_data": {"research_insights": research_insights}
        })
    
    def run_analysis(self, query: str, documents: List[dict], project_context: str = "", doc_number_map: dict = None) -> Generator:
        """Run the full deep analysis workflow.
        
        Args:
            query: The analysis query
            documents: List of document dicts with 'filename', 'indexed', 'chunks'
            project_context: Optional project description
            doc_number_map: Optional mapping of filename -> citation number for consistent citations
                           If not provided, will be created from document order
        """
        
        self.workspace = WorkspaceManager()
        session_id = self.workspace.session_id
        
        # Create or use provided document number mapping for consistent citations
        if doc_number_map is None:
            doc_number_map = {doc['filename']: idx + 1 for idx, doc in enumerate(documents)}
        self.doc_number_map = doc_number_map
        
        yield self._event("session", {"session_id": session_id})
        
        # Check for utility queries first - short circuit the heavy analysis
        if self._is_utility_query(query):
            yield self._event("status", {"message": f"📋 Processing document request (session: {session_id})"})
            yield from self._handle_utility_query(query, documents)
            return
        
        yield self._event("status", {"message": f"🚀 Starting DeepAgent analysis (session: {session_id})"})
        
        # Initialize agents
        query_rewriter = QueryRewriteAgent(self.workspace, self.call_llm, self.get_embedding)
        planner = PlannerAgent(self.workspace, self.call_llm, self.get_embedding)
        surveyor = DocumentSurveyAgent(self.workspace, self.call_llm, self.get_embedding)
        summarizer = PerDocSummarizerAgent(self.workspace, self.call_llm, self.get_embedding)
        comparator = CrossDocCompareAgent(self.workspace, self.call_llm, self.get_embedding)
        synthesizer = SynthesisAgent(self.workspace, self.call_llm, self.get_embedding)
        suggested_queries_agent = SuggestedQueriesAgent(self.workspace, self.call_llm, self.get_embedding)
        
        doc_names = [d.get('filename', 'Unknown') for d in documents]
        
        # STEP 0: Query Enhancement
        yield self._event("phase", {"phase": 0, "name": "Query Enhancement", "status": "running"})
        yield self._event("thinking", {"agent": "QueryRewriteAgent", "message": "Analyzing and enhancing query..."})
        
        try:
            query_rewrite_result = query_rewriter.run(query, doc_names, project_context)
        except Exception as qr_error:
            print(f"[DEEP-AGENT] Error in query rewrite: {qr_error}")
            query_rewrite_result = {"rewritten_query": query, "implicit_questions": [], "query_variants": []}
        
        original_query = query
        enhanced_query = query_rewrite_result.get("rewritten_query", query)
        implicit_questions = query_rewrite_result.get("implicit_questions", [])
        query_variants = query_rewrite_result.get("query_variants", [])
        
        yield self._event("query_rewrite", {
            "original_query": original_query,
            "enhanced_query": enhanced_query,
            "implicit_questions": implicit_questions,
            "query_variants": query_variants,
            "clarifications": query_rewrite_result.get("clarifications", []),
            "scope_definition": query_rewrite_result.get("scope_definition", {}),
            "search_keywords": query_rewrite_result.get("search_keywords", [])
        })
        yield self._event("phase", {"phase": 0, "name": "Query Enhancement", "status": "complete"})
        
        analysis_query = enhanced_query
        
        # STEP 1: Planning
        yield self._event("phase", {"phase": 1, "name": "Planning", "status": "running"})
        yield self._event("thinking", {"agent": "PlannerAgent", "message": "Creating execution plan..."})
        
        try:
            plan = planner.run(analysis_query, doc_names, project_context)
        except Exception as plan_error:
            print(f"[DEEP-AGENT] Error in planning: {plan_error}")
            plan = {"todos": [], "sub_questions": ["What are the main findings?"], "query_type": "analytical", "query_understanding": "Analysis request"}
        
        todos = plan.get("todos", [])
        sub_questions = plan.get("sub_questions", [])
        for iq in implicit_questions:
            if iq not in sub_questions:
                sub_questions.append(iq)
        
        yield self._event("plan", {"query_type": plan.get("query_type"), "query_understanding": plan.get("query_understanding"), "todos": todos, "sub_questions": sub_questions})
        yield self._event("phase", {"phase": 1, "name": "Planning", "status": "complete"})
        
        # STEP 2: Document Survey
        yield self._event("phase", {"phase": 2, "name": "Document Survey", "status": "running"})
        yield self._event("thinking", {"agent": "DocumentSurveyAgent", "message": f"Surveying {len(documents)} documents..."})
        
        try:
            self.workspace.update_todo("1", "in_progress")
            survey_result = surveyor.run(analysis_query, documents, self.index, self.namespace)
            self.workspace.update_todo("1", "complete", f"Surveyed {survey_result.get('surveyed', 0)} docs")
        except Exception as survey_error:
            print(f"[DEEP-AGENT] Error in survey: {survey_error}")
            # Fallback: mark all documents as medium relevance
            survey_result = {
                "surveyed": len(documents),
                "high_relevance": 0,
                "medium_relevance": len(documents),
                "results": [{"document": d.get("filename", "Unknown"), "relevance": "medium"} for d in documents]
            }
        
        yield self._event("survey", {"total": survey_result.get("surveyed", 0), "high_relevance": survey_result.get("high_relevance", 0), "medium_relevance": survey_result.get("medium_relevance", 0)})
        yield self._event("phase", {"phase": 2, "name": "Document Survey", "status": "complete"})
        
        # STEP 3: Per-Document Analysis
        yield self._event("phase", {"phase": 3, "name": "Per-Document Analysis", "status": "running"})
        
        # Analyze ALL documents, not just high/medium relevance
        # The survey results still help prioritize, but we don't skip any documents
        all_docs_for_analysis = survey_result.get("results", [])
        
        # Sort by relevance to analyze most relevant first (high > medium > low)
        relevance_order = {"high": 0, "medium": 1, "low": 2, "none": 3}
        all_docs_for_analysis.sort(key=lambda x: relevance_order.get(x.get("relevance", "low"), 2))
        
        yield self._event("thinking", {"agent": "PerDocSummarizerAgent", "message": f"Analyzing all {len(all_docs_for_analysis)} documents..."})
        
        self.workspace.update_todo("2", "in_progress")
        
        summaries = []
        for idx, doc_info in enumerate(all_docs_for_analysis[:20]):  # Increased limit to 20 docs
            doc_name = doc_info.get("document", "Unknown")
            
            try:
                yield self._event("progress", {"current": idx + 1, "total": min(len(all_docs_for_analysis), 20), "document": doc_name})
                yield self._event("thinking", {"agent": "PerDocSummarizerAgent", "message": f"Retrieving content from {doc_name[:40]}..."})
                
                doc_embedding = self.get_embedding(f"content from {doc_name}")
                if doc_embedding:
                    doc_results = self.index.query(
                        vector=doc_embedding,
                        top_k=100,
                        include_metadata=True,
                        namespace=self.namespace,
                        filter={"filename": {"$eq": doc_name}}
                    )
                    
                    chunks = [m.get('metadata', {}).get('text', '') for m in doc_results.get('matches', []) if m.get('metadata', {}).get('text')]
                    
                    if chunks:
                        yield self._event("thinking", {"agent": "PerDocSummarizerAgent", "message": f"Analyzing {len(chunks)} sections from {doc_name[:40]}..."})
                        summary = summarizer.run(doc_name, chunks, analysis_query, sub_questions)
                        summaries.append(summary)
                        yield self._event("thinking", {"agent": "PerDocSummarizerAgent", "message": f"✓ Completed {doc_name[:40]}"})
            except Exception as doc_error:
                print(f"[DEEP-AGENT] Error analyzing document {doc_name}: {doc_error}")
                # Continue with next document instead of crashing
                summaries.append({"document": doc_name, "error": str(doc_error)})
        
        self.workspace.update_todo("2", "complete", f"Analyzed {len(summaries)} documents")
        
        yield self._event("summaries", {"count": len(summaries)})
        yield self._event("phase", {"phase": 3, "name": "Per-Document Analysis", "status": "complete"})
        
        # STEP 4: Cross-Document Comparison
        yield self._event("phase", {"phase": 4, "name": "Cross-Document Comparison", "status": "running"})
        yield self._event("thinking", {"agent": "CrossDocCompareAgent", "message": "Comparing findings across documents..."})
        
        try:
            comparison = comparator.run(analysis_query)
        except Exception as comp_error:
            print(f"[DEEP-AGENT] Error in cross-doc comparison: {comp_error}")
            comparison = {"common_themes": [], "contradictions": [], "consensus_findings": [], "error": str(comp_error)}
        
        yield self._event("comparison", {"themes": len(comparison.get("common_themes", [])), "contradictions": len(comparison.get("contradictions", [])), "consensus": len(comparison.get("consensus_findings", []))})
        yield self._event("phase", {"phase": 4, "name": "Cross-Document Comparison", "status": "complete"})
        
        # STEP 5: Synthesis
        yield self._event("phase", {"phase": 5, "name": "Synthesis", "status": "running"})
        yield self._event("thinking", {"agent": "SynthesisAgent", "message": "Synthesizing findings..."})
        
        try:
            # Pass doc_number_map for consistent citation numbers
            synthesis_config = synthesizer.run(analysis_query, sub_questions, self.doc_number_map)
        except Exception as synth_error:
            print(f"[DEEP-AGENT] Error in synthesis setup: {synth_error}")
            synthesis_config = {
                "prompt": f"Based on the analysis, provide a comprehensive answer to: {analysis_query}",
                "system": "You are a research analyst. Provide a helpful answer.",
                "source_mapping": {},
                "is_extraction": False,
                "is_single_doc": False
            }
        
        source_mapping = synthesis_config.get("source_mapping", {})
        sources_list = [{"number": num, "document": info["document"], "type": info.get("type", "document")} for num, info in source_mapping.items()]
        yield self._event("sources", {"sources": sources_list, "total": len(sources_list)})
        
        is_extraction = synthesis_config.get("is_extraction", False)
        is_single_doc = synthesis_config.get("is_single_doc", False)
        
        initial_answer_chunks = []
        try:
            for chunk in self.stream_llm(synthesis_config["prompt"], synthesis_config["system"], max_tokens=10000):
                initial_answer_chunks.append(chunk)
                yield self._event("content", {"content": chunk})
        except Exception as stream_error:
            print(f"[DEEP-AGENT] Error in synthesis streaming: {stream_error}")
            yield self._event("content", {"content": f"[Error generating synthesis: {stream_error}]"})
        
        initial_answer = "".join(initial_answer_chunks)
        
        yield self._event("phase", {"phase": 5, "name": "Synthesis", "status": "complete"})
        
        # STEP 6: Iterative Refinement
        if not is_extraction and not is_single_doc and len(documents) > 1:
            yield self._event("phase", {"phase": 6, "name": "Refinement", "status": "running"})
            yield self._event("thinking", {"agent": "IterativeResearcher", "message": "🔄 Starting agentic research refinement..."})
            
            researcher = IterativeResearcher(
                workspace=self.workspace,
                llm_caller=self.call_llm,
                embedding_func=self.get_embedding,
                index=self.index,
                namespace=self.namespace
            )
            
            final_answer = initial_answer
            for event in researcher.research(query=analysis_query, initial_answer=initial_answer, sources=sources_list, documents=documents, synthesizer=synthesizer):
                yield self._event(event.get("type", "iteration"), event)
                if isinstance(event, str):
                    final_answer = event
            
            if final_answer != initial_answer:
                yield self._event("enhanced_answer_start", {"message": "📝 Enhanced answer:"})
                chunk_size = 100
                for i in range(0, len(final_answer), chunk_size):
                    yield self._event("enhanced_content", {"content": final_answer[i:i+chunk_size]})
            
            yield self._event("phase", {"phase": 6, "name": "Refinement", "status": "complete"})
        else:
            yield self._event("skip_refinement", {"reason": "extraction_query" if is_extraction else "single_doc" if is_single_doc else "simple_query", "message": "Skipping iterative refinement"})
        
        # STEP 7: Suggested Queries
        yield self._event("phase", {"phase": 7, "name": "Generating Suggestions", "status": "running"})
        yield self._event("thinking", {"agent": "SuggestedQueriesAgent", "message": "Generating follow-up suggestions..."})
        
        research_insights = self.workspace.get_research_insights()
        
        suggested_queries_result = suggested_queries_agent.run(
            original_query=original_query,
            analysis_summary=initial_answer[:4000],
            research_insights=research_insights,
            gaps=[]
        )
        
        yield self._event("suggested_queries", {
            "queries": suggested_queries_result.get("suggested_queries", []),
            "quick_questions": suggested_queries_result.get("quick_questions", []),
            "exploration_paths": suggested_queries_result.get("exploration_paths", []),
            "research_directions": suggested_queries_result.get("research_directions", {})
        })
        yield self._event("phase", {"phase": 7, "name": "Generating Suggestions", "status": "complete"})
        
        # FINAL
        artifacts = self.workspace.get_all_artifacts()
        notes = self.workspace.read_file("notes.md")
        
        yield self._event("artifacts", {"files": artifacts, "notes_preview": notes[:500] if notes else "", "insights": research_insights})
        
        analysis_data_for_history = {
            "session_id": session_id,
            "original_query": original_query,
            "enhanced_query": enhanced_query,
            "query_rewrite": {
                "original_query": original_query,
                "enhanced_query": enhanced_query,
                "implicit_questions": implicit_questions,
                "query_variants": query_variants,
                "clarifications": query_rewrite_result.get("clarifications", []),
                "scope_definition": query_rewrite_result.get("scope_definition", {}),
                "search_keywords": query_rewrite_result.get("search_keywords", [])
            },
            "research_insights": research_insights,
            "suggested_queries": {
                "queries": suggested_queries_result.get("suggested_queries", []),
                "quick_questions": suggested_queries_result.get("quick_questions", []),
                "exploration_paths": suggested_queries_result.get("exploration_paths", []),
                "research_directions": suggested_queries_result.get("research_directions", {})
            },
            "sources": sources_list,
            "plan": self.workspace.read_json("plan.json"),
            "survey": self.workspace.read_json("survey_results.json"),
            "cross_doc_comparison": self.workspace.read_json("cross_doc_comparison.json"),
            "docs_analyzed": len(summaries),
            "artifacts_generated": len(artifacts)
        }
        
        yield self._event("complete", {
            "session_id": session_id,
            "docs_analyzed": len(summaries),
            "artifacts_generated": len(artifacts),
            "suggested_queries": suggested_queries_result.get("suggested_queries", [])[:5],
            "quick_questions": suggested_queries_result.get("quick_questions", []),
            "analysis_data": analysis_data_for_history
        })
    
    def _event(self, event_type: str, data: dict) -> str:
        """Format SSE event"""
        return f"data: {json.dumps({'type': event_type, **data})}\n\n"


# ==========================================
# HELPER: Integration with existing system
# ==========================================

def create_deep_agent(call_llm_sync, call_llm_stream, get_embedding, index, namespace):
    """Factory function to create a DeepAgent orchestrator"""
    return DeepAgentOrchestrator(
        llm_caller=call_llm_sync,
        llm_streamer=call_llm_stream,
        embedding_func=get_embedding,
        index=index,
        namespace=namespace
    )
