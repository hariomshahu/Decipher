"""
Evidence Tracing & Landscape Analysis API
Flask Blueprint for all evidence tracing endpoints.

Features:
- Project management (CRUD)
- Document collection management
- Narrative extraction
- Trace execution
- Actor mapping
- Pattern detection
- Gap analysis
- Comparison generation
- Export functionality
"""

import os
import json
import uuid
import traceback
from datetime import datetime
from typing import Dict, List, Optional
from flask import Blueprint, request, jsonify, Response, stream_with_context
import boto3
from botocore.config import Config
from pinecone import Pinecone
from dotenv import load_dotenv
import PyPDF2
import docx
import io

from .models import (
    EvidenceProject, DocumentCollection, CollectionType, TrackedDocument,
    Narrative, NarrativeTrace, Actor, Pattern, Gap,
    generate_project_id, generate_collection_id, generate_narrative_id
)
from .narrative_extractor import NarrativeExtractor
from .trace_engine import TraceEngine
from .actor_mapper import ActorMapper
from .pattern_detector import PatternDetector
from .gap_analyzer import GapAnalyzer
from .comparison_generator import ComparisonGenerator
from .export_handler import ExportHandler
from cognito_auth import require_auth

load_dotenv()

# ==========================================
# CONFIGURATION
# ==========================================

AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
UPLOAD_BUCKET = os.getenv("UPLOAD_BUCKET") or os.getenv("S3_BUCKET")
EVIDENCE_INDEX_NAME = os.getenv("EVIDENCE_INDEX_NAME", "document-analysis")
EVIDENCE_INDEX_HOST = os.getenv("EVIDENCE_INDEX_HOST", "https://document-analysis-ycflunf.svc.aped-4627-b74a.pinecone.io")
S3_EVIDENCE_PREFIX = "evidence-projects"

NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"

CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200

# ==========================================
# INITIALIZE CLIENTS
# ==========================================

s3_client = boto3.client("s3", region_name=AWS_REGION)

bedrock_config = Config(
    read_timeout=120,
    connect_timeout=10,
    retries={'max_attempts': 2}
)
bedrock_runtime = boto3.client("bedrock-runtime", region_name=AWS_REGION, config=bedrock_config)

# Initialize Pinecone
pc = Pinecone(api_key=PINECONE_API_KEY) if PINECONE_API_KEY else None
evidence_index = None

def _init_pinecone():
    global evidence_index
    try:
        if pc:
            evidence_index = pc.Index(name=EVIDENCE_INDEX_NAME, host=EVIDENCE_INDEX_HOST)
            print(f"✅ Connected to Evidence Tracing Pinecone index")
            return True
    except Exception as e:
        print(f"⚠️ Could not connect to Evidence index: {e}")
    return False

_init_pinecone()

# Flask Blueprint
evidence_bp = Blueprint("evidence_tracing", __name__)

# ==========================================
# HELPER FUNCTIONS
# ==========================================

def load_project(project_id: str) -> Optional[EvidenceProject]:
    """Load project from S3."""
    try:
        key = f"{S3_EVIDENCE_PREFIX}/{project_id}/project.json"
        response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=key)
        data = json.loads(response['Body'].read().decode('utf-8'))
        return EvidenceProject.from_dict(data)
    except Exception as e:
        print(f"Error loading project {project_id}: {e}")
        return None

def save_project(project: EvidenceProject) -> bool:
    """Save project to S3."""
    try:
        project.updated_at = datetime.now().isoformat()
        key = f"{S3_EVIDENCE_PREFIX}/{project.project_id}/project.json"
        s3_client.put_object(
            Bucket=UPLOAD_BUCKET,
            Key=key,
            Body=json.dumps(project.to_dict(), indent=2, default=str),
            ContentType='application/json'
        )
        return True
    except Exception as e:
        print(f"Error saving project: {e}")
        return False

def list_all_projects() -> List[Dict]:
    """List all projects from S3."""
    try:
        response = s3_client.list_objects_v2(
            Bucket=UPLOAD_BUCKET,
            Prefix=f"{S3_EVIDENCE_PREFIX}/",
            Delimiter='/'
        )
        
        projects = []
        for prefix in response.get('CommonPrefixes', []):
            project_id = prefix['Prefix'].split('/')[-2]
            project = load_project(project_id)
            if project:
                projects.append({
                    'project_id': project.project_id,
                    'name': project.name,
                    'description': project.description,
                    'status': project.status,
                    'collection_count': len(project.collections),
                    'narrative_count': len(project.narratives),
                    'created_at': project.created_at,
                    'updated_at': project.updated_at
                })
        
        return sorted(projects, key=lambda x: x.get('updated_at', ''), reverse=True)
    except Exception as e:
        print(f"Error listing projects: {e}")
        return []

def extract_text_from_pdf(file_bytes: bytes) -> tuple:
    """Extract text from PDF bytes."""
    try:
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))
        text_parts = []
        for page in pdf_reader.pages:
            text_parts.append(page.extract_text() or '')
        return ' '.join(text_parts), len(pdf_reader.pages)
    except Exception as e:
        print(f"PDF extraction error: {e}")
        return '', 0

def extract_text_from_docx(file_bytes: bytes) -> str:
    """Extract text from DOCX bytes."""
    try:
        doc = docx.Document(io.BytesIO(file_bytes))
        return '\n'.join([para.text for para in doc.paragraphs])
    except Exception as e:
        print(f"DOCX extraction error: {e}")
        return ''

def generate_document_context(full_text: str, filename: str) -> str:
    """Generate document-level context for contextual retrieval."""
    text_sample = full_text[:8000]
    
    prompt = f"""Analyze this document and provide a brief summary (3-4 sentences) describing:
1. What type of document this is
2. The main topics/themes covered
3. Key organizations or entities mentioned

Document: {filename}
Content:
{text_sample}

Return ONLY the summary, no explanations."""
    
    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 400, "temperature": 0.3}
        )
        return response['output']['message']['content'][0]['text']
    except Exception as e:
        print(f"Error generating document context: {e}")
        return f"Document: {filename}"


def generate_contextual_chunk(chunk_text: str, document_context: str) -> str:
    """Generate contextual version of chunk using AWS Nova Pro."""
    chunk_instruction = f"""<document_context>
{document_context}
</document_context>

Here is a chunk from the document:
<chunk>
{chunk_text[:1200]}
</chunk>

Provide a brief context (2-3 sentences) that situates this chunk within the document. 
Focus on: What section this is from, what topic it addresses, how it relates to the document's main themes.
Return ONLY the context, no explanations."""
    
    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": chunk_instruction}]}],
            inferenceConfig={"maxTokens": 300, "temperature": 0.3}
        )
        context = response['output']['message']['content'][0]['text']
        return f"{context}\n\n{chunk_text}"
    except Exception as e:
        print(f"Error generating contextual chunk: {e}")
        return chunk_text


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks."""
    if not text:
        return []
    
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        start = end - overlap
    
    return chunks

def get_embedding(text: str) -> List[float]:
    """Generate embedding using Titan."""
    try:
        body = json.dumps({
            "inputText": text[:8000],
            "dimensions": 1024,
            "normalize": True
        })
        response = bedrock_runtime.invoke_model(
            modelId=TITAN_EMBED_MODEL,
            contentType='application/json',
            accept='application/json',
            body=body
        )
        return json.loads(response['body'].read())['embedding']
    except Exception as e:
        print(f"Embedding error: {e}")
        return []

def sse_response(generator):
    """Wrap generator in SSE response."""
    def generate():
        try:
            result = None
            for event in generator:
                yield f"data: {json.dumps(event, default=str)}\n\n"
                if event.get('type') == 'complete':
                    result = event
            if result is None:
                yield f"data: {json.dumps({'type': 'complete'})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"
    
    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no'
        }
    )

# ==========================================
# PROJECT MANAGEMENT ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects', methods=['GET'])
@require_auth
def list_projects():
    """List all evidence tracing projects."""
    try:
        projects = list_all_projects()
        return jsonify({'success': True, 'projects': projects})
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects', methods=['POST'])
@require_auth
def create_project():
    """Create a new evidence tracing project."""
    try:
        data = request.json or {}
        
        project = EvidenceProject(
            project_id=generate_project_id(),
            name=data.get('name', 'Untitled Project'),
            description=data.get('description', ''),
            evaluation_questions=data.get('evaluation_questions', [])
        )
        
        if save_project(project):
            return jsonify({
                'success': True,
                'project': project.to_dict()
            }), 201
        else:
            return jsonify({'success': False, 'error': 'Failed to save project'}), 500
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>', methods=['GET'])
@require_auth
def get_project(project_id):
    """Get project details."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        return jsonify({'success': True, 'project': project.to_dict()})
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>', methods=['PUT'])
@require_auth
def update_project(project_id):
    """Update project details."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        if 'name' in data:
            project.name = data['name']
        if 'description' in data:
            project.description = data['description']
        if 'evaluation_questions' in data:
            project.evaluation_questions = data['evaluation_questions']
        if 'status' in data:
            project.status = data['status']
        
        if save_project(project):
            return jsonify({'success': True, 'project': project.to_dict()})
        else:
            return jsonify({'success': False, 'error': 'Failed to save'}), 500
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>', methods=['DELETE'])
@require_auth
def delete_project(project_id):
    """Delete a project and all its data."""
    try:
        # Delete from S3
        prefix = f"{S3_EVIDENCE_PREFIX}/{project_id}/"
        response = s3_client.list_objects_v2(Bucket=UPLOAD_BUCKET, Prefix=prefix)
        
        for obj in response.get('Contents', []):
            s3_client.delete_object(Bucket=UPLOAD_BUCKET, Key=obj['Key'])
        
        # Delete from Pinecone
        if evidence_index:
            try:
                evidence_index.delete(namespace=project_id, delete_all=True)
            except:
                pass
        
        return jsonify({'success': True})
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# COLLECTION MANAGEMENT ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects/<project_id>/collections', methods=['GET'])
@require_auth
def list_collections(project_id):
    """List collections in a project."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        collections = [c.to_dict() for c in project.collections]
        return jsonify({'success': True, 'collections': collections})
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/collections', methods=['POST'])
@require_auth
def create_collection(project_id):
    """Create a new document collection."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        
        col_type_str = data.get('collection_type', 'general').lower()
        col_type_map = {
            'source': CollectionType.SOURCE,
            'fora': CollectionType.FORA,
            'country': CollectionType.COUNTRY,
            'general': CollectionType.GENERAL
        }
        
        collection = DocumentCollection(
            collection_id=generate_collection_id(),
            project_id=project_id,
            name=data.get('name', 'Untitled Collection'),
            collection_type=col_type_map.get(col_type_str, CollectionType.GENERAL),
            category=data.get('category', ''),
            description=data.get('description', '')
        )
        
        project.collections.append(collection)
        
        # Update source/target collection IDs
        if collection.collection_type == CollectionType.SOURCE:
            project.source_collection_id = collection.collection_id
        else:
            if collection.collection_id not in project.target_collection_ids:
                project.target_collection_ids.append(collection.collection_id)
        
        if save_project(project):
            return jsonify({'success': True, 'collection': collection.to_dict()}), 201
        else:
            return jsonify({'success': False, 'error': 'Failed to save'}), 500
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/collections/<collection_id>', methods=['DELETE'])
@require_auth
def delete_collection(project_id, collection_id):
    """Delete a collection."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        project.collections = [c for c in project.collections if c.collection_id != collection_id]
        project.target_collection_ids = [cid for cid in project.target_collection_ids if cid != collection_id]
        
        if project.source_collection_id == collection_id:
            project.source_collection_id = ""
        
        # Delete documents from S3
        prefix = f"{S3_EVIDENCE_PREFIX}/{project_id}/collections/{collection_id}/"
        response = s3_client.list_objects_v2(Bucket=UPLOAD_BUCKET, Prefix=prefix)
        for obj in response.get('Contents', []):
            s3_client.delete_object(Bucket=UPLOAD_BUCKET, Key=obj['Key'])
        
        # Delete from Pinecone
        if evidence_index:
            try:
                namespace = f"{project_id}-{collection_id}"
                evidence_index.delete(namespace=namespace, delete_all=True)
            except:
                pass
        
        save_project(project)
        return jsonify({'success': True})
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# DOCUMENT UPLOAD ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects/<project_id>/collections/<collection_id>/upload', methods=['POST'])
@require_auth
def upload_documents(project_id, collection_id):
    """Upload documents to a collection."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        collection = next(
            (c for c in project.collections if c.collection_id == collection_id),
            None
        )
        if not collection:
            return jsonify({'success': False, 'error': 'Collection not found'}), 404
        
        files = request.files.getlist('files')
        if not files:
            return jsonify({'success': False, 'error': 'No files provided'}), 400
        
        uploaded = []
        for file in files:
            doc_id = str(uuid.uuid4())[:8]
            filename = file.filename
            s3_key = f"{S3_EVIDENCE_PREFIX}/{project_id}/collections/{collection_id}/{doc_id}/{filename}"
            
            # Upload to S3
            file_bytes = file.read()
            s3_client.put_object(
                Bucket=UPLOAD_BUCKET,
                Key=s3_key,
                Body=file_bytes,
                ContentType=file.content_type or 'application/octet-stream'
            )
            
            # Extract text and page count
            page_count = 0
            if filename.lower().endswith('.pdf'):
                _, page_count = extract_text_from_pdf(file_bytes)
            
            doc = TrackedDocument(
                doc_id=doc_id,
                filename=filename,
                s3_key=s3_key,
                content_type=file.content_type or 'application/octet-stream',
                page_count=page_count,
                indexed=False
            )
            
            collection.documents.append(doc)
            uploaded.append(doc.to_dict())
        
        save_project(project)
        
        return jsonify({
            'success': True,
            'uploaded': uploaded,
            'count': len(uploaded)
        })
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/collections/<collection_id>/index', methods=['POST'])
@require_auth
def index_collection(project_id, collection_id):
    """Index documents in a collection using contextual retrieval."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        collection = next(
            (c for c in project.collections if c.collection_id == collection_id),
            None
        )
        if not collection:
            return jsonify({'success': False, 'error': 'Collection not found'}), 404
        
        if not evidence_index:
            return jsonify({'success': False, 'error': 'Pinecone not configured'}), 500
        
        namespace = f"{project_id}-{collection_id}"
        
        def index_generator():
            yield {'type': 'start', 'message': 'Starting contextual indexing...'}
            
            docs_to_index = [d for d in collection.documents if not d.indexed]
            total_chunks = 0
            
            for i, doc in enumerate(docs_to_index):
                yield {
                    'type': 'processing',
                    'document': doc.filename,
                    'doc_id': doc.doc_id,
                    'current': i + 1,
                    'total': len(docs_to_index),
                    'step': 'downloading'
                }
                
                # Download from S3
                try:
                    response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=doc.s3_key)
                    file_bytes = response['Body'].read()
                except Exception as e:
                    yield {'type': 'error', 'document': doc.filename, 'error': str(e)}
                    continue
                
                yield {
                    'type': 'processing',
                    'document': doc.filename,
                    'doc_id': doc.doc_id,
                    'current': i + 1,
                    'total': len(docs_to_index),
                    'step': 'extracting_text'
                }
                
                # Extract text
                if doc.filename.lower().endswith('.pdf'):
                    text, page_count = extract_text_from_pdf(file_bytes)
                    doc.page_count = page_count
                elif doc.filename.lower().endswith('.docx'):
                    text = extract_text_from_docx(file_bytes)
                elif doc.filename.lower().endswith('.txt'):
                    text = file_bytes.decode('utf-8', errors='ignore')
                else:
                    text = file_bytes.decode('utf-8', errors='ignore')
                
                if not text:
                    yield {'type': 'warning', 'document': doc.filename, 'message': 'No text extracted'}
                    continue
                
                yield {
                    'type': 'processing',
                    'document': doc.filename,
                    'doc_id': doc.doc_id,
                    'current': i + 1,
                    'total': len(docs_to_index),
                    'step': 'generating_context'
                }
                
                # Generate document context for contextual retrieval
                doc_context = generate_document_context(text, doc.filename)
                
                yield {
                    'type': 'processing',
                    'document': doc.filename,
                    'doc_id': doc.doc_id,
                    'current': i + 1,
                    'total': len(docs_to_index),
                    'step': 'chunking'
                }
                
                # Chunk text
                chunks = chunk_text(text)
                vectors = []
                
                for j, chunk in enumerate(chunks):
                    yield {
                        'type': 'chunk_progress',
                        'document': doc.filename,
                        'chunk_current': j + 1,
                        'chunk_total': len(chunks),
                        'step': 'embedding'
                    }
                    
                    # Generate contextual chunk
                    contextual_text = generate_contextual_chunk(chunk, doc_context)
                    
                    # Generate embedding from contextual text
                    embedding = get_embedding(contextual_text)
                    if embedding:
                        vectors.append({
                            'id': f"{doc.doc_id}-chunk-{j}",
                            'values': embedding,
                            'metadata': {
                                'doc_id': doc.doc_id,
                                'filename': doc.filename,
                                'collection_id': collection_id,
                                'project_id': project_id,
                                'chunk_index': j,
                                'text': chunk[:1000],
                                'contextual_text': contextual_text[:2000],
                                'doc_context': doc_context[:500]
                            }
                        })
                
                yield {
                    'type': 'processing',
                    'document': doc.filename,
                    'doc_id': doc.doc_id,
                    'current': i + 1,
                    'total': len(docs_to_index),
                    'step': 'uploading_to_index'
                }
                
                # Upsert to Pinecone
                if vectors:
                    batch_size = 100
                    for k in range(0, len(vectors), batch_size):
                        batch = vectors[k:k+batch_size]
                        evidence_index.upsert(vectors=batch, namespace=namespace)
                
                doc.indexed = True
                doc.chunk_count = len(chunks)
                total_chunks += len(chunks)
                
                yield {
                    'type': 'indexed',
                    'document': doc.filename,
                    'doc_id': doc.doc_id,
                    'chunks': len(chunks)
                }
            
            save_project(project)
            
            yield {
                'type': 'complete',
                'documents_indexed': len(docs_to_index),
                'total_chunks': total_chunks
            }
        
        return sse_response(index_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500


@evidence_bp.route('/api/evidence/projects/<project_id>/collections/<collection_id>/documents/<doc_id>', methods=['DELETE'])
@require_auth
def delete_document(project_id, collection_id, doc_id):
    """Delete a document and its chunks from the index."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        collection = next(
            (c for c in project.collections if c.collection_id == collection_id),
            None
        )
        if not collection:
            return jsonify({'success': False, 'error': 'Collection not found'}), 404
        
        doc = next((d for d in collection.documents if d.doc_id == doc_id), None)
        if not doc:
            return jsonify({'success': False, 'error': 'Document not found'}), 404
        
        # Delete from Pinecone if indexed
        if doc.indexed and evidence_index:
            namespace = f"{project_id}-{collection_id}"
            try:
                # Delete all chunks for this document
                # First, find all vector IDs for this document
                chunk_ids = [f"{doc_id}-chunk-{i}" for i in range(doc.chunk_count or 100)]
                
                # Delete in batches
                batch_size = 100
                for i in range(0, len(chunk_ids), batch_size):
                    batch = chunk_ids[i:i+batch_size]
                    evidence_index.delete(ids=batch, namespace=namespace)
                
                print(f"Deleted {doc.chunk_count or 0} chunks for document {doc_id} from namespace {namespace}")
            except Exception as e:
                print(f"Error deleting from Pinecone: {e}")
        
        # Delete from S3
        try:
            s3_client.delete_object(Bucket=UPLOAD_BUCKET, Key=doc.s3_key)
            print(f"Deleted file from S3: {doc.s3_key}")
        except Exception as e:
            print(f"Error deleting from S3: {e}")
        
        # Remove from collection
        collection.documents = [d for d in collection.documents if d.doc_id != doc_id]
        
        # Save project
        save_project(project)
        
        return jsonify({
            'success': True,
            'message': f'Document {doc.filename} deleted',
            'chunks_deleted': doc.chunk_count or 0
        })
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# NARRATIVE EXTRACTION ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects/<project_id>/extract-narratives', methods=['POST'])
@require_auth
def extract_narratives(project_id):
    """Extract narratives from source documents."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        # Find source collection
        source_collection = next(
            (c for c in project.collections if c.collection_id == project.source_collection_id),
            None
        )
        
        if not source_collection:
            # Try to find any collection marked as source
            source_collection = next(
                (c for c in project.collections if c.collection_type == CollectionType.SOURCE),
                None
            )
        
        if not source_collection or not source_collection.documents:
            return jsonify({'success': False, 'error': 'No source documents found'}), 400
        
        data = request.json or {}
        context = data.get('context', '')
        max_narratives = data.get('max_narratives', 20)
        
        def extraction_generator():
            # Load document texts
            documents = []
            for doc in source_collection.documents:
                try:
                    response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=doc.s3_key)
                    file_bytes = response['Body'].read()
                    
                    if doc.filename.lower().endswith('.pdf'):
                        text, _ = extract_text_from_pdf(file_bytes)
                    elif doc.filename.lower().endswith('.docx'):
                        text = extract_text_from_docx(file_bytes)
                    else:
                        text = file_bytes.decode('utf-8', errors='ignore')
                    
                    documents.append({
                        'doc_id': doc.doc_id,
                        'filename': doc.filename,
                        'text': text
                    })
                except Exception as e:
                    yield {'type': 'error', 'document': doc.filename, 'error': str(e)}
            
            # Run extraction
            extractor = NarrativeExtractor(bedrock_runtime, evidence_index)
            
            narratives = []
            for event in extractor.extract_narratives(
                documents=documents,
                context=context,
                max_narratives=max_narratives,
                project_description=project.description
            ):
                yield event
                if event.get('type') == 'complete':
                    narratives = event.get('narratives', [])
            
            # Save narratives to project
            project.narratives = [
                Narrative.from_dict(n) if isinstance(n, dict) else n
                for n in narratives
            ]
            save_project(project)
        
        return sse_response(extraction_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/narratives', methods=['GET'])
@require_auth
def get_narratives(project_id):
    """Get extracted narratives."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        narratives = [n.to_dict() for n in project.narratives]
        return jsonify({'success': True, 'narratives': narratives})
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# TRACE EXECUTION ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects/<project_id>/trace', methods=['POST'])
@require_auth
def run_trace(project_id):
    """Trace narratives across target collections."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        if not project.narratives:
            return jsonify({'success': False, 'error': 'No narratives to trace'}), 400
        
        if not evidence_index:
            return jsonify({'success': False, 'error': 'Pinecone not configured'}), 500
        
        data = request.json or {}
        verify_with_llm = data.get('verify_with_llm', True)
        
        # Build target namespace list
        target_namespaces = []
        for col in project.collections:
            if col.collection_type != CollectionType.SOURCE:
                target_namespaces.append({
                    'namespace': f"{project_id}-{col.collection_id}",
                    'collection_id': col.collection_id,
                    'collection_name': col.name
                })
        
        if not target_namespaces:
            return jsonify({'success': False, 'error': 'No target collections'}), 400
        
        def trace_generator():
            engine = TraceEngine(bedrock_runtime, evidence_index)
            
            all_traces = []
            trace_matrix = {}
            
            for event in engine.trace_all_narratives(
                narratives=project.narratives,
                target_namespaces=target_namespaces,
                verify_with_llm=verify_with_llm
            ):
                yield event
                if event.get('type') == 'complete':
                    all_traces = event.get('traces', [])
                    trace_matrix = event.get('trace_matrix', {})
            
            # Update narratives with traces
            traces_by_narrative = {}
            for trace in all_traces:
                trace_dict = trace if isinstance(trace, dict) else trace.to_dict()
                nar_id = trace_dict.get('narrative_id')
                if nar_id not in traces_by_narrative:
                    traces_by_narrative[nar_id] = []
                traces_by_narrative[nar_id].append(
                    NarrativeTrace.from_dict(trace_dict) if isinstance(trace_dict, dict) else trace_dict
                )
            
            for narrative in project.narratives:
                narrative.traces = traces_by_narrative.get(narrative.narrative_id, [])
            
            save_project(project)
        
        return sse_response(trace_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/trace-results', methods=['GET'])
@require_auth
def get_trace_results(project_id):
    """Get trace results."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        # Collect all traces from narratives
        all_traces = []
        for narrative in project.narratives:
            for trace in narrative.traces:
                trace_dict = trace.to_dict() if hasattr(trace, 'to_dict') else trace
                trace_dict['narrative_text'] = narrative.text[:100]
                all_traces.append(trace_dict)
        
        return jsonify({
            'success': True,
            'traces': all_traces,
            'count': len(all_traces)
        })
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# LANDSCAPE ANALYSIS ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects/<project_id>/actors', methods=['POST'])
@require_auth
def analyze_actors(project_id):
    """Extract and map actors from documents."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        context = data.get('context', '')
        
        # Collect all documents
        documents = []
        for col in project.collections:
            for doc in col.documents:
                try:
                    response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=doc.s3_key)
                    file_bytes = response['Body'].read()
                    
                    if doc.filename.lower().endswith('.pdf'):
                        text, _ = extract_text_from_pdf(file_bytes)
                    elif doc.filename.lower().endswith('.docx'):
                        text = extract_text_from_docx(file_bytes)
                    else:
                        text = file_bytes.decode('utf-8', errors='ignore')
                    
                    documents.append({
                        'doc_id': doc.doc_id,
                        'filename': doc.filename,
                        'collection_id': col.collection_id,
                        'text': text
                    })
                except:
                    pass
        
        def actor_generator():
            mapper = ActorMapper(bedrock_runtime)
            
            result = None
            for event in mapper.extract_actors(documents, context):
                yield event
                if event.get('type') == 'complete':
                    result = event
            
            if result:
                actors = result.get('actors', [])
                project.actors = [
                    Actor.from_dict(a) if isinstance(a, dict) else a
                    for a in actors
                ]
                save_project(project)
        
        return sse_response(actor_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/patterns', methods=['POST'])
@require_auth
def detect_patterns(project_id):
    """Detect patterns across documents."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        context = data.get('context', '')
        
        # Collect documents with collection info
        documents = []
        collections = [c.to_dict() for c in project.collections]
        
        for col in project.collections:
            for doc in col.documents:
                try:
                    response = s3_client.get_object(Bucket=UPLOAD_BUCKET, Key=doc.s3_key)
                    file_bytes = response['Body'].read()
                    
                    if doc.filename.lower().endswith('.pdf'):
                        text, _ = extract_text_from_pdf(file_bytes)
                    elif doc.filename.lower().endswith('.docx'):
                        text = extract_text_from_docx(file_bytes)
                    else:
                        text = file_bytes.decode('utf-8', errors='ignore')
                    
                    documents.append({
                        'doc_id': doc.doc_id,
                        'filename': doc.filename,
                        'collection_id': col.collection_id,
                        'text': text
                    })
                except:
                    pass
        
        def pattern_generator():
            detector = PatternDetector(bedrock_runtime)
            
            result = None
            for event in detector.detect_patterns(
                documents=documents,
                collections=collections,
                evaluation_questions=project.evaluation_questions,
                context=context
            ):
                yield event
                if event.get('type') == 'complete':
                    result = event
            
            if result:
                patterns = result.get('patterns', [])
                project.patterns = [
                    Pattern.from_dict(p) if isinstance(p, dict) else p
                    for p in patterns
                ]
                save_project(project)
        
        return sse_response(pattern_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/gaps', methods=['POST'])
@require_auth
def analyze_gaps(project_id):
    """Identify gaps based on evaluation questions."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        context = data.get('context', '')
        
        # Collect all traces
        all_traces = []
        for narrative in project.narratives:
            all_traces.extend(narrative.traces)
        
        # Get documents
        documents = []
        for col in project.collections:
            for doc in col.documents:
                documents.append({
                    'doc_id': doc.doc_id,
                    'filename': doc.filename,
                    'collection_id': col.collection_id
                })
        
        collections = [c.to_dict() for c in project.collections]
        
        def gap_generator():
            analyzer = GapAnalyzer(bedrock_runtime)
            
            result = None
            for event in analyzer.analyze_gaps(
                documents=documents,
                narratives=project.narratives,
                traces=all_traces,
                patterns=project.patterns,
                evaluation_questions=project.evaluation_questions,
                collections=collections,
                context=context
            ):
                yield event
                if event.get('type') == 'complete':
                    result = event
            
            if result:
                gaps = result.get('gaps', [])
                project.gaps = [
                    Gap.from_dict(g) if isinstance(g, dict) else g
                    for g in gaps
                ]
                save_project(project)
        
        return sse_response(gap_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

@evidence_bp.route('/api/evidence/projects/<project_id>/comparison', methods=['POST'])
@require_auth
def generate_comparison(project_id):
    """Generate fora comparison table."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        context = data.get('context', '')
        
        # Get documents with text
        documents = []
        for col in project.collections:
            for doc in col.documents:
                documents.append({
                    'doc_id': doc.doc_id,
                    'filename': doc.filename,
                    'collection_id': col.collection_id
                })
        
        collections = [c.to_dict() for c in project.collections]
        
        # Collect traces
        all_traces = []
        for narrative in project.narratives:
            all_traces.extend(narrative.traces)
        
        def comparison_generator():
            generator = ComparisonGenerator(bedrock_runtime)
            
            for event in generator.generate_fora_comparison(
                collections=collections,
                documents=documents,
                narratives=project.narratives,
                traces=all_traces,
                patterns=project.patterns,
                context=context
            ):
                yield event
        
        return sse_response(comparison_generator())
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# EXPORT ENDPOINTS
# ==========================================

@evidence_bp.route('/api/evidence/projects/<project_id>/export', methods=['POST'])
@require_auth
def export_project(project_id):
    """Export project data."""
    try:
        project = load_project(project_id)
        if not project:
            return jsonify({'success': False, 'error': 'Project not found'}), 404
        
        data = request.json or {}
        format_type = data.get('format', 'json')
        export_type = data.get('export_type', 'all')
        
        handler = ExportHandler()
        
        if export_type == 'report':
            # Generate markdown report
            report = handler.generate_summary_report(project)
            return jsonify({
                'success': True,
                'content': report,
                'filename': f"{project.name.replace(' ', '_')}_report.md",
                'content_type': 'text/markdown'
            })
        
        elif export_type == 'traces':
            # Export traces
            all_traces = []
            for narrative in project.narratives:
                all_traces.extend(narrative.traces)
            
            if format_type == 'csv':
                content = handler.export_traces_csv(all_traces)
                return jsonify({
                    'success': True,
                    'content': content,
                    'filename': 'traces.csv',
                    'content_type': 'text/csv'
                })
            else:
                return jsonify({
                    'success': True,
                    'traces': [t.to_dict() for t in all_traces]
                })
        
        elif export_type == 'narratives':
            if format_type == 'csv':
                content = handler.export_narratives_csv(project.narratives)
                return jsonify({
                    'success': True,
                    'content': content,
                    'filename': 'narratives.csv',
                    'content_type': 'text/csv'
                })
            else:
                return jsonify({
                    'success': True,
                    'narratives': [n.to_dict() for n in project.narratives]
                })
        
        else:
            # Export all
            if format_type == 'csv':
                exports = handler.export_all(project, format='csv')
                return jsonify({
                    'success': True,
                    'exports': exports
                })
            else:
                content = handler.export_project_json(project)
                return jsonify({
                    'success': True,
                    'content': content,
                    'filename': f"{project.name.replace(' ', '_')}.json",
                    'content_type': 'application/json'
                })
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': 'Internal server error'}), 500

# ==========================================
# HEALTH CHECK
# ==========================================

@evidence_bp.route('/api/evidence/health', methods=['GET'])
def health_check():
    """Health check endpoint."""
    return jsonify({
        'success': True,
        'status': 'healthy',
        'service': 'Evidence Tracing API',
        'pinecone_connected': evidence_index is not None,
        's3_bucket': UPLOAD_BUCKET
    })

# ==========================================
# REGISTER ROUTES
# ==========================================

def register_evidence_routes(app):
    """Register evidence tracing routes with Flask app."""
    app.register_blueprint(evidence_bp)
    print("✅ Evidence Tracing API routes registered")

