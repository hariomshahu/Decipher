"""
DynamoDB CRUD for MEL plans, modeled on conversations.py.

Schema:
  PK = user_id           (Cognito sub)
  SK = plan_id           ("mel-{ulid}")
  attrs:
    program_info         dict
    mel_plan             dict (full assembled plan)
    source_registry      list of {source_id, kind, title, url, snippet, ...}
    extracted_data       dict
    chat_history         list of {role, content, timestamp, sections_patched?}
    title                str (display title in left rail; defaults to program_name)
    title_lower          str (for client-side search)
    created_at, updated_at  ISO timestamps
    version              int — bumped on every patch / followup
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError

from app.config import settings

_dynamodb_resource = None
_table = None


def _get_table():
    global _dynamodb_resource, _table
    if _table is None:
        _dynamodb_resource = boto3.resource("dynamodb", region_name=settings.aws_region)
        _table = _dynamodb_resource.Table(settings.mel_plans_table)
    return _table


def _now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def make_plan_id() -> str:
    try:
        from ulid import ULID
        return f"mel-{ULID()}"
    except ImportError:
        import uuid
        ts = int(time.time() * 1000)
        return f"mel-{ts}-{uuid.uuid4().hex[:8]}"


def _sanitize(obj):
    """Recursively convert floats to Decimal for DynamoDB."""
    if isinstance(obj, float):
        if obj != obj:
            return None
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


def _decimal_default(obj):
    if isinstance(obj, Decimal):
        if obj % 1 == 0:
            return int(obj)
        return float(obj)
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def _clean(obj):
    """Recursively convert Decimal back to native Python."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def list_plans(user_id: str, limit: int = 50, last_key: str | None = None) -> dict:
    table = _get_table()
    query_kwargs: dict[str, Any] = {
        "KeyConditionExpression": Key("user_id").eq(user_id),
        "Limit": limit,
    }
    # Use updated_at-index if present; fall back to scan order on the
    # hash key. Wrapped in try/except so a missing GSI doesn't 500.
    try:
        query_kwargs_with_idx = dict(query_kwargs)
        query_kwargs_with_idx["IndexName"] = "updated_at-index"
        query_kwargs_with_idx["ScanIndexForward"] = False
        if last_key:
            try:
                query_kwargs_with_idx["ExclusiveStartKey"] = json.loads(last_key)
            except Exception:
                pass
        resp = table.query(**query_kwargs_with_idx)
    except ClientError as e:
        if "ValidationException" in str(e) and "updated_at-index" in str(e):
            if last_key:
                try:
                    query_kwargs["ExclusiveStartKey"] = json.loads(last_key)
                except Exception:
                    pass
            resp = table.query(**query_kwargs)
        else:
            raise

    items = resp.get("Items", [])
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)

    plans = [
        {
            "id": item["plan_id"],
            "title": _clean(item.get("title") or item.get("program_info", {}).get("program_name") or "Untitled MEL Plan"),
            "program_name": _clean(item.get("program_info", {}).get("program_name") or ""),
            "created_at": _clean(item.get("created_at", "")),
            "updated_at": _clean(item.get("updated_at", "")),
            "version": int(item.get("version", 1)),
        }
        for item in items
    ]

    out: dict[str, Any] = {"success": True, "plans": plans}
    next_key = resp.get("LastEvaluatedKey")
    if next_key:
        out["last_key"] = json.dumps(next_key, default=_decimal_default)
    return out


def get_plan(user_id: str, plan_id: str) -> dict | None:
    table = _get_table()
    resp = table.get_item(Key={"user_id": user_id, "plan_id": plan_id})
    item = resp.get("Item")
    if not item:
        return None
    cleaned = _clean(item)
    return {
        "id": cleaned["plan_id"],
        "title": cleaned.get("title") or cleaned.get("program_info", {}).get("program_name") or "Untitled MEL Plan",
        "program_info": cleaned.get("program_info", {}),
        "mel_plan": cleaned.get("mel_plan", {}),
        "source_registry": cleaned.get("source_registry", []),
        "extracted_data": cleaned.get("extracted_data", {}),
        "chat_history": cleaned.get("chat_history", []),
        "created_at": cleaned.get("created_at", ""),
        "updated_at": cleaned.get("updated_at", ""),
        "version": int(cleaned.get("version", 1)),
    }


def save_plan(
    *,
    user_id: str,
    plan_id: str | None,
    program_info: dict,
    mel_plan: dict,
    source_registry: list[dict],
    extracted_data: dict | None = None,
) -> dict:
    """Insert (when plan_id is None) or overwrite an existing plan."""
    table = _get_table()
    now = _now_iso()
    is_new = plan_id is None
    plan_id = plan_id or make_plan_id()
    title = (
        (mel_plan.get("metadata") or {}).get("program_name")
        or program_info.get("program_name")
        or "Untitled MEL Plan"
    )

    if is_new:
        item = {
            "user_id": user_id,
            "plan_id": plan_id,
            "title": title[:200],
            "title_lower": title[:200].lower(),
            "program_info": _sanitize(program_info),
            "mel_plan": _sanitize(mel_plan),
            "source_registry": _sanitize(source_registry or []),
            "extracted_data": _sanitize(extracted_data or {}),
            "chat_history": [],
            "created_at": now,
            "updated_at": now,
            "version": 1,
        }
        table.put_item(Item=item)
        return {"id": plan_id, "version": 1, "created_at": now, "updated_at": now}

    # Overwrite — increment version atomically.
    resp = table.update_item(
        Key={"user_id": user_id, "plan_id": plan_id},
        UpdateExpression=(
            "SET program_info = :pi, mel_plan = :mp, source_registry = :sr, "
            "extracted_data = :ed, title = :t, title_lower = :tl, "
            "updated_at = :u "
            "ADD version :one"
        ),
        ExpressionAttributeValues={
            ":pi": _sanitize(program_info),
            ":mp": _sanitize(mel_plan),
            ":sr": _sanitize(source_registry or []),
            ":ed": _sanitize(extracted_data or {}),
            ":t": title[:200],
            ":tl": title[:200].lower(),
            ":u": now,
            ":one": 1,
        },
        ReturnValues="UPDATED_NEW",
    )
    new_version = int(resp.get("Attributes", {}).get("version", 1) or 1)
    return {"id": plan_id, "version": new_version, "updated_at": now}


def append_chat_message(
    user_id: str,
    plan_id: str,
    message: dict,
) -> bool:
    table = _get_table()
    now = _now_iso()
    msg = dict(message)
    msg.setdefault("timestamp", now)
    try:
        table.update_item(
            Key={"user_id": user_id, "plan_id": plan_id},
            UpdateExpression=(
                "SET chat_history = list_append(if_not_exists(chat_history, :empty), :m), "
                "updated_at = :u"
            ),
            ExpressionAttributeValues={
                ":m": [_sanitize(msg)],
                ":empty": [],
                ":u": now,
            },
            ConditionExpression="attribute_exists(plan_id)",
        )
        return True
    except ClientError as e:
        sys.stderr.write(f"[mel_storage] append_chat_message error: {e}\n")
        sys.stderr.flush()
        return False


def delete_plan(user_id: str, plan_id: str) -> bool:
    table = _get_table()
    try:
        table.delete_item(
            Key={"user_id": user_id, "plan_id": plan_id},
            ConditionExpression="attribute_exists(plan_id)",
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


# ---------------------------------------------------------------------------
# Plain-text formatter (ported from backend/mel_agent_api.py:717-1089)
# ---------------------------------------------------------------------------

def _combine_with_source(value: Any, source: Any) -> str:
    if value is None:
        value = "N/A"
    value_str = str(value)
    if source in (None, "", "null"):
        return value_str
    source_str = str(source).strip()
    if not source_str or source_str.lower() == "null":
        return value_str
    if source_str.lower() in value_str.lower():
        return value_str
    return f"{value_str} [{source_str}]"


def format_plan_as_text(mel_plan: dict) -> str:
    """Render a MEL plan as a downloadable plain-text document.

    Direct port of generate_mel_plan_pdf from backend/mel_agent_api.py with
    minor adjustments for the new schema (e.g. our citations are
    source_id strings rather than free-form numerics).
    """
    lines: list[str] = []
    lines.append("=" * 80)
    lines.append("MONITORING, EVALUATION, AND LEARNING (MEL) PLAN")
    lines.append("=" * 80)
    lines.append("")

    # Executive Summary
    es = mel_plan.get("executive_summary")
    if es:
        lines.append("EXECUTIVE SUMMARY")
        lines.append("-" * 80)
        lines.append(str(es))
        lines.append("")

    # Program Overview
    po = mel_plan.get("program_overview") or {}
    if po:
        lines.append("1. PROGRAM OVERVIEW")
        lines.append("-" * 80)
        lines.append(f"Program Name: {po.get('program_name', 'N/A')}")
        lines.append(f"Description: {po.get('description', 'N/A')}")
        lines.append(f"Duration: {po.get('duration', 'N/A')}")
        lines.append(f"Location: {po.get('location', 'N/A')}")
        lines.append(f"Target Beneficiaries: {po.get('target_beneficiaries', 'N/A')}")
        if po.get("objectives"):
            lines.append("Objectives:")
            for obj in po["objectives"]:
                lines.append(f"  - {obj}")
        if po.get("key_stakeholders"):
            lines.append("Key Stakeholders:")
            for sh in po["key_stakeholders"]:
                lines.append(f"  - {sh}")
        lines.append("")

    # Theory of Change
    toc = mel_plan.get("theory_of_change") or {}
    if toc:
        lines.append("2. THEORY OF CHANGE")
        lines.append("-" * 80)
        lines.append(toc.get("description", "N/A"))
        lines.append("")
        for key, label in (
            ("inputs", "Inputs"),
            ("activities", "Activities"),
            ("outputs", "Outputs"),
        ):
            items = toc.get(key) or []
            if items:
                lines.append(f"{label}:")
                for it in items:
                    lines.append(f"  - {it}")
        outcomes = toc.get("outcomes") or {}
        for hk, hl in (
            ("short_term", "Short-term Outcomes"),
            ("medium_term", "Medium-term Outcomes"),
            ("long_term", "Long-term Outcomes"),
        ):
            items = outcomes.get(hk) or []
            if items:
                lines.append(f"{hl}:")
                for it in items:
                    lines.append(f"  - {it}")
        if toc.get("impact"):
            lines.append("Impact:")
            for it in toc["impact"]:
                lines.append(f"  - {it}")
        lines.append("")

    # Logical Framework
    lf = mel_plan.get("logical_framework") or {}
    if lf:
        lines.append("3. LOGICAL FRAMEWORK")
        lines.append("-" * 80)
        lines.append(f"Goal: {lf.get('goal', 'N/A')}")
        lines.append("")
        for i, outcome in enumerate(lf.get("outcomes") or [], 1):
            lines.append(f"\n3.{i} Outcome: {outcome.get('outcome', 'N/A')}")
            for j, ind in enumerate(outcome.get("indicators") or [], 1):
                lines.append(f"  Indicator {j}: {ind.get('name', 'N/A')}")
                lines.append(f"    Description: {ind.get('description', 'N/A')}")
                lines.append(f"    Baseline: {_combine_with_source(ind.get('baseline'), ind.get('baseline_source'))}")
                lines.append(f"    Target: {_combine_with_source(ind.get('target'), ind.get('target_source'))}")
                lines.append(f"    Data Source: {ind.get('data_source', 'N/A')}")
                lines.append(f"    Collection Method: {_combine_with_source(ind.get('collection_method'), ind.get('method_source'))}")
                lines.append(f"    Frequency: {ind.get('frequency', 'N/A')}")
                lines.append(f"    Responsibility: {ind.get('responsibility', 'N/A')}")
            for ass in outcome.get("assumptions") or []:
                lines.append(f"    Assumption: {ass}")
        lines.append("")

    # Indicators
    indicators = mel_plan.get("indicators") or []
    if indicators:
        lines.append("4. INDICATORS MATRIX")
        lines.append("-" * 80)
        for i, ind in enumerate(indicators, 1):
            lines.append(f"\nIndicator {i}: {ind.get('name', 'N/A')}")
            lines.append(f"  ID: {ind.get('indicator_id', 'N/A')}")
            lines.append(f"  Description: {ind.get('description', 'N/A')}")
            lines.append(f"  Type: {ind.get('type', 'N/A')}")
            lines.append(f"  Unit: {ind.get('unit', 'N/A')}")
            lines.append(f"  Baseline: {_combine_with_source(ind.get('baseline'), ind.get('baseline_source'))}")
            for tgt in ind.get("targets") or []:
                lines.append(f"  Target ({tgt.get('period', '')}): {_combine_with_source(tgt.get('target_value'), tgt.get('target_source'))}")
            ind_src = ind.get("indicator_source")
            if ind_src:
                lines.append(f"  Indicator adapted from: [{ind_src}]")
            lines.append(f"  Data Source: {ind.get('data_source', 'N/A')}")
            lines.append(f"  Collection Method: {_combine_with_source(ind.get('collection_method'), ind.get('method_source'))}")
            lines.append(f"  Frequency: {ind.get('frequency', 'N/A')}")
            lines.append(f"  Responsible Party: {ind.get('responsible_party', 'N/A')}")
            disagg = ind.get("disaggregation") or []
            if disagg:
                lines.append(f"  Disaggregation: {', '.join(disagg)}")
        lines.append("")

    # Data Collection
    dc = mel_plan.get("data_collection") or {}
    if dc:
        lines.append("5. DATA COLLECTION PLAN")
        lines.append("-" * 80)
        for i, m in enumerate(dc.get("methods") or [], 1):
            lines.append(f"\n  5.{i} {m.get('method', 'N/A')}")
            lines.append(f"    Description: {m.get('description', 'N/A')}")
            if m.get("indicators_measured"):
                lines.append(f"    Indicators Measured: {', '.join(m['indicators_measured'])}")
            lines.append(f"    Frequency: {m.get('frequency', 'N/A')}")
            if m.get("tools"):
                lines.append(f"    Tools: {', '.join(m['tools'])}")
            lines.append(f"    Responsibility: {m.get('responsibility', 'N/A')}")
        dqa = dc.get("data_quality_assurance") or {}
        if dqa:
            lines.append("\nData Quality Assurance:")
            for chk in dqa.get("checks") or []:
                lines.append(f"  - {chk}")
            lines.append(f"  Validation Process: {dqa.get('validation_process', 'N/A')}")
            lines.append(f"  Storage: {dqa.get('storage', 'N/A')}")
        if dc.get("timeline"):
            lines.append("\nData Collection Timeline:")
            for item in dc["timeline"]:
                lines.append(f"  {item.get('month', 'N/A')}: {item.get('activity', 'N/A')} (Responsible: {item.get('responsibility', 'N/A')})")
        lines.append("")

    # Evaluation Plan
    ep = mel_plan.get("evaluation_plan") or {}
    if ep:
        lines.append("6. EVALUATION PLAN")
        lines.append("-" * 80)
        for sec_idx, (block_key, label) in enumerate((
            ("baseline_study", "6.1 Baseline Study"),
            ("midterm_evaluation", "6.2 Midterm Evaluation"),
            ("final_evaluation", "6.3 Final Evaluation"),
        ), start=1):
            block = ep.get(block_key) or {}
            if not block:
                continue
            lines.append(f"\n{label}")
            lines.append(f"  Purpose: {block.get('purpose', 'N/A')}")
            lines.append(f"  Methodology: {_combine_with_source(block.get('methodology'), block.get('methodology_source'))}")
            lines.append(f"  Timeline: {_combine_with_source(block.get('timeline'), block.get('timeline_source'))}")
            lines.append(f"  Responsible Party: {block.get('responsible_party', 'N/A')}")
        if ep.get("learning_studies"):
            lines.append("\n6.4 Learning Studies")
            for i, study in enumerate(ep["learning_studies"], 1):
                lines.append(f"\n  Study {i}: {study.get('topic', 'N/A')}")
                lines.append(f"    Purpose: {study.get('purpose', 'N/A')}")
                lines.append(f"    Methodology: {study.get('methodology', 'N/A')}")
                lines.append(f"    Timeline: {study.get('timeline', 'N/A')}")
        lines.append("")

    # Data Management
    dm = mel_plan.get("data_management") or {}
    if dm:
        lines.append("7. DATA MANAGEMENT")
        lines.append("-" * 80)
        for k, label in (
            ("system", "System"), ("storage", "Storage"), ("security", "Security"),
            ("access_control", "Access Control"), ("backup", "Backup"),
            ("data_retention", "Data Retention"),
        ):
            lines.append(f"{label}: {dm.get(k, 'N/A')}")
        lines.append("")

    # Analysis & Reporting
    ar = mel_plan.get("analysis_and_reporting") or {}
    if ar:
        lines.append("8. ANALYSIS AND REPORTING")
        lines.append("-" * 80)
        lines.append(f"Analysis Frequency: {ar.get('analysis_frequency', 'N/A')}")
        if ar.get("reporting_schedule"):
            lines.append("\nReporting Schedule:")
            for i, rep in enumerate(ar["reporting_schedule"], 1):
                lines.append(f"\n  Report {i}: {rep.get('report_type', 'N/A')}")
                lines.append(f"    Frequency: {rep.get('frequency', 'N/A')}")
                lines.append(f"    Audience: {rep.get('audience', 'N/A')}")
                lines.append(f"    Format: {rep.get('format', 'N/A')}")
                lines.append(f"    Responsibility: {rep.get('responsibility', 'N/A')}")
        if ar.get("dashboard_indicators"):
            lines.append(f"\nDashboard Indicators: {', '.join(ar['dashboard_indicators'])}")
        lines.append("")

    # Learning & Adaptation
    la = mel_plan.get("learning_and_adaptation") or {}
    if la:
        lines.append("9. LEARNING AND ADAPTATION")
        lines.append("-" * 80)
        if la.get("learning_questions"):
            lines.append("Learning Questions:")
            for q in la["learning_questions"]:
                lines.append(f"  - {q}")
        if la.get("adaptation_mechanisms"):
            lines.append("\nAdaptation Mechanisms:")
            for m in la["adaptation_mechanisms"]:
                lines.append(f"  - {m}")
        rs = la.get("reflection_sessions") or {}
        if rs:
            lines.append("\nReflection Sessions:")
            lines.append(f"  Frequency: {rs.get('frequency', 'N/A')}")
            participants = rs.get("participants") or []
            if isinstance(participants, list):
                lines.append(f"  Participants: {', '.join(participants)}")
            lines.append(f"  Process: {rs.get('process', 'N/A')}")
        if la.get("feedback_loops"):
            lines.append("\nFeedback Loops:")
            for loop in la["feedback_loops"]:
                lines.append(f"  - {loop}")
        lines.append("")

    # Roles
    roles = mel_plan.get("roles_and_responsibilities") or []
    if roles:
        lines.append("10. ROLES AND RESPONSIBILITIES")
        lines.append("-" * 80)
        for role in roles:
            lines.append(f"\n{role.get('role', 'N/A')} ({role.get('organization', 'N/A')})")
            for resp in role.get("responsibilities") or []:
                lines.append(f"  - {resp}")
        lines.append("")

    # Budget
    budget = mel_plan.get("budget") or {}
    if budget:
        lines.append("11. MEL BUDGET")
        lines.append("-" * 80)
        total = _combine_with_source(budget.get("total_mel_budget"), budget.get("budget_source"))
        lines.append(f"Total MEL Budget: {total}")
        if budget.get("breakdown"):
            lines.append("\nBudget Breakdown:")
            for item in budget["breakdown"]:
                amount = _combine_with_source(item.get("amount"), item.get("amount_source"))
                pct = item.get("percentage", "N/A")
                lines.append(f"  {item.get('activity', 'N/A')}: {amount} ({pct}%)")
        lines.append("")

    # Risks
    risks = mel_plan.get("risks_and_mitigation") or []
    if risks:
        lines.append("12. RISKS AND MITIGATION")
        lines.append("-" * 80)
        for i, risk in enumerate(risks, 1):
            lines.append(f"\nRisk {i}: {risk.get('risk', 'N/A')}")
            lines.append(f"  Impact: {risk.get('impact', 'N/A')}")
            lines.append(f"  Probability: {risk.get('probability', 'N/A')}")
            lines.append(f"  Mitigation Strategy: {risk.get('mitigation_strategy', 'N/A')}")
        lines.append("")

    # Metadata
    meta = mel_plan.get("metadata") or {}
    if meta:
        lines.append("=" * 80)
        lines.append("DOCUMENT METADATA")
        lines.append("=" * 80)
        for k in ("program_name", "created_at", "updated_at", "finalized_at", "version"):
            v = meta.get(k)
            if v is not None:
                lines.append(f"{k.replace('_', ' ').title()}: {v}")
        lines.append("")

    return "\n".join(lines)
