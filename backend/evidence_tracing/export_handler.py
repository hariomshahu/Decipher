"""
Export Handler
Exports analysis results in various formats (CSV, JSON, PDF).

Features:
- CSV export for tables and data
- JSON export for full data
- PDF report generation
- Summary document creation
"""

import json
import csv
import io
from typing import List, Dict, Optional, Any
from datetime import datetime

from .models import (
    EvidenceProject, Narrative, NarrativeTrace, Actor, Pattern, Gap
)


class ExportHandler:
    """
    Handle export of analysis results in various formats.
    
    Supports:
    - CSV: Tabular data (traces, actors, patterns, gaps)
    - JSON: Full structured data
    - Markdown: Formatted reports
    """
    
    def __init__(self):
        pass
    
    def export_project_json(self, project: EvidenceProject) -> str:
        """
        Export full project data as JSON.
        
        Args:
            project: EvidenceProject object
        
        Returns:
            JSON string
        """
        data = {
            'export_date': datetime.now().isoformat(),
            'export_type': 'full_project',
            'project': project.to_dict()
        }
        return json.dumps(data, indent=2, default=str)
    
    def export_traces_csv(self, traces: List[NarrativeTrace]) -> str:
        """
        Export trace results as CSV.
        
        Args:
            traces: List of NarrativeTrace objects
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        # Header
        writer.writerow([
            'Trace ID',
            'Narrative ID',
            'Target Document',
            'Collection',
            'Match Type',
            'Similarity Score',
            'Match Text',
            'Context',
            'Page'
        ])
        
        # Data rows
        for trace in traces:
            writer.writerow([
                trace.trace_id,
                trace.narrative_id,
                trace.target_doc_name,
                trace.collection_name,
                trace.match_type.value if hasattr(trace.match_type, 'value') else trace.match_type,
                f"{trace.similarity_score:.3f}",
                trace.match_text[:200].replace('\n', ' '),
                trace.context[:100].replace('\n', ' '),
                trace.page_number
            ])
        
        return output.getvalue()
    
    def export_trace_matrix_csv(
        self,
        trace_matrix: Dict,
        narratives: List[Narrative]
    ) -> str:
        """
        Export trace matrix as CSV.
        
        Args:
            trace_matrix: Matrix from TraceEngine
            narratives: List of narratives
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        if not trace_matrix:
            return ""
        
        # Get collection names from first entry
        sample_entry = next(iter(trace_matrix.values()), {})
        collection_names = list(sample_entry.get('collections', {}).keys())
        
        # Header
        header = ['Narrative ID', 'Narrative Text', 'Themes', 'Total Traces']
        header.extend([f"{col} (count)" for col in collection_names])
        header.extend([f"{col} (score)" for col in collection_names])
        writer.writerow(header)
        
        # Data rows
        for nar_id, data in trace_matrix.items():
            row = [
                nar_id,
                data.get('narrative_text', '')[:100],
                ', '.join(data.get('themes', [])),
                data.get('total_traces', 0)
            ]
            
            # Add counts per collection
            for col in collection_names:
                col_data = data.get('collections', {}).get(col, {})
                row.append(col_data.get('count', 0))
            
            # Add scores per collection
            for col in collection_names:
                col_data = data.get('collections', {}).get(col, {})
                score = col_data.get('strongest_score', 0)
                row.append(f"{score:.3f}" if score else "")
            
            writer.writerow(row)
        
        return output.getvalue()
    
    def export_narratives_csv(self, narratives: List[Narrative]) -> str:
        """
        Export narratives as CSV.
        
        Args:
            narratives: List of Narrative objects
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        # Header
        writer.writerow([
            'Narrative ID',
            'Source Document',
            'Text',
            'Themes',
            'Actors',
            'Policy Areas',
            'Evidence Type',
            'Confidence',
            'Trace Count'
        ])
        
        # Data rows
        for narrative in narratives:
            writer.writerow([
                narrative.narrative_id,
                narrative.source_doc_name,
                narrative.text[:300].replace('\n', ' '),
                ', '.join(narrative.themes),
                ', '.join(narrative.actors),
                ', '.join(narrative.policy_areas),
                narrative.evidence_type,
                narrative.confidence,
                len(narrative.traces)
            ])
        
        return output.getvalue()
    
    def export_actors_csv(self, actors: List[Actor]) -> str:
        """
        Export actors as CSV.
        
        Args:
            actors: List of Actor objects
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        # Header
        writer.writerow([
            'Actor ID',
            'Name',
            'Type',
            'Roles',
            'Positions',
            'Mentions',
            'Document Count',
            'Relationship Count'
        ])
        
        # Data rows
        for actor in actors:
            writer.writerow([
                actor.actor_id,
                actor.name,
                actor.actor_type,
                ', '.join(actor.roles[:5]),
                ', '.join(actor.positions[:3]),
                actor.mentions,
                len(actor.documents),
                len(actor.relationships)
            ])
        
        return output.getvalue()
    
    def export_patterns_csv(self, patterns: List[Pattern]) -> str:
        """
        Export patterns as CSV.
        
        Args:
            patterns: List of Pattern objects
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        # Header
        writer.writerow([
            'Pattern ID',
            'Name',
            'Type',
            'Description',
            'Groups',
            'Significance',
            'EQ Relevance'
        ])
        
        # Data rows
        for pattern in patterns:
            writer.writerow([
                pattern.pattern_id,
                pattern.name,
                pattern.pattern_type.value if hasattr(pattern.pattern_type, 'value') else pattern.pattern_type,
                pattern.description[:200].replace('\n', ' '),
                ', '.join(pattern.groups),
                pattern.significance[:100].replace('\n', ' '),
                ', '.join(pattern.eq_relevance)
            ])
        
        return output.getvalue()
    
    def export_gaps_csv(self, gaps: List[Gap]) -> str:
        """
        Export gaps as CSV.
        
        Args:
            gaps: List of Gap objects
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        # Header
        writer.writerow([
            'Gap ID',
            'Type',
            'Description',
            'Importance',
            'EQ Reference',
            'Potential Sources'
        ])
        
        # Data rows
        for gap in gaps:
            writer.writerow([
                gap.gap_id,
                gap.gap_type.value if hasattr(gap.gap_type, 'value') else gap.gap_type,
                gap.description[:200].replace('\n', ' '),
                gap.importance,
                gap.eq_reference,
                ', '.join(gap.potential_sources[:3])
            ])
        
        return output.getvalue()
    
    def export_comparison_csv(self, comparison_table: List[Dict]) -> str:
        """
        Export comparison table as CSV.
        
        Args:
            comparison_table: Comparison table data
        
        Returns:
            CSV string
        """
        output = io.StringIO()
        writer = csv.writer(output)
        
        if not comparison_table:
            return ""
        
        # Get all forum names from first row
        sample_row = comparison_table[0]
        comparisons = sample_row.get('comparisons', {})
        fora_names = list(comparisons.keys())
        
        # Header
        header = ['Dimension'] + fora_names + ['Consensus', 'Notes']
        writer.writerow(header)
        
        # Data rows
        for row in comparison_table:
            data_row = [row.get('dimension', '')]
            comparisons = row.get('comparisons', {})
            for forum in fora_names:
                data_row.append(comparisons.get(forum, '')[:150].replace('\n', ' '))
            data_row.append(row.get('consensus', ''))
            data_row.append(row.get('notes', '')[:100].replace('\n', ' '))
            writer.writerow(data_row)
        
        return output.getvalue()
    
    def generate_summary_report(
        self,
        project: EvidenceProject,
        trace_matrix: Dict = None,
        comparison_summary: str = "",
        gap_summary: Dict = None,
        recommendations: List[Dict] = None
    ) -> str:
        """
        Generate a markdown summary report.
        
        Args:
            project: EvidenceProject object
            trace_matrix: Optional trace matrix
            comparison_summary: Optional comparison summary
            gap_summary: Optional gap summary
            recommendations: Optional recommendations
        
        Returns:
            Markdown string
        """
        lines = []
        
        # Header
        lines.append(f"# Evidence Tracing Report: {project.name}")
        lines.append(f"\n*Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}*\n")
        
        if project.description:
            lines.append(f"## Project Description\n\n{project.description}\n")
        
        # Evaluation Questions
        if project.evaluation_questions:
            lines.append("## Evaluation Questions\n")
            for i, eq in enumerate(project.evaluation_questions, 1):
                lines.append(f"{i}. {eq}")
            lines.append("")
        
        # Document Collections
        lines.append("## Document Collections\n")
        lines.append(f"- **Total Collections:** {len(project.collections)}")
        for col in project.collections:
            col_dict = col.to_dict() if hasattr(col, 'to_dict') else col
            doc_count = len(col_dict.get('documents', []))
            lines.append(f"  - {col_dict.get('name', 'Unknown')}: {doc_count} documents ({col_dict.get('collection_type', '')})")
        lines.append("")
        
        # Narratives Summary
        lines.append("## Narratives Extracted\n")
        lines.append(f"**Total Narratives:** {len(project.narratives)}\n")
        for i, narrative in enumerate(project.narratives[:5], 1):
            nar_dict = narrative.to_dict() if hasattr(narrative, 'to_dict') else narrative
            lines.append(f"### Narrative {i}")
            lines.append(f"_{nar_dict.get('text', '')[:200]}..._\n")
            lines.append(f"- **Themes:** {', '.join(nar_dict.get('themes', []))}")
            lines.append(f"- **Confidence:** {nar_dict.get('confidence', 'N/A')}")
            lines.append("")
        
        if len(project.narratives) > 5:
            lines.append(f"*...and {len(project.narratives) - 5} more narratives*\n")
        
        # Trace Results Summary
        if trace_matrix:
            lines.append("## Trace Results Summary\n")
            total_traces = sum(
                data.get('total_traces', 0) 
                for data in trace_matrix.values()
            )
            lines.append(f"**Total Traces Found:** {total_traces}\n")
            
            # Coverage summary
            for nar_id, data in list(trace_matrix.items())[:5]:
                lines.append(f"- **{nar_id}:** {data.get('total_traces', 0)} traces across collections")
            lines.append("")
        
        # Comparison Summary
        if comparison_summary:
            lines.append("## Multilateral Fora Comparison\n")
            lines.append(comparison_summary)
            lines.append("")
        
        # Gap Analysis
        if gap_summary:
            lines.append("## Gap Analysis Summary\n")
            lines.append(f"**Total Gaps Identified:** {gap_summary.get('total_gaps', 0)}\n")
            
            by_type = gap_summary.get('by_type', {})
            if by_type:
                lines.append("### Gaps by Type")
                for gap_type, count in by_type.items():
                    lines.append(f"- {gap_type}: {count}")
                lines.append("")
            
            critical = gap_summary.get('critical_gaps', [])
            if critical:
                lines.append("### Critical Gaps")
                for gap in critical:
                    lines.append(f"- [{gap.get('type', '')}] {gap.get('description', '')}")
                lines.append("")
        
        # Recommendations
        if recommendations:
            lines.append("## Recommendations\n")
            for i, rec in enumerate(recommendations[:5], 1):
                lines.append(f"### {i}. {rec.get('title', 'Recommendation')}")
                lines.append(f"**Priority:** {rec.get('priority', 'N/A')} | **Effort:** {rec.get('effort', 'N/A')}\n")
                lines.append(rec.get('description', ''))
                lines.append("")
        
        # Footer
        lines.append("---")
        lines.append(f"\n*Report generated by Evidence Tracing & Landscape Analysis Tool*")
        
        return '\n'.join(lines)
    
    def export_all(
        self,
        project: EvidenceProject,
        trace_matrix: Dict = None,
        comparison_table: List[Dict] = None,
        format: str = 'json'
    ) -> Dict[str, str]:
        """
        Export all project data in specified format.
        
        Args:
            project: EvidenceProject object
            trace_matrix: Optional trace matrix
            comparison_table: Optional comparison table
            format: 'json' or 'csv'
        
        Returns:
            Dict mapping filename to content
        """
        exports = {}
        
        if format == 'json':
            exports['project_full.json'] = self.export_project_json(project)
            
            if trace_matrix:
                exports['trace_matrix.json'] = json.dumps({
                    'export_date': datetime.now().isoformat(),
                    'trace_matrix': trace_matrix
                }, indent=2, default=str)
            
            if comparison_table:
                exports['comparison.json'] = json.dumps({
                    'export_date': datetime.now().isoformat(),
                    'comparison_table': comparison_table
                }, indent=2, default=str)
        
        else:  # CSV
            if project.narratives:
                exports['narratives.csv'] = self.export_narratives_csv(project.narratives)
            
            # Collect all traces
            all_traces = []
            for nar in project.narratives:
                all_traces.extend(nar.traces)
            if all_traces:
                exports['traces.csv'] = self.export_traces_csv(all_traces)
            
            if trace_matrix:
                exports['trace_matrix.csv'] = self.export_trace_matrix_csv(
                    trace_matrix, project.narratives
                )
            
            if project.actors:
                exports['actors.csv'] = self.export_actors_csv(project.actors)
            
            if project.patterns:
                exports['patterns.csv'] = self.export_patterns_csv(project.patterns)
            
            if project.gaps:
                exports['gaps.csv'] = self.export_gaps_csv(project.gaps)
            
            if comparison_table:
                exports['comparison.csv'] = self.export_comparison_csv(comparison_table)
        
        return exports

