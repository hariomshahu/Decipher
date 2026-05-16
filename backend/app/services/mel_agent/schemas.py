"""
JSON schemas for each MEL plan section. These are passed to
`call_nova_pro_structured` (see app/services/llm.py) so the LLM is forced to
emit a strict dict matching the schema — no regex JSON repair needed.

The schemas intentionally mirror the structure described in
backend/mel_agent_api.py:202-393 but with explicit `*_source` fields for
inline citation tracking.
"""

from __future__ import annotations


def _string(description: str = "") -> dict:
    return {"type": "string", "description": description}


def _string_or_null(description: str = "") -> dict:
    # Bedrock / Nova structured outputs accept `nullable` via union types.
    return {"type": ["string", "null"], "description": description}


def _string_array(description: str = "") -> dict:
    return {
        "type": "array",
        "items": {"type": "string"},
        "description": description,
    }


# ---------------------------------------------------------------------------
# Per-section schemas
# ---------------------------------------------------------------------------

PROGRAM_OVERVIEW_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "program_name": _string(),
        "description": _string(),
        "objectives": _string_array(),
        "duration": _string(),
        "location": _string(),
        "target_beneficiaries": _string(),
        "key_stakeholders": _string_array("4-7 likely stakeholders"),
    },
    "required": [
        "program_name", "description", "objectives", "duration",
        "location", "target_beneficiaries", "key_stakeholders",
    ],
}


THEORY_OF_CHANGE_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "description": _string("1-2 paragraph causal narrative"),
        "inputs": _string_array(),
        "activities": _string_array(),
        "outputs": _string_array(),
        "outcomes": {
            "type": "object",
            "properties": {
                "short_term": _string_array(),
                "medium_term": _string_array(),
                "long_term": _string_array(),
            },
            "required": ["short_term", "medium_term", "long_term"],
        },
        "impact": _string_array(),
    },
    "required": ["description", "inputs", "activities", "outputs", "outcomes", "impact"],
}


_INDICATOR_OBJECT: dict = {
    "type": "object",
    "properties": {
        "name": _string(),
        "description": _string(),
        "baseline": _string(),
        "baseline_source": _string_or_null("source_id (e.g. kb-3) or null"),
        "target": _string(),
        "target_source": _string_or_null(),
        "data_source": _string(),
        "collection_method": _string(),
        "method_source": _string_or_null(),
        "frequency": _string(),
        "responsibility": _string(),
    },
    "required": [
        "name", "description", "baseline", "baseline_source",
        "target", "target_source", "data_source",
        "collection_method", "method_source",
        "frequency", "responsibility",
    ],
}


LOGICAL_FRAMEWORK_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "goal": _string(),
        "outcomes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "outcome": _string(),
                    "indicators": {
                        "type": "array",
                        "items": _INDICATOR_OBJECT,
                    },
                    "assumptions": _string_array(),
                },
                "required": ["outcome", "indicators", "assumptions"],
            },
        },
    },
    "required": ["goal", "outcomes"],
}


_TARGET_ENTRY: dict = {
    "type": "object",
    "properties": {
        "period": _string("e.g. 'Year 1', 'End of Y2'"),
        "target_value": _string(),
        "target_source": _string_or_null(),
    },
    "required": ["period", "target_value", "target_source"],
}


_FULL_INDICATOR: dict = {
    "type": "object",
    "properties": {
        "indicator_id": _string("e.g. OUT-1, OC-2, IMP-1"),
        "name": _string(),
        "description": _string(),
        "type": {"type": "string", "enum": ["output", "outcome", "impact"]},
        "unit": _string(),
        "baseline": _string(),
        "baseline_source": _string_or_null(),
        "targets": {
            "type": "array",
            "items": _TARGET_ENTRY,
        },
        "data_source": _string(),
        "collection_method": _string(),
        "method_source": _string_or_null(),
        "frequency": _string(),
        "responsible_party": _string(),
        "disaggregation": _string_array(),
        "indicator_source": _string_or_null(),
    },
    "required": [
        "indicator_id", "name", "description", "type", "unit",
        "baseline", "baseline_source", "targets",
        "data_source", "collection_method", "method_source",
        "frequency", "responsible_party", "disaggregation",
        "indicator_source",
    ],
}


INDICATORS_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "indicators": {
            "type": "array",
            "items": _FULL_INDICATOR,
        },
    },
    "required": ["indicators"],
}


DATA_COLLECTION_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "methods": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "method": _string(),
                    "description": _string(),
                    "indicators_measured": _string_array(),
                    "frequency": _string(),
                    "tools": _string_array(),
                    "responsibility": _string(),
                },
                "required": [
                    "method", "description", "indicators_measured",
                    "frequency", "tools", "responsibility",
                ],
            },
        },
        "data_quality_assurance": {
            "type": "object",
            "properties": {
                "checks": _string_array(),
                "validation_process": _string(),
                "storage": _string(),
            },
            "required": ["checks", "validation_process", "storage"],
        },
        "timeline": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "activity": _string(),
                    "month": _string("e.g. 'Month 1' or 'Q2 Y1'"),
                    "responsibility": _string(),
                },
                "required": ["activity", "month", "responsibility"],
            },
        },
    },
    "required": ["methods", "data_quality_assurance", "timeline"],
}


_EVAL_BLOCK: dict = {
    "type": "object",
    "properties": {
        "purpose": _string(),
        "methodology": _string(),
        "methodology_source": _string_or_null(),
        "timeline": _string(),
        "timeline_source": _string_or_null(),
        "responsible_party": _string(),
    },
    "required": [
        "purpose", "methodology", "methodology_source",
        "timeline", "timeline_source", "responsible_party",
    ],
}


EVALUATION_PLAN_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "baseline_study": _EVAL_BLOCK,
        "midterm_evaluation": _EVAL_BLOCK,
        "final_evaluation": _EVAL_BLOCK,
        "learning_studies": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "topic": _string(),
                    "purpose": _string(),
                    "methodology": _string(),
                    "timeline": _string(),
                },
                "required": ["topic", "purpose", "methodology", "timeline"],
            },
        },
    },
    "required": ["baseline_study", "midterm_evaluation", "final_evaluation", "learning_studies"],
}


DATA_MANAGEMENT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "system": _string(),
        "storage": _string(),
        "security": _string(),
        "access_control": _string(),
        "backup": _string(),
        "data_retention": _string(),
    },
    "required": ["system", "storage", "security", "access_control", "backup", "data_retention"],
}


ANALYSIS_AND_REPORTING_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "analysis_frequency": _string(),
        "reporting_schedule": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "report_type": _string(),
                    "frequency": _string(),
                    "audience": _string(),
                    "format": _string(),
                    "responsibility": _string(),
                },
                "required": ["report_type", "frequency", "audience", "format", "responsibility"],
            },
        },
        "dashboard_indicators": _string_array("indicator_ids surfaced in the dashboard"),
    },
    "required": ["analysis_frequency", "reporting_schedule", "dashboard_indicators"],
}


LEARNING_AND_ADAPTATION_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "learning_questions": _string_array(),
        "adaptation_mechanisms": _string_array(),
        "reflection_sessions": {
            "type": "object",
            "properties": {
                "frequency": _string(),
                "participants": _string_array(),
                "process": _string(),
            },
            "required": ["frequency", "participants", "process"],
        },
        "feedback_loops": _string_array(),
    },
    "required": [
        "learning_questions", "adaptation_mechanisms",
        "reflection_sessions", "feedback_loops",
    ],
}


ROLES_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "roles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "role": _string(),
                    "organization": _string(),
                    "responsibilities": _string_array(),
                },
                "required": ["role", "organization", "responsibilities"],
            },
        },
    },
    "required": ["roles"],
}


BUDGET_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "total_mel_budget": _string(),
        "budget_source": _string_or_null(),
        "breakdown": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "activity": _string(),
                    "amount": _string(),
                    "amount_source": _string_or_null(),
                    "percentage": {"type": "number", "description": "0-100"},
                },
                "required": ["activity", "amount", "amount_source", "percentage"],
            },
        },
    },
    "required": ["total_mel_budget", "budget_source", "breakdown"],
}


RISKS_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "risks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "risk": _string(),
                    "impact": _string(),
                    "probability": _string(),
                    "mitigation_strategy": _string(),
                },
                "required": ["risk", "impact", "probability", "mitigation_strategy"],
            },
        },
    },
    "required": ["risks"],
}


EXECUTIVE_SUMMARY_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "executive_summary": _string("2-3 paragraphs"),
    },
    "required": ["executive_summary"],
}


# ---------------------------------------------------------------------------
# Section -> schema lookup. Some sections wrap their payload in a sub-key
# (`indicators`, `roles`, `risks`, `executive_summary`) which the writer
# unwraps before storing into mel_plan.
# ---------------------------------------------------------------------------

SECTION_SCHEMAS: dict[str, dict] = {
    "program_overview": PROGRAM_OVERVIEW_SCHEMA,
    "theory_of_change": THEORY_OF_CHANGE_SCHEMA,
    "logical_framework": LOGICAL_FRAMEWORK_SCHEMA,
    "indicators": INDICATORS_SCHEMA,
    "data_collection": DATA_COLLECTION_SCHEMA,
    "evaluation_plan": EVALUATION_PLAN_SCHEMA,
    "data_management": DATA_MANAGEMENT_SCHEMA,
    "analysis_and_reporting": ANALYSIS_AND_REPORTING_SCHEMA,
    "learning_and_adaptation": LEARNING_AND_ADAPTATION_SCHEMA,
    "roles_and_responsibilities": ROLES_SCHEMA,
    "budget": BUDGET_SCHEMA,
    "risks_and_mitigation": RISKS_SCHEMA,
    "executive_summary": EXECUTIVE_SUMMARY_SCHEMA,
}


# Keys that wrap their payload in a sub-object — section_writer.py unwraps
# them so callers can store `mel_plan["indicators"]` as a list directly.
SECTION_UNWRAP_KEYS: dict[str, str] = {
    "indicators": "indicators",
    "roles_and_responsibilities": "roles",
    "risks_and_mitigation": "risks",
    "executive_summary": "executive_summary",
}


# ---------------------------------------------------------------------------
# Planner / extractor / verifier / chat-planner schemas
# ---------------------------------------------------------------------------

PLANNER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "sub_questions": _string_array(),
        "kb_search_queries": _string_array(),
        "web_search_topics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "query": _string(),
                    "category": {
                        "type": "string",
                        "enum": ["general", "science", "news"],
                    },
                },
                "required": ["query", "category"],
            },
        },
        "must_search_kb": {"type": "boolean"},
        "must_search_web": {"type": "boolean"},
    },
    "required": [
        "sub_questions", "kb_search_queries", "web_search_topics",
        "must_search_kb", "must_search_web",
    ],
}


EXTRACTOR_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "indicators": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": _string(),
                    "type": _string("output|outcome|impact|unspecified"),
                    "baseline": _string_or_null(),
                    "target": _string_or_null(),
                },
                "required": ["name", "type", "baseline", "target"],
            },
        },
        "baselines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "metric": _string(),
                    "value": _string(),
                    "context": _string(),
                },
                "required": ["metric", "value", "context"],
            },
        },
        "data_collection_methods": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "method": _string(),
                    "description": _string(),
                },
                "required": ["method", "description"],
            },
        },
        "evaluation_approaches": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "approach": _string(),
                    "timeline": _string(),
                },
                "required": ["approach", "timeline"],
            },
        },
        "budget_figures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": _string(),
                    "amount": _string(),
                },
                "required": ["category", "amount"],
            },
        },
    },
    "required": [
        "indicators", "baselines", "data_collection_methods",
        "evaluation_approaches", "budget_figures",
    ],
}


VERIFIER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "refine"]},
        "sections_to_refine": _string_array(),
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": _string(),
                    "type": _string(),
                    "description": _string(),
                },
                "required": ["section", "type", "description"],
            },
        },
        "summary": _string(),
    },
    "required": ["verdict", "sections_to_refine", "issues", "summary"],
}


CHAT_PLANNER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "sections_to_patch": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": _string(),
                    "feedback": _string(),
                },
                "required": ["section", "feedback"],
            },
        },
        "summary": _string(),
    },
    "required": ["sections_to_patch", "summary"],
}


RESEARCHER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["tools", "done"]},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tool_name": _string(),
                    "tool_input": {"type": "object"},
                },
                "required": ["tool_name", "tool_input"],
            },
        },
    },
    "required": ["action", "tool_calls"],
}
