"""
Document Analysis router: /api/analysis/* endpoints.

Native FastAPI port of the Flask document_analysis_api blueprint.
Imports business-logic helpers from the existing document_analysis_api module
so nothing is duplicated. When the Flask module is eventually removed, move its
helper functions into app/services/document_analysis.py and update the imports here.
"""

from __future__ import annotations

import hashlib
import io
import json
import csv
import sys
import traceback
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel

from app.dependencies.auth import require_auth

# ---------------------------------------------------------------------------
# Import ALL business logic from the self-contained service module.
# No Flask dependency — document_analysis_api.py can be deleted.
# ---------------------------------------------------------------------------
import app.services.document_analysis as da
from background_tasks import (
    TaskStatus, create_task, get_task, get_active_task_for_project,
    update_task, cancel_task, run_in_background,
)


router = APIRouter(prefix="/api/analysis", tags=["analysis"])


# ---------------------------------------------------------------------------
# Pydantic request models
# ---------------------------------------------------------------------------

class CreateProjectRequest(BaseModel):
    name: str = "Untitled Project"
    description: str = ""

class UpdateProjectRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None

class PresignedUploadRequest(BaseModel):
    files: List[Dict[str, str]]

class ConfirmUploadRequest(BaseModel):
    files: List[Dict[str, str]]

class UpdateConversationRequest(BaseModel):
    history: List[Dict[str, Any]] = []
    original_query: str = ""
    original_result: str = ""
    sources: List[Dict[str, Any]] = []
    analysis_data: Optional[Dict[str, Any]] = None

class RenameConversationRequest(BaseModel):
    title: str

class QueryRequest(BaseModel):
    query: str
    conversation_id: str = ""

class ExportRequest(BaseModel):
    format: str = "csv"
    content: str = ""
    tables: List[Dict[str, Any]] = []
    title: str = "Analysis Results"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user_email(user: dict) -> str:
    return (user.get("email") or "").lower()


def _check_ownership(project_id: str, user: dict):
    """Verify ownership and raise appropriate HTTPException on failure."""
    email = _user_email(user)
    is_owner, metadata, error = da.verify_project_ownership(project_id, email)
    if not is_owner:
        status = 404 if metadata is None else 403
        raise HTTPException(status_code=status, detail=error or "Access denied")
    return metadata


# =========================================================================
# PROJECT CRUD
# =========================================================================

@router.get("/projects")
async def list_projects(user: dict = Depends(require_auth)):
    email = _user_email(user)
    try:
        projects = da.list_all_projects(email)
        for project in projects:
            pid = project.get("project_id")
            if pid:
                project["index_stats"] = da.get_project_index_stats(pid)
        return {"projects": projects}
    except Exception as e:
        print(f"Error listing projects: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects", status_code=201)
async def create_project(
    body: CreateProjectRequest,
    user: dict = Depends(require_auth),
):
    email = _user_email(user)
    project_id = str(uuid.uuid4())
    metadata = {
        "project_id": project_id,
        "name": body.name,
        "description": body.description,
        "user_email": email,
        "user_name": user.get("name", email),
        "documents": [],
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }
    try:
        if da.save_project_metadata(project_id, metadata):
            return metadata
        raise HTTPException(status_code=500, detail="Failed to create project")
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error creating project: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_id}")
async def get_project(project_id: str, user: dict = Depends(require_auth)):
    metadata = _check_ownership(project_id, user)
    try:
        metadata["index_stats"] = da.get_project_index_stats(project_id)
        return metadata
    except Exception as e:
        print(f"Error getting project: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/projects/{project_id}")
async def update_project(
    project_id: str,
    body: UpdateProjectRequest,
    user: dict = Depends(require_auth),
):
    metadata = _check_ownership(project_id, user)
    try:
        if body.name is not None:
            metadata["name"] = body.name
        if body.description is not None:
            metadata["description"] = body.description
        metadata["updated_at"] = datetime.now().isoformat()
        if da.save_project_metadata(project_id, metadata):
            return metadata
        raise HTTPException(status_code=500, detail="Failed to update project")
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error updating project: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str, user: dict = Depends(require_auth)):
    _check_ownership(project_id, user)
    try:
        files_deleted, vectors_deleted = da.delete_project_data(project_id)
        return {
            "message": "Project deleted successfully",
            "files_deleted": files_deleted,
            "vectors_deleted": vectors_deleted,
        }
    except Exception as e:
        print(f"Error deleting project: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# CONVERSATIONS
# =========================================================================

@router.get("/projects/{project_id}/conversations")
async def list_conversations(project_id: str, user: dict = Depends(require_auth)):
    _check_ownership(project_id, user)
    try:
        conversations = da.list_project_conversations(project_id)
        return {"conversations": conversations}
    except Exception as e:
        print(f"Error listing conversations: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_id}/conversations/{conversation_id}")
async def get_conversation(
    project_id: str,
    conversation_id: str,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    try:
        conversation = da.get_conversation_details(project_id, conversation_id)
        if conversation:
            return conversation
        raise HTTPException(status_code=404, detail="Conversation not found")
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error getting conversation: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/projects/{project_id}/conversations/{conversation_id}")
async def update_conversation(
    project_id: str,
    conversation_id: str,
    body: UpdateConversationRequest,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    try:
        success = da.save_conversation_with_metadata(
            project_id=project_id,
            conversation_id=conversation_id,
            history=body.history,
            original_query=body.original_query,
            original_result=body.original_result,
            sources=body.sources,
            analysis_data=body.analysis_data,
        )
        if success:
            return {"message": "Conversation saved"}
        raise HTTPException(status_code=500, detail="Failed to save conversation")
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error updating conversation: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/projects/{project_id}/conversations/{conversation_id}")
async def delete_conversation(
    project_id: str,
    conversation_id: str,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    try:
        key = da.get_conversation_key(project_id, conversation_id)
        da.s3_client.delete_object(Bucket=da.UPLOAD_BUCKET, Key=key)
        return {"message": "Conversation deleted"}
    except Exception as e:
        print(f"Error deleting conversation: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/projects/{project_id}/conversations/{conversation_id}")
async def rename_conversation(
    project_id: str,
    conversation_id: str,
    body: RenameConversationRequest,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    new_title = body.title.strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title is required")
    if len(new_title) > 200:
        raise HTTPException(status_code=400, detail="Title must be 200 characters or less")

    try:
        safe_conv_id = da.sanitize_conversation_id(conversation_id)
        key = da.get_conversation_key(project_id, safe_conv_id)

        response = da.s3_client.get_object(Bucket=da.UPLOAD_BUCKET, Key=key)
        conv_data = json.loads(response["Body"].read().decode("utf-8"))

        conv_data["title"] = new_title
        conv_data["updated_at"] = datetime.now().isoformat()

        da.s3_client.put_object(
            Bucket=da.UPLOAD_BUCKET,
            Key=key,
            Body=json.dumps(conv_data),
            ContentType="application/json",
        )
        return {"message": "Conversation renamed", "title": new_title}
    except da.s3_client.exceptions.NoSuchKey:
        raise HTTPException(status_code=404, detail="Conversation not found")
    except Exception as e:
        print(f"Error renaming conversation: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# DOCUMENT UPLOAD
# =========================================================================

@router.post("/projects/{project_id}/presigned-upload")
async def get_presigned_upload_url(
    project_id: str,
    body: PresignedUploadRequest,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    try:
        upload_urls = []
        for file_info in body.files:
            filename = file_info.get("filename", "")
            content_type = file_info.get("content_type", "application/octet-stream")
            doc_id = str(uuid.uuid4())
            s3_key = f"{da.S3_METADATA_PREFIX}/{project_id}/documents/{doc_id}/{filename}"

            presigned_url = da.s3_client.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": da.UPLOAD_BUCKET,
                    "Key": s3_key,
                    "ContentType": content_type,
                },
                ExpiresIn=3600,
            )
            upload_urls.append({
                "filename": filename,
                "doc_id": doc_id,
                "s3_key": s3_key,
                "upload_url": presigned_url,
            })
        return {"upload_urls": upload_urls}
    except Exception as e:
        print(f"Error generating presigned URLs: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects/{project_id}/confirm-upload")
async def confirm_upload(
    project_id: str,
    body: ConfirmUploadRequest,
    user: dict = Depends(require_auth),
):
    project = _check_ownership(project_id, user)
    try:
        upload_timestamp = datetime.now().isoformat()
        processed_docs = []

        for file_info in body.files:
            doc_id = file_info.get("doc_id")
            filename = file_info.get("filename")
            s3_key = file_info.get("s3_key")

            try:
                da.s3_client.head_object(Bucket=da.UPLOAD_BUCKET, Key=s3_key)
            except Exception:
                continue

            response = da.s3_client.get_object(Bucket=da.UPLOAD_BUCKET, Key=s3_key)
            file_content = response["Body"].read()
            text, num_pages = da.extract_text_from_file(file_content, filename)

            processed_docs.append({
                "doc_id": doc_id,
                "filename": filename,
                "s3_key": s3_key,
                "uploaded_at": upload_timestamp,
                "size": len(file_content),
                "num_pages": num_pages,
                "text_length": len(text),
                "indexed": False,
            })

        if "documents" not in project:
            project["documents"] = []
        project["documents"].extend(processed_docs)
        project["updated_at"] = upload_timestamp
        da.save_project_metadata(project_id, project)

        return {"message": f"Confirmed {len(processed_docs)} documents", "documents": processed_docs}
    except Exception as e:
        print(f"Error confirming upload: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/projects/{project_id}/documents/{doc_id}")
async def delete_document(
    project_id: str,
    doc_id: str,
    user: dict = Depends(require_auth),
):
    project = _check_ownership(project_id, user)
    try:
        doc_to_delete = None
        for doc in project.get("documents", []):
            if doc.get("doc_id") == doc_id:
                doc_to_delete = doc
                break

        if not doc_to_delete:
            raise HTTPException(status_code=404, detail="Document not found")

        prefix = f"{da.S3_METADATA_PREFIX}/{project_id}/documents/{doc_id}/"
        try:
            response = da.s3_client.list_objects_v2(Bucket=da.UPLOAD_BUCKET, Prefix=prefix)
            for obj in response.get("Contents", []):
                da.s3_client.delete_object(Bucket=da.UPLOAD_BUCKET, Key=obj["Key"])
        except Exception as e:
            print(f"Error deleting S3 files: {e}")

        if da.analysis_index:
            try:
                namespace = da.get_project_namespace(project_id)
                da.analysis_index.delete(filter={"doc_id": doc_id}, namespace=namespace)
            except Exception as e:
                print(f"Error deleting from Pinecone: {e}")

        try:
            existing_bm25, existing_chunks = da.load_bm25_from_s3(project_id)
            if existing_chunks:
                updated_chunks = [c for c in existing_chunks if c.get("doc_id") != doc_id]
                if updated_chunks:
                    da.build_and_save_bm25_index(project_id, updated_chunks)
                else:
                    try:
                        s3_key = f"{da._BM25_S3_PREFIX}/{project_id}/bm25_index.pkl"
                        da.s3_client.delete_object(Bucket=da.UPLOAD_BUCKET, Key=s3_key)
                    except Exception:
                        pass
            da.invalidate_bm25_cache(project_id)
        except Exception as bm25_err:
            print(f"Warning: Could not update BM25 index after document deletion: {bm25_err}")

        project["documents"] = [d for d in project.get("documents", []) if d.get("doc_id") != doc_id]
        project["updated_at"] = datetime.now().isoformat()
        da.save_project_metadata(project_id, project)

        return {"message": "Document deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error deleting document: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# INDEXING
# =========================================================================

@router.post("/projects/{project_id}/index/start")
async def start_background_indexing(
    project_id: str,
    user: dict = Depends(require_auth),
):
    project = _check_ownership(project_id, user)
    email = _user_email(user)
    try:
        active_task = get_active_task_for_project(project_id)
        if active_task:
            return {
                "task_id": active_task.get("task_id"),
                "status": "already_running",
                "message": "Indexing is already in progress",
            }

        documents = project.get("documents", [])
        docs_to_index = [d for d in documents if not d.get("indexed")]

        if not docs_to_index:
            return {"status": "complete", "message": "All documents already indexed"}

        task_id = create_task(project_id, "indexing")

        run_in_background(da.background_index_documents, task_id, project_id, email)

        return {
            "task_id": task_id,
            "status": "started",
            "total_documents": len(docs_to_index),
        }
    except Exception as e:
        print(f"Error starting background indexing: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_id}/index/status")
async def get_indexing_status(
    project_id: str,
    task_id: Optional[str] = Query(None),
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    try:
        if task_id:
            task = get_task(task_id)
        else:
            task = get_active_task_for_project(project_id)

        if task:
            return task
        return {"status": "no_task", "message": "No active indexing task"}
    except Exception as e:
        print(f"Error getting indexing status: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects/{project_id}/index/cancel")
async def cancel_indexing(
    project_id: str,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    try:
        task = get_active_task_for_project(project_id)
        if task:
            cancelled = cancel_task(task.get("task_id"))
            if cancelled:
                return {"message": "Indexing cancelled"}
            raise HTTPException(status_code=500, detail="Failed to cancel task")
        return {"message": "No active task to cancel"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error cancelling indexing: {e}", file=sys.stderr)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects/{project_id}/index")
async def index_project_documents_stream(
    project_id: str,
    user: dict = Depends(require_auth),
):
    """Legacy SSE streaming indexing endpoint."""
    _check_ownership(project_id, user)

    def generate():
        try:
            project = da.load_project_metadata(project_id)
            if not project:
                yield f"data: {json.dumps({'error': 'Project not found'})}\n\n"
                return

            documents = project.get("documents", [])
            docs_to_index = [d for d in documents if not d.get("indexed")]

            if not docs_to_index:
                yield f"data: {json.dumps({'status': 'complete', 'message': 'All documents already indexed'})}\n\n"
                return

            namespace = da.get_project_namespace(project_id)
            total_chunks = 0

            for doc_idx, doc in enumerate(docs_to_index):
                doc_id = doc.get("doc_id")
                filename = doc.get("filename")
                s3_key = doc.get("s3_key")

                yield f"data: {json.dumps({'status': 'processing', 'document': filename, 'progress': doc_idx / len(docs_to_index)})}\n\n"

                try:
                    response = da.s3_client.get_object(Bucket=da.UPLOAD_BUCKET, Key=s3_key)
                    file_content = response["Body"].read()
                    text, _ = da.extract_text_from_file(file_content, filename)
                except Exception as e:
                    yield f"data: {json.dumps({'status': 'error', 'document': filename, 'error': str(e)})}\n\n"
                    continue

                doc_context = da.generate_document_context(text, filename)
                chunks = da.chunk_text(text)
                vectors = []

                for chunk_idx, chunk in enumerate(chunks):
                    contextual_text = da.generate_contextual_chunk(chunk, doc_context)
                    embedding = da.get_embedding(contextual_text)
                    if not embedding:
                        continue

                    vector_id = f"{doc_id}-{chunk_idx}"
                    vectors.append({
                        "id": vector_id,
                        "values": embedding,
                        "metadata": {
                            "doc_id": doc_id,
                            "doc_name": filename,
                            "filename": filename,
                            "chunk_index": chunk_idx,
                            "text": chunk,
                            "contextual_text": contextual_text,
                            "project_id": project_id,
                        },
                    })

                    if len(vectors) >= 50:
                        da.analysis_index.upsert(vectors=vectors, namespace=namespace)
                        total_chunks += len(vectors)
                        vectors = []

                if vectors:
                    da.analysis_index.upsert(vectors=vectors, namespace=namespace)
                    total_chunks += len(vectors)

                doc["indexed"] = True
                doc["indexed_at"] = datetime.now().isoformat()
                doc["chunk_count"] = len(chunks)

            project["updated_at"] = datetime.now().isoformat()
            da.save_project_metadata(project_id, project)

            yield f"data: {json.dumps({'status': 'profiling', 'message': 'Analyzing document patterns...'})}\n\n"
            try:
                project_description = project.get("description", "")
                profile = da.profile_project_documents(project_id, documents, project_description=project_description)
                da.save_project_profile(project_id, profile)
                yield f"data: {json.dumps({'status': 'profile_complete', 'domain': profile.get('domain', 'general')})}\n\n"
            except Exception as profile_err:
                print(f"Profile generation warning: {profile_err}")

            yield f"data: {json.dumps({'status': 'complete', 'total_chunks': total_chunks, 'documents_indexed': len(docs_to_index)})}\n\n"
        except Exception as e:
            print(f"Error indexing documents: {e}")
            traceback.print_exc()
            yield f"data: {json.dumps({'status': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# =========================================================================
# QUERY & ANALYSIS  (SSE streaming)
# =========================================================================

@router.post("/projects/{project_id}/query")
async def query_analysis(
    project_id: str,
    body: QueryRequest,
    user: dict = Depends(require_auth),
):
    """Run analysis query across project documents with SSE streaming response."""
    _check_ownership(project_id, user)
    query = body.query
    conversation_id = da.sanitize_conversation_id(body.conversation_id)

    conversation_context = da.get_conversation_context(project_id, conversation_id)
    full_conversation = da.load_conversation_full(project_id, conversation_id)
    analysis_data = full_conversation.get("analysis_data") if full_conversation else None
    research_insights = analysis_data.get("research_insights") if analysis_data else None

    def generate():
        try:
            yield f"data: {json.dumps({'type': 'start', 'conversation_id': conversation_id})}\n\n"

            # --- No-RAG check ---
            rag_needed, direct_response = da.needs_rag(query, project_id)
            if not rag_needed:
                yield f"data: {json.dumps({'type': 'intent', 'intent': 'no_rag', 'complexity': 'simple'})}\n\n"
                yield f"data: {json.dumps({'type': 'content', 'content': direct_response})}\n\n"
                da.append_and_manage_conversation(project_id, conversation_id, query, direct_response)
                yield f"data: {json.dumps({'type': 'complete', 'conversation_id': conversation_id})}\n\n"
                return

            # --- Conversation meta queries ---
            query_lower = query.lower().strip()
            conversation_meta_patterns = [
                "summarize this conversation", "summarize our conversation", "summarize the conversation",
                "summarize this chat", "summarize our chat", "summarize the chat",
                "summarize our discussion", "summarize this discussion",
                "what did we discuss", "what have we discussed", "what did we talk about",
                "recap this conversation", "recap our conversation", "recap the chat",
                "give me a summary of our chat", "give me a summary of this conversation",
            ]
            is_conversation_meta = any(p in query_lower for p in conversation_meta_patterns)

            if is_conversation_meta and conversation_context.get("full_history"):
                yield f"data: {json.dumps({'type': 'intent', 'intent': 'conversation_summary', 'complexity': 'simple'})}\n\n"
                yield f"data: {json.dumps({'type': 'thinking', 'step': 'Summarizing our conversation...'})}\n\n"

                history = conversation_context["full_history"]
                conversation_text = "\n".join([
                    f"{msg['role'].upper()}: {msg['content'][:500]}..."
                    if len(msg.get("content", "")) > 500
                    else f"{msg['role'].upper()}: {msg.get('content', '')}"
                    for msg in history[-20:]
                ])
                summary_prompt = f"""Summarize the following conversation between a user and an AI assistant.
Focus on the main topics discussed, key questions asked, and important findings mentioned.
Be concise but capture the essence of the discussion.

CONVERSATION:
{conversation_text}

Provide a clear, organized summary of what was discussed in this conversation."""

                full_response = ""
                for text_chunk in da.call_nova_pro_streaming(summary_prompt, "You are a helpful assistant that summarizes conversations accurately.", max_tokens=1500):
                    full_response += text_chunk
                    yield f"data: {json.dumps({'type': 'content', 'content': text_chunk})}\n\n"
                da.append_and_manage_conversation(project_id, conversation_id, query, full_response)
                yield f"data: {json.dumps({'type': 'complete', 'conversation_id': conversation_id})}\n\n"
                return

            # --- Load project / namespace ---
            project = da.load_project_metadata(project_id)
            namespace = da.get_project_namespace(project_id)

            documents = project.get("documents", []) if project else []
            indexed_docs = [d for d in documents if d.get("indexed")]

            if not indexed_docs:
                yield f"data: {json.dumps({'type': 'error', 'error': 'No indexed documents found. Please upload and index documents before querying.'})}\n\n"
                return

            if not da.ensure_pinecone_connection():
                yield f"data: {json.dumps({'type': 'error', 'error': 'Vector search service temporarily unavailable. Please try again in a moment.'})}\n\n"
                return

            # --- Intent & complexity ---
            intent = da.classify_query_intent(query)
            query_complexity = da.assess_query_complexity(query)
            yield f"data: {json.dumps({'type': 'intent', 'intent': intent, 'complexity': query_complexity})}\n\n"

            # --- Reformat intent ---
            if intent == "reformat" and conversation_context["context_text"]:
                yield f"data: {json.dumps({'type': 'searching', 'message': 'Reformatting previous response...'})}\n\n"
                recent_messages = conversation_context.get("recent_messages", [])
                last_assistant_response = ""
                for msg in reversed(recent_messages):
                    if msg.get("role") == "assistant":
                        last_assistant_response = msg.get("content", "")
                        break
                if not last_assistant_response:
                    last_assistant_response = conversation_context["context_text"]

                reformat_prompt = f"""The user wants to reformat information from the previous response.

PREVIOUS RESPONSE:
{last_assistant_response}

USER REQUEST: {query}

Reformat the relevant information from the previous response according to the user's request.

FORMATTING RULES:
- If they ask for a table, create a clean markdown table
- NEVER use <br> tags or HTML in tables - instead use separate rows for each item
- Keep table cells concise - one key point per cell, use multiple rows if needed
- Preserve all important data, numbers, and citations [Doc X] from the original
- Do NOT search for new information - only reformat what was already provided"""

                yield f"data: {json.dumps({'type': 'generating', 'message': 'Reformatting...'})}\n\n"
                full_response = ""
                for text_chunk in da.call_nova_pro_streaming(reformat_prompt, "You are a helpful assistant that reformats information clearly and accurately.", max_tokens=4000):
                    full_response += text_chunk
                    yield f"data: {json.dumps({'type': 'content', 'content': text_chunk})}\n\n"
                da.append_and_manage_conversation(project_id, conversation_id, query, full_response)
                yield f"data: {json.dumps({'type': 'complete', 'conversation_id': conversation_id})}\n\n"
                return

            # --- HyDE embedding ---
            project_desc = project.get("description", "")
            doc_filenames = ", ".join([d.get("filename", "") for d in project.get("documents", [])[:5]])
            doc_descriptions = f"{project_desc}. Documents: {doc_filenames}" if project_desc else doc_filenames

            yield f"data: {json.dumps({'type': 'searching', 'message': 'Generating hypothetical answer...'})}\n\n"
            hyde_embedding, hypothetical_doc = da.get_hyde_embedding(query, doc_descriptions, intent)
            if not hyde_embedding:
                yield f"data: {json.dumps({'type': 'error', 'error': 'Failed to generate HyDE embedding'})}\n\n"
                return
            yield f"data: {json.dumps({'type': 'hyde', 'message': 'Using HyDE for semantic search'})}\n\n"

            # --- Build document index ---
            project_docs = project.get("documents", [])
            indexed_docs = [d for d in project_docs if d.get("indexed")]
            doc_index: Dict[str, int] = {}
            doc_index_by_name: Dict[str, int] = {}
            doc_legend: List[Dict] = []

            for idx, doc in enumerate(project_docs, 1):
                did = doc.get("doc_id", "")
                fname = doc.get("filename", "")
                doc_index[did] = idx
                doc_index_by_name[fname] = idx
                doc_legend.append({"num": idx, "name": fname, "doc_id": did})

            yield f"data: {json.dumps({'type': 'doc_index', 'documents': doc_legend})}\n\n"

            chunks: list = []

            # =================================================================
            # ANALYTICAL / STATISTICS path  (per-document → gap fill → synth)
            # =================================================================
            if intent in ("analytical", "statistics", "analytical_statistics") and len(indexed_docs) > 1:
                yield f"data: {json.dumps({'type': 'searching', 'message': f'Analyzing {len(indexed_docs)} documents individually...'})}\n\n"

                per_doc_findings: List[Dict] = []
                all_chunks: List[Dict] = []

                for doc in indexed_docs:
                    d_id = doc.get("doc_id", "")
                    d_name = doc.get("filename", "")
                    d_num = doc_index.get(d_id, 0)

                    yield f"data: {json.dumps({'type': 'searching', 'message': f'Searching [Doc {d_num}]: {d_name[:40]}...'})}\n\n"

                    doc_chunk_count = doc.get("chunks_count", doc.get("chunk_count", 20))
                    adaptive_top_k = da.get_adaptive_top_k(doc_chunk_count, query_complexity, intent, "per_document")

                    try:
                        doc_results = da.analysis_index.query(
                            vector=hyde_embedding,
                            namespace=namespace,
                            top_k=adaptive_top_k,
                            include_metadata=True,
                            filter={"doc_id": {"$eq": d_id}},
                        )
                        doc_chunks = []
                        for match in doc_results.get("matches", []):
                            metadata = match.get("metadata", {})
                            chunk_text = metadata.get("contextual_text", metadata.get("text", ""))
                            if chunk_text:
                                doc_chunks.append({
                                    "text": chunk_text,
                                    "doc_name": d_name,
                                    "doc_id": d_id,
                                    "doc_num": d_num,
                                    "score": match.get("score", 0),
                                })

                        if doc_chunks:
                            all_chunks.extend(doc_chunks)
                            doc_context_text = "\n\n".join([c["text"][:1500] for c in doc_chunks[:5]])

                            if intent == "analytical_statistics":
                                finding_prompt = f"""From "{d_name}", extract BOTH key findings AND numerical data relevant to: {query}\n\nExcerpts:\n{doc_context_text}\n\nProvide:\n1. KEY FINDINGS (2-3 bullet points with quotes)\n2. NUMERICAL DATA (all relevant numbers)\n\nIf no relevant content, say "No relevant findings."\nKeep response under 250 words."""
                            elif intent == "statistics":
                                finding_prompt = f"""Extract numerical data from "{d_name}" that is RELEVANT to this question: {query}\n\nExcerpts:\n{doc_context_text}\n\nOnly extract numbers that directly answer or relate to the user's question.\nFormat: "- [value]: [who/what] - [context]"\nIf no relevant numerical data, say "No relevant data."\nKeep under 200 words."""
                            else:
                                finding_prompt = f"""Based on these excerpts from "{d_name}", briefly identify key findings relevant to: {query}\n\nExcerpts:\n{doc_context_text}\n\nProvide 2-4 bullet points of specific findings with quotes where possible. If no relevant content, say "No relevant findings."\nKeep response under 200 words."""

                            try:
                                finding_response = da.bedrock_runtime.converse(
                                    modelId=da.NOVA_PRO_MODEL,
                                    messages=[{"role": "user", "content": [{"text": finding_prompt}]}],
                                    inferenceConfig={"maxTokens": 300, "temperature": 0.3},
                                )
                                findings = finding_response["output"]["message"]["content"][0]["text"]
                                if "no relevant" not in findings.lower():
                                    per_doc_findings.append({"doc_num": d_num, "doc_name": d_name, "findings": findings})
                            except Exception as e:
                                print(f"Error getting findings for {d_name}: {e}")
                    except Exception as e:
                        print(f"Error searching document {d_id}: {e}")

                yield f"data: {json.dumps({'type': 'found', 'chunks': len(all_chunks), 'documents': [f['doc_name'] for f in per_doc_findings]})}\n\n"

                if per_doc_findings:
                    findings_context = "\n\n".join([
                        f"=== [Doc {f['doc_num']}] {f['doc_name']} ===\n{f['findings']}"
                        for f in per_doc_findings
                    ])

                    # --- Gap filling ---
                    MAX_GAP_ROUNDS = 3
                    all_gap_chunks: List[Dict] = []
                    filled_gaps: List[str] = []

                    for round_num in range(1, MAX_GAP_ROUNDS + 1):
                        yield f"data: {json.dumps({'type': 'searching', 'message': f'Gap analysis round {round_num}/{MAX_GAP_ROUNDS}...'})}\n\n"

                        current_content_summary = findings_context
                        if all_gap_chunks:
                            current_content_summary += "\n\nADDITIONAL RETRIEVED CONTENT:\n" + "\n".join([
                                f"- {c['gap_topic']}: [Doc {c['doc_num']}]" for c in all_gap_chunks[:10]
                            ])
                        if filled_gaps:
                            current_content_summary += f"\n\nPREVIOUSLY FILLED GAPS: {', '.join(filled_gaps)}"

                        profile = da.get_project_profile(project_id)
                        gap_prompt = da._build_dynamic_gap_prompt(query, intent, current_content_summary, profile)

                        try:
                            gap_response = da.bedrock_runtime.converse(
                                modelId=da.NOVA_PRO_MODEL,
                                messages=[{"role": "user", "content": [{"text": gap_prompt}]}],
                                inferenceConfig={"maxTokens": 300, "temperature": 0.3},
                            )
                            gaps_text = gap_response["output"]["message"]["content"][0]["text"]

                            if "NO_GAPS" in gaps_text.upper():
                                yield f"data: {json.dumps({'type': 'searching', 'message': f'No more gaps found after round {round_num}. Proceeding to synthesis.'})}\n\n"
                                break

                            yield f"data: {json.dumps({'type': 'searching', 'message': f'Round {round_num}: Filling identified gaps...'})}\n\n"

                            gap_lines = [line.strip() for line in gaps_text.split("\n") if line.strip().startswith("-") or "gap" in line.lower()]
                            round_chunks: List[Dict] = []

                            for gap_line in gap_lines[:4]:
                                gap_query = gap_line.replace("-", "").replace("Gap:", "").replace("gap:", "").strip()
                                if len(gap_query) < 10:
                                    continue
                                if any(filled.lower() in gap_query.lower() for filled in filled_gaps):
                                    continue

                                gap_embedding = da.get_embedding(f"{query} {gap_query}")
                                if not gap_embedding:
                                    continue

                                gap_top_k = da.get_adaptive_top_k(0, query_complexity, intent, "gap_filling")
                                try:
                                    gap_results = da.analysis_index.query(
                                        vector=gap_embedding,
                                        namespace=namespace,
                                        top_k=gap_top_k,
                                        include_metadata=True,
                                    )
                                    chunks_found = 0
                                    for match in gap_results.get("matches", []):
                                        metadata = match.get("metadata", {})
                                        chunk_text = metadata.get("contextual_text", metadata.get("text", ""))
                                        g_doc_id = metadata.get("doc_id", "")
                                        g_doc_name = metadata.get("doc_name", metadata.get("filename", ""))
                                        g_doc_num = doc_index.get(g_doc_id) or doc_index_by_name.get(g_doc_name, 0)

                                        def _chunk_hash(t):
                                            normalized = " ".join(t.lower().split())[:500]
                                            return hashlib.md5(normalized.encode()).hexdigest()

                                        existing_hashes = set(_chunk_hash(c.get("text", "")) for c in all_chunks + all_gap_chunks)
                                        existing_ids = set(f"{c.get('doc_id', '')}-{c.get('chunk_index', 0)}" for c in all_chunks + all_gap_chunks)
                                        c_hash = _chunk_hash(chunk_text)
                                        c_id = f"{g_doc_id}-{metadata.get('chunk_index', 0)}"

                                        if chunk_text and c_hash not in existing_hashes and c_id not in existing_ids:
                                            round_chunks.append({
                                                "text": chunk_text,
                                                "doc_name": g_doc_name,
                                                "doc_id": g_doc_id,
                                                "doc_num": g_doc_num,
                                                "gap_topic": gap_query[:50],
                                                "round": round_num,
                                                "score": match.get("score", 0),
                                            })
                                            chunks_found += 1
                                    if chunks_found > 0:
                                        filled_gaps.append(gap_query[:30])
                                except Exception as e:
                                    print(f"Error searching for gap: {e}")

                            if round_chunks:
                                yield f"data: {json.dumps({'type': 'found', 'chunks': len(round_chunks), 'message': f'Round {round_num}: Found {len(round_chunks)} chunks'})}\n\n"
                                all_gap_chunks.extend(round_chunks)
                            else:
                                yield f"data: {json.dumps({'type': 'searching', 'message': f'Round {round_num}: No new content found. Stopping gap-filling.'})}\n\n"
                                break
                        except Exception as e:
                            print(f"Error in gap analysis round {round_num}: {e}")
                            break

                    all_chunks.extend(all_gap_chunks)
                    yield f"data: {json.dumps({'type': 'generating', 'message': f'Synthesizing findings from {len(per_doc_findings)} documents ({len(all_chunks)} total chunks)...'})}\n\n"

                    diverse_chunks = da.select_diverse_chunks(all_chunks, max_chunks=25, min_per_doc=2)
                    top_chunks_context = "\n\n---\n\n".join([f"[Doc {c['doc_num']}]\n{c['text']}" for c in diverse_chunks])

                    analytical_confidence, analytical_confidence_reason = da.assess_answer_confidence(query, diverse_chunks)
                    low_confidence_prefix = ""
                    if analytical_confidence < 0.3:
                        yield f"data: {json.dumps({'type': 'thinking', 'step': f'Low confidence ({int(analytical_confidence*100)}%): {analytical_confidence_reason}'})}\n\n"
                        low_confidence_prefix = f"NOTE: The documents may not contain sufficient information to fully answer this question ({analytical_confidence_reason}). Answer based on what IS available, and clearly state what information is missing.\n\n"
                    elif analytical_confidence < 0.5:
                        yield f"data: {json.dumps({'type': 'thinking', 'step': f'Moderate confidence ({int(analytical_confidence*100)}%): {analytical_confidence_reason}'})}\n\n"

                    gap_context = ""
                    if all_gap_chunks:
                        gap_context = "\n\nADDITIONAL CONTENT (retrieved through iterative gap-filling):\n" + "\n\n".join([
                            f"[Doc {c['doc_num']}] (Round {c.get('round', 1)}, for: {c['gap_topic']})\n{c['text']}"
                            for c in all_gap_chunks[:15]
                        ])

                    if intent == "analytical_statistics":
                        prompt = low_confidence_prefix + f"""Answer this question with BOTH comprehensive analysis AND numerical data: {query}

FINDINGS AND DATA BY DOCUMENT:
{findings_context}

RAW EXCERPTS:
{top_chunks_context}
{gap_context}

PROVIDE A HYBRID RESPONSE:
1. **ANALYSIS SUMMARY** (2-3 paragraphs) - Key findings and insights, cross-document patterns, cite [Doc N]
2. **NUMERICAL DATA TABLE** | Category | Value | Context | Source |
3. **SYNTHESIS** (1 paragraph) - How numbers support the analysis

Be comprehensive but focused on relevance to the question."""
                        system_prompt = "You are an expert analyst who combines qualitative insights with quantitative data."
                    elif intent == "statistics":
                        prompt = low_confidence_prefix + f"""Answer this specific question using numerical data from the documents: {query}

RELEVANT NUMERICAL DATA EXTRACTED:
{findings_context}

RAW EXCERPTS:
{top_chunks_context}
{gap_context}

INSTRUCTIONS:
1. DIRECTLY ANSWER the user's question
2. Present ONLY relevant numbers in MARKDOWN TABLE format
3. Cite sources: [Doc N]
4. If the specific data requested is not in the documents, clearly state what IS available."""
                        system_prompt = "You are a precise data analyst. Answer the specific question asked using only relevant numbers."
                    else:
                        prompt = low_confidence_prefix + f"""You are synthesizing findings from multiple documents to answer: {query}

FINDINGS BY DOCUMENT:
{findings_context}

RAW EXCERPTS FOR DIRECT QUOTES:
{top_chunks_context}
{gap_context}

INSTRUCTIONS:
1. Synthesize findings across all documents into a coherent, comprehensive response
2. Note which documents agree, disagree, or provide unique perspectives
3. Use specific citations [Doc N] for all claims
4. Include direct quotes where impactful
5. Be thorough - you have extensive context available"""
                        system_prompt = "You are an expert analyst synthesizing multi-document research. Be thorough and cite all sources."
                else:
                    # Fallback: no per-doc findings → global hybrid search
                    yield f"data: {json.dumps({'type': 'searching', 'message': 'Per-document search found no findings. Trying global search...'})}\n\n"

                    bm25_fallback, bm25_chunks_fallback = da.get_bm25_index(project_id, namespace)
                    fallback_top_k = da.get_adaptive_top_k(0, query_complexity, intent, "standard")
                    fallback_results = da.analysis_index.query(
                        vector=hyde_embedding,
                        namespace=namespace,
                        top_k=fallback_top_k * 2,
                        include_metadata=True,
                    )

                    fallback_chunks = []
                    for match in fallback_results.get("matches", []):
                        metadata = match.get("metadata", {})
                        fb_doc_id = metadata.get("doc_id", "")
                        fb_doc_name = metadata.get("doc_name", metadata.get("filename", ""))
                        fb_doc_num = doc_index.get(fb_doc_id) or doc_index_by_name.get(fb_doc_name, 0)
                        fallback_chunks.append({
                            "text": metadata.get("contextual_text", metadata.get("text", "")),
                            "doc_name": fb_doc_name,
                            "doc_id": fb_doc_id,
                            "doc_num": fb_doc_num,
                            "score": match.get("score", 0),
                        })

                    if bm25_fallback and bm25_chunks_fallback:
                        fallback_chunks = da.hybrid_search(
                            query=query,
                            semantic_results=fallback_chunks,
                            project_id=project_id,
                            bm25=bm25_fallback,
                            bm25_chunks=bm25_chunks_fallback,
                            top_k=fallback_top_k,
                        )
                    else:
                        fallback_chunks = fallback_chunks[:fallback_top_k]

                    all_chunks = fallback_chunks

                    if fallback_chunks:
                        yield f"data: {json.dumps({'type': 'found', 'chunks': len(fallback_chunks), 'message': 'Global search found content'})}\n\n"
                        fallback_confidence, fallback_reason = da.assess_answer_confidence(query, fallback_chunks)
                        fallback_prefix = ""
                        if fallback_confidence < 0.3:
                            yield f"data: {json.dumps({'type': 'thinking', 'step': f'Low confidence ({int(fallback_confidence*100)}%): {fallback_reason}'})}\n\n"
                            fallback_prefix = f"NOTE: Limited relevant information found. {fallback_reason}. Answer based on what IS available.\n\n"

                        diverse_fallback = da.select_diverse_chunks(fallback_chunks, max_chunks=15, min_per_doc=2)
                        context = "\n\n---\n\n".join([f"[Doc {c['doc_num']}]\n{c['text']}" for c in diverse_fallback])
                        dynamic_context = da.get_dynamic_system_context(project)
                        prompt = fallback_prefix + da.INTELLIGENT_ANALYSIS_PROMPT.format(
                            system_context=dynamic_context,
                            context=context,
                            query=query,
                        )
                    else:
                        yield f"data: {json.dumps({'type': 'thinking', 'step': 'No relevant content found in documents'})}\n\n"
                        prompt = f"""The user asked: {query}

Unfortunately, after searching all indexed documents, no relevant content was found.
Please inform the user that the documents do not appear to contain information related to their query."""

                    system_prompt = "You are an expert document analyst."

                chunks = all_chunks

            # =================================================================
            # STANDARD / CONVERSATIONAL path  (hybrid search → rerank)
            # =================================================================
            else:
                yield f"data: {json.dumps({'type': 'searching', 'message': 'Searching documents (hybrid: semantic + keyword)...'})}\n\n"

                standard_top_k = da.get_adaptive_top_k(0, query_complexity, intent, "standard")
                fetch_top_k = max(standard_top_k * 3, 50)

                decomposed_chunks: List[Dict] = []
                if query_complexity == "complex":
                    yield f"data: {json.dumps({'type': 'thinking', 'step': 'Decomposing complex query...'})}\n\n"
                    decomposed_chunks = da.search_with_decomposition(
                        query=query,
                        hyde_embedding=hyde_embedding,
                        namespace=namespace,
                        project_id=project_id,
                        doc_index=doc_index,
                        doc_index_by_name=doc_index_by_name,
                        top_k=standard_top_k,
                    )
                    if decomposed_chunks:
                        yield f"data: {json.dumps({'type': 'searching', 'message': f'Found {len(decomposed_chunks)} chunks from sub-queries'})}\n\n"

                results = da.analysis_index.query(
                    vector=hyde_embedding,
                    namespace=namespace,
                    top_k=fetch_top_k,
                    include_metadata=True,
                )

                semantic_chunks = []
                for match in results.get("matches", []):
                    metadata = match.get("metadata", {})
                    s_doc_name = metadata.get("doc_name", metadata.get("filename", "Unknown"))
                    s_doc_id = metadata.get("doc_id", "")
                    s_doc_num = doc_index.get(s_doc_id) or doc_index_by_name.get(s_doc_name, 0)
                    semantic_chunks.append({
                        "text": metadata.get("contextual_text", metadata.get("text", "")),
                        "doc_name": s_doc_name,
                        "doc_id": s_doc_id,
                        "doc_num": s_doc_num,
                        "chunk_index": metadata.get("chunk_index", 0),
                        "score": match.get("score", 0),
                    })

                if decomposed_chunks:
                    seen_texts = set(c.get("text", "")[:100] for c in semantic_chunks)
                    for dc in decomposed_chunks:
                        if dc.get("text", "")[:100] not in seen_texts:
                            semantic_chunks.append(dc)
                            seen_texts.add(dc.get("text", "")[:100])

                bm25, cached_chunks = da.get_bm25_index(project_id, namespace)
                if bm25 and cached_chunks:
                    chunks = da.hybrid_search(
                        query=query,
                        semantic_results=semantic_chunks,
                        project_id=project_id,
                        bm25=bm25,
                        bm25_chunks=cached_chunks,
                        semantic_weight=0.6,
                        bm25_weight=0.4,
                        top_k=standard_top_k * 2,
                    )
                else:
                    chunks = semantic_chunks[: standard_top_k * 2]

                if query_complexity in ("moderate", "complex") and len(chunks) > 5:
                    yield f"data: {json.dumps({'type': 'searching', 'message': 'Re-ranking results for relevance...'})}\n\n"
                    chunks = da.rerank_chunks_llm(query, chunks, top_k=standard_top_k)
                else:
                    chunks = chunks[:standard_top_k]

                seen_docs = set(c.get("doc_name", "") for c in chunks)
                yield f"data: {json.dumps({'type': 'found', 'chunks': len(chunks), 'documents': list(seen_docs), 'search_type': 'hybrid+rerank'})}\n\n"

                confidence, confidence_reason = da.assess_answer_confidence(query, chunks)
                low_confidence_prefix = ""
                if confidence < 0.3:
                    yield f"data: {json.dumps({'type': 'thinking', 'step': f'Low confidence ({int(confidence*100)}%): {confidence_reason}'})}\n\n"
                    low_confidence_prefix = f"NOTE: The documents may not contain sufficient information to fully answer this question ({confidence_reason}). Answer based on what IS available, and clearly state what information is missing.\n\n"

                diverse_chunks = da.select_diverse_chunks(chunks, max_chunks=15, min_per_doc=2)
                context_parts = []
                for chunk in diverse_chunks:
                    doc_ref = f"[Doc {chunk['doc_num']}]" if chunk["doc_num"] > 0 else f"[{chunk['doc_name']}]"
                    context_parts.append(f"{doc_ref}\n{chunk['text']}")
                context = "\n\n---\n\n".join(context_parts)

                if intent == "conversational":
                    prompt = low_confidence_prefix + da.CHAT_SYSTEM_PROMPT.format(context=context, query=query)
                    system_prompt = "You are a knowledgeable expert explaining complex topics. Write in flowing paragraphs, not templates."
                elif intent == "analytical_statistics":
                    prompt = low_confidence_prefix + f"""Provide BOTH analysis and numerical data for: {query}

DOCUMENT EXCERPTS:
{context}

Respond with:
1. **Key Findings** - Main insights with citations [Doc N]
2. **Numerical Data** - Table of relevant numbers
3. **Summary** - How findings and numbers connect"""
                    system_prompt = "You are an expert analyst combining qualitative and quantitative insights."
                elif intent == "statistics":
                    prompt = low_confidence_prefix + da.STATISTICS_EXTRACTION_PROMPT.format(context=context, query=query)
                    system_prompt = "You are a data extraction specialist. Extract ONLY actual numerical values from documents."
                else:
                    prompt = low_confidence_prefix + da.CHAT_SYSTEM_PROMPT.format(context=context, query=query)
                    system_prompt = "You are a helpful research assistant. Answer directly and specifically."

            # --- Include conversation context ---
            if conversation_context["context_text"]:
                if intent in ("conversational", "direct", "utility", "statistics", "analytical_statistics"):
                    prompt = f"""CONVERSATION HISTORY:
{conversation_context['context_text']}

---

CURRENT USER REQUEST:
{prompt}

IMPORTANT:
- The user's question likely references the previous conversation
- Maintain consistency with previous answers"""
                else:
                    prompt = f"""PREVIOUS CONVERSATION CONTEXT:
{conversation_context['context_text'][:4000]}

---

NEW ANALYSIS REQUEST:
{prompt}"""

            # --- Stream final response ---
            yield f"data: {json.dumps({'type': 'generating', 'message': 'Generating final response...'})}\n\n"

            full_response = ""
            for text_chunk in da.call_nova_pro_streaming(prompt, system_prompt, max_tokens=4000):
                full_response += text_chunk
                yield f"data: {json.dumps({'type': 'content', 'content': text_chunk})}\n\n"

            # --- Save conversation ---
            da.append_and_manage_conversation(project_id, conversation_id, query, full_response)

            sources = [{"doc_name": c["doc_name"], "doc_id": c["doc_id"]} for c in chunks[:10]]
            da.save_conversation_with_metadata(
                project_id=project_id,
                conversation_id=conversation_id,
                history=conversation_context["full_history"] + [
                    {"role": "user", "content": query, "timestamp": datetime.now().isoformat()},
                    {"role": "assistant", "content": full_response, "timestamp": datetime.now().isoformat()},
                ],
                original_query=query,
                original_result=full_response,
                sources=sources,
                analysis_data=analysis_data,
                doc_index=doc_legend,
            )

            yield f"data: {json.dumps({'type': 'complete', 'conversation_id': conversation_id})}\n\n"

        except Exception as e:
            print(f"Error in query_analysis: {e}")
            traceback.print_exc()
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# =========================================================================
# SYNTHESIS (simpler SSE streaming)
# =========================================================================

@router.post("/projects/{project_id}/synthesis")
async def synthesis_query(
    project_id: str,
    body: QueryRequest,
    user: dict = Depends(require_auth),
):
    _check_ownership(project_id, user)
    query = body.query
    conversation_id = da.sanitize_conversation_id(body.conversation_id)

    def generate():
        try:
            yield f"data: {json.dumps({'type': 'start', 'session_id': conversation_id})}\n\n"

            namespace = da.get_project_namespace(project_id)
            project = da.load_project_metadata(project_id)
            doc_descriptions = ", ".join([d.get("filename", "") for d in project.get("documents", [])[:5]]) if project else ""

            yield f"data: {json.dumps({'type': 'thinking', 'step': 'Generating hypothetical answer (HyDE)...'})}\n\n"
            hyde_embedding, _ = da.get_hyde_embedding(query, doc_descriptions)
            if not hyde_embedding:
                yield f"data: {json.dumps({'type': 'error', 'error': 'Failed to generate HyDE embedding'})}\n\n"
                return

            yield f"data: {json.dumps({'type': 'thinking', 'step': 'Searching with hybrid (semantic + keyword)...'})}\n\n"

            results = da.analysis_index.query(
                vector=hyde_embedding,
                namespace=namespace,
                top_k=40,
                include_metadata=True,
            )

            semantic_chunks = []
            for match in results.get("matches", []):
                metadata = match.get("metadata", {})
                semantic_chunks.append({
                    "text": metadata.get("contextual_text", metadata.get("text", "")),
                    "doc_name": metadata.get("doc_name", metadata.get("filename", "")),
                    "score": match.get("score", 0),
                })

            bm25, cached_chunks = da.get_bm25_index(project_id, namespace)
            if bm25 and cached_chunks:
                chunks = da.hybrid_search(
                    query=query,
                    semantic_results=semantic_chunks,
                    project_id=project_id,
                    bm25=bm25,
                    bm25_chunks=cached_chunks,
                    top_k=15,
                )
            else:
                chunks = semantic_chunks[:15]

            yield f"data: {json.dumps({'type': 'thinking', 'step': f'Found {len(chunks)} relevant passages'})}\n\n"

            context = "\n\n".join([f"[{c['doc_name']}]: {c['text']}" for c in chunks[:10]])
            prompt = f"""Based on these document excerpts, answer the question.

{context}

Question: {query}

Provide a clear, specific answer with citations to the documents."""

            yield f"data: {json.dumps({'type': 'thinking', 'step': 'Synthesizing answer...'})}\n\n"
            full_response = ""
            for text_chunk in da.call_nova_pro_streaming(prompt, max_tokens=2000):
                full_response += text_chunk
                yield f"data: {json.dumps({'type': 'content', 'content': text_chunk})}\n\n"

            yield f"data: {json.dumps({'type': 'complete'})}\n\n"
        except Exception as e:
            print(f"Error in synthesis_query: {e}")
            traceback.print_exc()
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# =========================================================================
# EXPORT & HEALTH
# =========================================================================

@router.post("/export")
async def export_results(body: ExportRequest, user: dict = Depends(require_auth)):
    if body.format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([body.title])
        writer.writerow([])
        for table in body.tables:
            headers = table.get("headers", [])
            rows = table.get("rows", [])
            if headers:
                writer.writerow(headers)
            for row in rows:
                writer.writerow(row)
            writer.writerow([])
        if body.content:
            writer.writerow(["Analysis"])
            writer.writerow([body.content])

        output.seek(0)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={body.title}.csv"},
        )
    raise HTTPException(status_code=400, detail="Unsupported export format")


@router.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "pinecone_connected": da.analysis_index is not None,
        "timestamp": datetime.now().isoformat(),
    }
