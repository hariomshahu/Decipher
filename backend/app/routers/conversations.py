"""
Conversation history router: /api/conversations/* endpoints.
DynamoDB-backed CRUD for persistent chat history.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.dependencies.auth import require_auth, optional_auth
from app.config import settings
from app.services.file_processing import build_document_proxy_url

_dynamodb_resource = None
_table = None


def _get_table():
    global _dynamodb_resource, _table
    if _table is None:
        _dynamodb_resource = boto3.resource("dynamodb", region_name=settings.aws_region)
        _table = _dynamodb_resource.Table(settings.conversations_table)
    return _table


def _now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def _make_conv_id() -> str:
    try:
        from ulid import ULID
        return f"conv-{ULID()}"
    except ImportError:
        import uuid
        ts = int(time.time() * 1000)
        return f"conv-{ts}-{uuid.uuid4().hex[:8]}"


def _sanitize_for_dynamodb(obj):
    """Recursively convert float values to Decimal for DynamoDB compatibility."""
    if isinstance(obj, float):
        if obj != obj:
            return None
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _sanitize_for_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_dynamodb(v) for v in obj]
    return obj


def _decimal_default(obj):
    """JSON serializer for Decimal objects returned by DynamoDB."""
    if isinstance(obj, Decimal):
        if obj % 1 == 0:
            return int(obj)
        return float(obj)
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def _clean_item(obj):
    """Recursively convert Decimal values from DynamoDB to native Python types."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _clean_item(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean_item(v) for v in obj]
    return obj


def _refresh_source_urls(messages: list[dict]) -> None:
    """Set proxy URLs for KB sources in assistant messages."""
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for src in msg.get("sources", []):
            s3_key = src.get("s3_key", "")
            if s3_key:
                src["url"] = build_document_proxy_url(s3_key)


router = APIRouter(prefix="/api/conversations", tags=["conversations"])


class CreateConversationRequest(BaseModel):
    title: str = "New Chat"
    messages: list[dict[str, Any]] = []


class UpdateConversationRequest(BaseModel):
    title: str


class AppendMessagesRequest(BaseModel):
    messages: list[dict[str, Any]]
    title: str | None = None


@router.get("")
async def list_conversations(
    user: dict = Depends(require_auth),
    q: str = Query("", alias="q"),
    limit: int = Query(50, le=100),
    last_key: str | None = Query(None),
):
    user_id = user["user_id"]
    search_query = q.strip().lower()
    table = _get_table()

    if search_query:
        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("user_id").eq(user_id),
            "FilterExpression": Attr("title_lower").contains(search_query),
            "Limit": limit * 5,
        }
    else:
        query_kwargs = {
            "IndexName": "updated_at-index",
            "KeyConditionExpression": Key("user_id").eq(user_id),
            "ScanIndexForward": False,
            "Limit": limit,
        }

    if last_key:
        try:
            query_kwargs["ExclusiveStartKey"] = json.loads(last_key)
        except Exception:
            pass

    try:
        resp = table.query(**query_kwargs)
    except ClientError as e:
        sys.stderr.write(f"[conversations] DynamoDB query error: {e}\n")
        sys.stderr.flush()
        raise HTTPException(status_code=500, detail="Failed to load conversations")

    items = resp.get("Items", [])

    if search_query:
        items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        items = items[:limit]

    conversations = [
        {
            "id": item["conversation_id"],
            "title": item.get("title", "Untitled"),
            "created_at": item.get("created_at", ""),
            "updated_at": item.get("updated_at", ""),
            "message_count": int(item.get("message_count", 0)),
        }
        for item in items
    ]

    result: dict[str, Any] = {"success": True, "conversations": conversations}

    next_key = resp.get("LastEvaluatedKey")
    if next_key:
        result["last_key"] = json.dumps(next_key, default=_decimal_default)

    return result


@router.post("", status_code=201)
async def create_conversation(
    body: CreateConversationRequest,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    now = _now_iso()
    conv_id = _make_conv_id()

    item = {
        "user_id": user_id,
        "conversation_id": conv_id,
        "title": body.title[:200],
        "title_lower": body.title[:200].lower(),
        "messages": body.messages,
        "message_count": len(body.messages),
        "created_at": now,
        "updated_at": now,
    }

    table = _get_table()
    try:
        table.put_item(Item=item)
    except ClientError as e:
        sys.stderr.write(f"[conversations] create error: {e}\n")
        sys.stderr.flush()
        raise HTTPException(status_code=500, detail="Failed to create conversation")

    return {
        "success": True,
        "conversation": {
            "id": conv_id,
            "title": item["title"],
            "created_at": now,
            "updated_at": now,
            "message_count": len(body.messages),
        },
    }


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    table = _get_table()

    try:
        resp = table.get_item(Key={"user_id": user_id, "conversation_id": conversation_id})
    except ClientError as e:
        sys.stderr.write(f"[conversations] get error: {e}\n")
        sys.stderr.flush()
        raise HTTPException(status_code=500, detail="Failed to load conversation")

    item = resp.get("Item")
    if not item:
        raise HTTPException(status_code=404, detail="Conversation not found")

    messages = _clean_item(item.get("messages", []))
    _refresh_source_urls(messages)

    return {
        "success": True,
        "conversation": {
            "id": item["conversation_id"],
            "title": _clean_item(item.get("title", "Untitled")),
            "messages": messages,
            "message_count": int(item.get("message_count", 0)),
            "created_at": _clean_item(item.get("created_at", "")),
            "updated_at": _clean_item(item.get("updated_at", "")),
        },
    }


@router.put("/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    body: UpdateConversationRequest,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    new_title = body.title.strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title is required")

    table = _get_table()
    now = _now_iso()

    try:
        table.update_item(
            Key={"user_id": user_id, "conversation_id": conversation_id},
            UpdateExpression="SET title = :t, title_lower = :tl, updated_at = :u",
            ExpressionAttributeValues={":t": new_title[:200], ":tl": new_title[:200].lower(), ":u": now},
            ConditionExpression="attribute_exists(conversation_id)",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise HTTPException(status_code=404, detail="Conversation not found")
        sys.stderr.write(f"[conversations] update error: {e}\n")
        sys.stderr.flush()
        raise HTTPException(status_code=500, detail="Failed to update conversation")

    return {"success": True, "title": new_title[:200], "updated_at": now}


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    table = _get_table()

    try:
        table.delete_item(
            Key={"user_id": user_id, "conversation_id": conversation_id},
            ConditionExpression="attribute_exists(conversation_id)",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise HTTPException(status_code=404, detail="Conversation not found")
        sys.stderr.write(f"[conversations] delete error: {e}\n")
        sys.stderr.flush()
        raise HTTPException(status_code=500, detail="Failed to delete conversation")

    return {"success": True}


@router.post("/{conversation_id}/messages")
async def append_messages(
    conversation_id: str,
    body: AppendMessagesRequest,
    user: dict = Depends(require_auth),
):
    user_id = user["user_id"]
    new_messages = body.messages

    if not new_messages:
        raise HTTPException(status_code=400, detail="No messages provided")

    for msg in new_messages:
        if "role" not in msg or "content" not in msg:
            raise HTTPException(status_code=400, detail="Each message must have role and content")
        if "timestamp" not in msg:
            msg["timestamp"] = _now_iso()

    new_messages = _sanitize_for_dynamodb(new_messages)
    table = _get_table()
    now = _now_iso()

    update_expr = (
        "SET messages = list_append(if_not_exists(messages, :empty), :msgs), "
        "message_count = message_count + :cnt, "
        "updated_at = :u"
    )
    expr_values: dict[str, Any] = {
        ":msgs": new_messages,
        ":cnt": len(new_messages),
        ":empty": [],
        ":u": now,
    }

    if body.title:
        update_expr += ", title = :t, title_lower = :tl"
        expr_values[":t"] = body.title.strip()[:200]
        expr_values[":tl"] = body.title.strip()[:200].lower()

    try:
        table.update_item(
            Key={"user_id": user_id, "conversation_id": conversation_id},
            UpdateExpression=update_expr,
            ExpressionAttributeValues=expr_values,
            ConditionExpression="attribute_exists(conversation_id)",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise HTTPException(status_code=404, detail="Conversation not found")
        sys.stderr.write(f"[conversations] append error: {e}\n")
        sys.stderr.flush()
        raise HTTPException(status_code=500, detail="Failed to save messages")

    return {"success": True, "updated_at": now}


def save_conversation_exchange(
    user_id: str,
    conversation_id: str,
    user_message: dict,
    assistant_message: dict,
    title: str | None = None,
) -> bool:
    """
    Utility for chat streaming to persist a user+assistant exchange
    after streaming completes. Returns True on success.
    """
    table = _get_table()
    now = _now_iso()

    messages = [user_message, assistant_message]
    for msg in messages:
        if "timestamp" not in msg:
            msg["timestamp"] = now

    messages = _sanitize_for_dynamodb(messages)

    update_expr = (
        "SET messages = list_append(if_not_exists(messages, :empty), :msgs), "
        "message_count = if_not_exists(message_count, :zero) + :cnt, "
        "updated_at = :u"
    )
    expr_values: dict[str, Any] = {
        ":msgs": messages,
        ":cnt": len(messages),
        ":empty": [],
        ":zero": 0,
        ":u": now,
    }

    if title:
        update_expr += ", title = if_not_exists(title, :t), title_lower = if_not_exists(title_lower, :tl)"
        expr_values[":t"] = title[:200]
        expr_values[":tl"] = title[:200].lower()

    try:
        table.update_item(
            Key={"user_id": user_id, "conversation_id": conversation_id},
            UpdateExpression=update_expr,
            ExpressionAttributeValues=expr_values,
        )
        return True
    except ClientError as e:
        sys.stderr.write(f"[conversations] save_exchange error: {e}\n")
        sys.stderr.flush()
        return False


def load_conversation_messages(user_id: str, conversation_id: str) -> list[dict]:
    """
    Load the messages list for a conversation. Returns [] on any failure.
    Used by chat streaming to hydrate server-side history.
    """
    table = _get_table()
    try:
        resp = table.get_item(
            Key={"user_id": user_id, "conversation_id": conversation_id},
            ProjectionExpression="messages",
        )
    except ClientError as e:
        sys.stderr.write(f"[conversations] load_messages error: {e}\n")
        sys.stderr.flush()
        return []

    item = resp.get("Item")
    if not item:
        return []
    messages = item.get("messages", [])
    return _clean_item(messages) if messages else []


def create_conversation_for_stream(user_id: str, title: str = "New Chat") -> str | None:
    """
    Create a new conversation and return the conversation_id.
    Used by chat streaming when a stream starts without an existing conversation.
    """
    table = _get_table()
    now = _now_iso()
    conv_id = _make_conv_id()

    try:
        table.put_item(Item={
            "user_id": user_id,
            "conversation_id": conv_id,
            "title": title[:200],
            "title_lower": title[:200].lower(),
            "messages": [],
            "message_count": 0,
            "created_at": now,
            "updated_at": now,
        })
        return conv_id
    except ClientError as e:
        sys.stderr.write(f"[conversations] create_for_stream error: {e}\n")
        sys.stderr.flush()
        return None
