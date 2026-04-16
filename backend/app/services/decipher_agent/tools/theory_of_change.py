"""
Theory of Change tool -- constructs or critiques a theory of change
using evidence from the knowledge base and the agent's accumulated context.
"""

from __future__ import annotations

import json

from app.services.llm import call_nova_pro


def theory_of_change(tool_input: dict) -> str:
    """Generate or analyze a theory of change for a given sector/program."""
    sector = tool_input.get("sector", "")
    context = tool_input.get("context", "")
    population = tool_input.get("population", "")
    existing_evidence = tool_input.get("existing_evidence", "")

    if not sector and not context:
        return json.dumps({"error": "At least 'sector' or 'context' is required"})

    prompt = f"""Develop a comprehensive Theory of Change for the following:

Sector/Area: {sector or 'Not specified'}
Context: {context or 'Not specified'}
Target Population: {population or 'Not specified'}

{"## Available Evidence" + chr(10) + existing_evidence if existing_evidence else "No prior evidence provided -- use your expertise in international development."}

Create a structured Theory of Change with:

1. **Problem Statement**: The core development challenge
2. **Long-term Goal (Impact)**: The ultimate desired change
3. **Intermediate Outcomes**: 2-4 outcomes that lead to the goal
4. **Outputs**: Concrete deliverables/services for each outcome
5. **Activities/Interventions**: Specific actions to produce outputs
6. **Causal Pathways**: How activities lead to outcomes (the "why")
7. **Key Assumptions**: What must be true for the theory to hold
8. **Risks & Mitigation**: Major threats to the causal chain
9. **Indicators**: How to measure progress at each level
10. **Evidence Gaps**: Where more evidence is needed

Use international development best practices and evidence-based reasoning.
Reference specific research or programmatic evidence where possible."""

    try:
        result = call_nova_pro(
            prompt,
            system_prompt=(
                "You are an expert in development program design, specializing in "
                "theories of change and results frameworks. You draw on decades of "
                "USAID, World Bank, DFID/FCDO, and UN programming evidence."
            ),
            max_tokens=4000,
            temperature=0.4,
        )
    except Exception as e:
        return json.dumps({"error": f"Theory of change generation failed: {e}"})

    return json.dumps({
        "sector": sector,
        "context": context,
        "population": population,
        "theory_of_change": result,
    })
