#!/usr/bin/env python3
"""
Conversation persistence API -- DynamoDB-backed CRUD for chat history.

Endpoints:
    GET    /api/conversations              List conversations (metadata only)
    POST   /api/conversations              Create a new conversation
    GET    /api/conversations/<id>         Get conversation with messages
    PUT    /api/conversations/<id>         Update conversation (rename)
    DELETE /api/conversations/<id>         Delete conversation
    POST   /api/conversations/<id>/messages  Append message(s)
"""

import os
import sys
import time
from datetime import datetime
from decimal import Decimal
from typing import Optional

import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError
from flask import jsonify, request, g

from cognito_auth import require_auth, optional_auth

AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
TABLE_NAME = os.getenv("CONVERSATIONS_TABLE", "decipher-conversations")

_dynamodb_resource = None
_table = None


def _get_table():
    global _dynamodb_resource, _table
    if _table is None:
        _dynamodb_resource = boto3.resource("dynamodb", region_name=AWS_REGION)
        _table = _dynamodb_resource.Table(TABLE_NAME)
    return _table


def _now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def _generate_conversation_id() -> str:
    from ulid import ULID
    return f"conv-{ULID()}"


def _generate_conversation_id_fallback() -> str:
    """Fallback if ulid is not installed."""
    import uuid
    ts = int(time.time() * 1000)
    return f"conv-{ts}-{uuid.uuid4().hex[:8]}"


def _make_conv_id() -> str:
    try:
        return _generate_conversation_id()
    except ImportError:
        return _generate_conversation_id_fallback()


MAX_MESSAGES_PER_ITEM = 500
MAX_ITEM_SIZE_BYTES = 350_000  # stay well under 400KB DynamoDB limit


def _sanitize_for_dynamodb(obj):
    """Recursively convert float values to Decimal for DynamoDB compatibility."""
    if isinstance(obj, float):
        if obj != obj:  # NaN
            return None
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _sanitize_for_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_dynamodb(v) for v in obj]
    return obj


def register_conversation_routes(app):
    """Register all conversation CRUD routes on the Flask app."""

    @app.route("/api/conversations", methods=["GET"])
    @require_auth
    def list_conversations():
        user_id = g.user_id
        search_query = request.args.get("q", "").strip().lower()
        limit = min(int(request.args.get("limit", 50)), 100)
        last_key = request.args.get("last_key")

        table = _get_table()

        if search_query:
            query_kwargs = {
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
            import json as _json
            try:
                query_kwargs["ExclusiveStartKey"] = _json.loads(last_key)
            except Exception:
                pass

        try:
            resp = table.query(**query_kwargs)
        except ClientError as e:
            sys.stderr.write(f"[conversations] DynamoDB query error: {e}\n")
            sys.stderr.flush()
            return jsonify({"success": False, "error": "Failed to load conversations"}), 500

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

        result = {"success": True, "conversations": conversations}

        next_key = resp.get("LastEvaluatedKey")
        if next_key:
            import json as _json
            result["last_key"] = _json.dumps(next_key)

        return jsonify(result)

    @app.route("/api/conversations", methods=["POST"])
    @require_auth
    def create_conversation():
        user_id = g.user_id
        data = request.get_json(silent=True) or {}
        title = data.get("title", "New Chat")
        initial_messages = data.get("messages", [])

        now = _now_iso()
        conv_id = _make_conv_id()

        item = {
            "user_id": user_id,
            "conversation_id": conv_id,
            "title": title[:200],
            "title_lower": title[:200].lower(),
            "messages": initial_messages,
            "message_count": len(initial_messages),
            "created_at": now,
            "updated_at": now,
        }

        table = _get_table()
        try:
            table.put_item(Item=item)
        except ClientError as e:
            sys.stderr.write(f"[conversations] create error: {e}\n")
            sys.stderr.flush()
            return jsonify({"success": False, "error": "Failed to create conversation"}), 500

        return jsonify({
            "success": True,
            "conversation": {
                "id": conv_id,
                "title": item["title"],
                "created_at": now,
                "updated_at": now,
                "message_count": len(initial_messages),
            },
        }), 201

    @app.route("/api/conversations/<conversation_id>", methods=["GET"])
    @require_auth
    def get_conversation(conversation_id):
        user_id = g.user_id
        table = _get_table()

        try:
            resp = table.get_item(Key={"user_id": user_id, "conversation_id": conversation_id})
        except ClientError as e:
            sys.stderr.write(f"[conversations] get error: {e}\n")
            sys.stderr.flush()
            return jsonify({"success": False, "error": "Failed to load conversation"}), 500

        item = resp.get("Item")
        if not item:
            return jsonify({"success": False, "error": "Conversation not found"}), 404

        return jsonify({
            "success": True,
            "conversation": {
                "id": item["conversation_id"],
                "title": item.get("title", "Untitled"),
                "messages": item.get("messages", []),
                "message_count": int(item.get("message_count", 0)),
                "created_at": item.get("created_at", ""),
                "updated_at": item.get("updated_at", ""),
            },
        })

    @app.route("/api/conversations/<conversation_id>", methods=["PUT"])
    @require_auth
    def update_conversation(conversation_id):
        user_id = g.user_id
        data = request.get_json(silent=True) or {}
        new_title = data.get("title")

        if not new_title or not new_title.strip():
            return jsonify({"success": False, "error": "Title is required"}), 400

        table = _get_table()
        now = _now_iso()

        try:
            table.update_item(
                Key={"user_id": user_id, "conversation_id": conversation_id},
                UpdateExpression="SET title = :t, title_lower = :tl, updated_at = :u",
                ExpressionAttributeValues={":t": new_title.strip()[:200], ":tl": new_title.strip()[:200].lower(), ":u": now},
                ConditionExpression="attribute_exists(conversation_id)",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify({"success": False, "error": "Conversation not found"}), 404
            sys.stderr.write(f"[conversations] update error: {e}\n")
            sys.stderr.flush()
            return jsonify({"success": False, "error": "Failed to update conversation"}), 500

        return jsonify({"success": True, "title": new_title.strip()[:200], "updated_at": now})

    @app.route("/api/conversations/<conversation_id>", methods=["DELETE"])
    @require_auth
    def delete_conversation(conversation_id):
        user_id = g.user_id
        table = _get_table()

        try:
            table.delete_item(
                Key={"user_id": user_id, "conversation_id": conversation_id},
                ConditionExpression="attribute_exists(conversation_id)",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify({"success": False, "error": "Conversation not found"}), 404
            sys.stderr.write(f"[conversations] delete error: {e}\n")
            sys.stderr.flush()
            return jsonify({"success": False, "error": "Failed to delete conversation"}), 500

        return jsonify({"success": True})

    @app.route("/api/conversations/<conversation_id>/messages", methods=["POST"])
    @require_auth
    def append_messages(conversation_id):
        user_id = g.user_id
        data = request.get_json(silent=True) or {}
        new_messages = data.get("messages", [])

        if not new_messages:
            return jsonify({"success": False, "error": "No messages provided"}), 400

        for msg in new_messages:
            if "role" not in msg or "content" not in msg:
                return jsonify({"success": False, "error": "Each message must have role and content"}), 400
            if "timestamp" not in msg:
                msg["timestamp"] = _now_iso()

        new_messages = _sanitize_for_dynamodb(new_messages)
        table = _get_table()
        now = _now_iso()

        title_update = data.get("title")

        update_expr = (
            "SET messages = list_append(if_not_exists(messages, :empty), :msgs), "
            "message_count = message_count + :cnt, "
            "updated_at = :u"
        )
        expr_values = {
            ":msgs": new_messages,
            ":cnt": len(new_messages),
            ":empty": [],
            ":u": now,
        }

        if title_update:
            update_expr += ", title = :t, title_lower = :tl"
            expr_values[":t"] = title_update.strip()[:200]
            expr_values[":tl"] = title_update.strip()[:200].lower()

        try:
            table.update_item(
                Key={"user_id": user_id, "conversation_id": conversation_id},
                UpdateExpression=update_expr,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(conversation_id)",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify({"success": False, "error": "Conversation not found"}), 404
            sys.stderr.write(f"[conversations] append error: {e}\n")
            sys.stderr.flush()
            return jsonify({"success": False, "error": "Failed to save messages"}), 500

        return jsonify({"success": True, "updated_at": now})


def save_conversation_exchange(
    user_id: str,
    conversation_id: str,
    user_message: dict,
    assistant_message: dict,
    title: Optional[str] = None,
) -> bool:
    """
    Utility for chat_api.py to persist a user+assistant exchange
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
    expr_values = {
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


def create_conversation_for_stream(user_id: str, title: str = "New Chat") -> Optional[str]:
    """
    Create a new conversation and return the conversation_id.
    Used by chat_api.py when a stream starts without an existing conversation.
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
