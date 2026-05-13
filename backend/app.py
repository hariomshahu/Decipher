#!/usr/bin/env python3
"""
Decipher API - Main Flask Application

Main entry point for all Decipher APIs:
- Chat API: RAG-powered chat with document upload
- Decfinder API: Document discovery and search
- MEL Agent API: MEL plan generation
- Stats API: Metadata statistics
"""

from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import os
import json
import boto3
from dotenv import load_dotenv

load_dotenv()

_DEFAULT_ORIGINS = "https://d1hwm54siqkb6u.cloudfront.net,http://localhost:3000,http://localhost:5173"
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", _DEFAULT_ORIGINS).split(",")
    if o.strip()
]

app = Flask(__name__,
            template_folder='templates',
            static_folder='static')
CORS(app, resources={
    r"/api/*": {
        "origins": ALLOWED_ORIGINS,
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "supports_credentials": True,
    }
})

# Import and register chat routes
try:
    from chat_api import register_chat_routes
    register_chat_routes(app)
    CHAT_ENABLED = True
except ImportError as e:
    print(f"Warning: Chat API not available: {e}")
    CHAT_ENABLED = False

# Decfinder is now served exclusively by the FastAPI router at
# `app.routers.decfinder` (imported from `app.main`). The legacy Flask
# implementation has been removed along with its Flask dependency, so
# this Flask runner no longer exposes /api/decfinder/* routes — run the
# FastAPI app (`uvicorn app.main:app`) for the production stack.
DECFINDER_ENABLED = False

# Import and register MEL Agent routes
try:
    from mel_agent_api import register_mel_agent_routes
    register_mel_agent_routes(app)
    MEL_AGENT_ENABLED = True
except ImportError as e:
    print(f"Warning: MEL Agent API not available: {e}")
    MEL_AGENT_ENABLED = False

# Import and register FAR Compliance Agent routes (v1)
try:
    from far_agent_api import register_far_routes
    register_far_routes(app)
    FAR_AGENT_ENABLED = True
except ImportError as e:
    print(f"Warning: FAR Agent API v1 not available: {e}")
    FAR_AGENT_ENABLED = False

# Import and register FAR Compliance Agent v2 routes (hybrid)
FAR_V2_ENABLED = False
try:
    from far_v2.agent import register_far_v2_routes
    register_far_v2_routes(app, s3_bucket=os.getenv('S3_BUCKET', 'usaid-processed-files'))
    FAR_V2_ENABLED = True
    print("✅ FAR v2 Hybrid Agent enabled")
except Exception as e:
    print(f"Warning: FAR Agent v2 not available: {e}")

# Import and register Folder Search routes
PROPOSAL_NAVIGATOR_ENABLED = False
try:
    from proposal_navigator_api import register_proposal_navigator_routes
    register_proposal_navigator_routes(app)
    PROPOSAL_NAVIGATOR_ENABLED = True
    print("✅ Folder Search API enabled")
except Exception as e:
    print(f"Warning: Folder Search API not available: {e}")

# Import and register Document Analysis routes
DOCUMENT_ANALYSIS_ENABLED = False
try:
    from document_analysis_api import register_document_analysis_routes
    register_document_analysis_routes(app)
    DOCUMENT_ANALYSIS_ENABLED = True
    print("✅ Document Analysis API enabled")
except Exception as e:
    print(f"Warning: Document Analysis API not available: {e}")

# Import and register Evidence Tracing routes
EVIDENCE_TRACING_ENABLED = False
try:
    from evidence_tracing import register_evidence_routes
    register_evidence_routes(app)
    EVIDENCE_TRACING_ENABLED = True
    print("✅ Evidence Tracing API enabled")
except Exception as e:
    print(f"Warning: Evidence Tracing API not available: {e}")

# Import and register Conversation History routes
CONVERSATIONS_ENABLED = False
try:
    from conversation_api import register_conversation_routes
    register_conversation_routes(app)
    CONVERSATIONS_ENABLED = True
    print("✅ Conversation History API enabled")
except Exception as e:
    print(f"Warning: Conversation History API not available: {e}")

# Initialize S3 client
s3_client = boto3.client('s3', region_name=os.getenv('AWS_REGION', 'eu-north-1'))
S3_BUCKET = os.getenv('S3_BUCKET')


@app.route('/')
def index():
    """API root - returns available endpoints"""
    return jsonify({
        'service': 'Decipher API',
        'version': '1.0.0',
        'endpoints': {
            'chat': '/api/chat/*' if CHAT_ENABLED else 'disabled',
            'decfinder': '/api/decfinder/*' if DECFINDER_ENABLED else 'disabled',
            'mel_agent': '/api/mel/*' if MEL_AGENT_ENABLED else 'disabled',
            'far_agent': '/api/far/*' if FAR_AGENT_ENABLED else 'disabled',
            'stats': '/api/stats',
            'health': '/api/health'
        }
    })


@app.route('/mel')
def mel_agent_ui():
    """Serve the MEL Agent UI"""
    return render_template('mel_agent.html')


@app.route('/api/stats', methods=['GET'])
def get_metadata_stats():
    """Get metadata statistics from S3"""
    try:
        S3_STATS_KEY = 'metadata/stats/aggregated_stats.json'
        
        try:
            response = s3_client.get_object(Bucket=S3_BUCKET, Key=S3_STATS_KEY)
            stats = json.loads(response['Body'].read().decode('utf-8'))
            return jsonify({'success': True, 'stats': stats})
        except s3_client.exceptions.NoSuchKey:
            return jsonify({
                'success': False,
                'error': 'Statistics not found. Please run process_metadata_stats.py first.'
            }), 404
    except Exception as e:
        print(f"Error fetching stats: {e}")
        return jsonify({'success': False, 'error': 'Internal server error'}), 500


@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        'success': True,
        'status': 'healthy',
        'service': 'Decipher API',
        'modules': {
            'chat': CHAT_ENABLED,
            'conversations': CONVERSATIONS_ENABLED,
            'decfinder': DECFINDER_ENABLED,
            'mel_agent': MEL_AGENT_ENABLED,
            'far_agent': FAR_AGENT_ENABLED,
            'proposal_navigator': PROPOSAL_NAVIGATOR_ENABLED,
            'document_analysis': DOCUMENT_ANALYSIS_ENABLED,
            'evidence_tracing': EVIDENCE_TRACING_ENABLED
        }
    })


if __name__ == '__main__':
    # Create directories if they don't exist
    os.makedirs('templates', exist_ok=True)
    os.makedirs('static', exist_ok=True)

    print("="*80)
    print("🚀 Starting Decipher API Server")
    print("="*80)

    if CHAT_ENABLED:
        print("\n📝 Chat Endpoints:")
        print("  - POST /api/chat/stream      Stream chat responses (SSE)")
        print("  - POST /api/chat/upload      Upload files for chat context")
        print("  - GET  /api/chat/health      Chat health check")

    if DECFINDER_ENABLED:
        print("\n🔍 Decfinder Endpoints:")
        print("  - GET  /api/decfinder/documents  List documents")
        print("  - POST /api/decfinder/search     Search documents")
        print("  - GET  /api/decfinder/filters    Get filter options")

    if MEL_AGENT_ENABLED:
        print("\n📊 MEL Agent Endpoints:")
        print("  - POST /api/mel/generate/stream  Generate MEL plan with streaming")
        print("  - POST /api/mel/generate         Generate MEL plan")
        print("  - GET  /api/mel/health           MEL Agent health check")

    if FAR_AGENT_ENABLED:
        print("\n📜 FAR Compliance Agent Endpoints:")
        print("  - POST /api/far/chat/stream      Chat with FAR expert (SSE)")
        print("  - POST /api/far/analyze          Analyze contract document")
        print("  - POST /api/far/checklist        Generate compliance checklist")
        print("  - POST /api/far/allowability     Check cost allowability")
        print("  - POST /api/far/upload           Upload document")
        print("  - GET  /api/far/health           FAR Agent health check")

    if PROPOSAL_NAVIGATOR_ENABLED:
        print("\n📁 Folder Search Endpoints:")
        print("  - GET  /api/proposals/folders     List folders and files in i4di-proposals")
        print("  - POST /api/proposals/query-missing  Find documents missing specific information")
        print("  - GET  /api/proposals/health      Folder Search health check")

    if DOCUMENT_ANALYSIS_ENABLED:
        print("\n📊 Document Analysis Endpoints (Project-Based):")
        print("  - GET    /api/analysis/projects                    List all projects")
        print("  - POST   /api/analysis/projects                    Create new project")
        print("  - GET    /api/analysis/projects/<id>               Get project details")
        print("  - PUT    /api/analysis/projects/<id>               Update project")
        print("  - DELETE /api/analysis/projects/<id>               Delete project and all data")
        print("  - POST   /api/analysis/projects/<id>/upload        Upload documents to project")
        print("  - POST   /api/analysis/projects/<id>/index         Index documents (SSE streaming)")
        print("  - POST   /api/analysis/projects/<id>/query         Run analysis query (SSE streaming)")
        print("  - DELETE /api/analysis/projects/<id>/documents/<doc_id>  Delete document")
        print("  - POST   /api/analysis/export                      Export results as CSV/JSON")
        print("  - GET    /api/analysis/health                      Health check")

    if EVIDENCE_TRACING_ENABLED:
        print("\n🔍 Evidence Tracing Endpoints:")
        print("  - GET/POST /api/evidence/projects                  List/Create projects")
        print("  - GET/PUT/DELETE /api/evidence/projects/<id>       Project management")
        print("  - POST   /api/evidence/projects/<id>/collections   Create collection")
        print("  - POST   /api/evidence/projects/<id>/collections/<col>/upload   Upload docs")
        print("  - POST   /api/evidence/projects/<id>/collections/<col>/index    Index docs")
        print("  - POST   /api/evidence/projects/<id>/extract-narratives  Extract narratives")
        print("  - POST   /api/evidence/projects/<id>/trace         Trace narratives")
        print("  - POST   /api/evidence/projects/<id>/actors        Map actors")
        print("  - POST   /api/evidence/projects/<id>/patterns      Detect patterns")
        print("  - POST   /api/evidence/projects/<id>/gaps          Analyze gaps")
        print("  - POST   /api/evidence/projects/<id>/comparison    Generate comparison")
        print("  - POST   /api/evidence/projects/<id>/export        Export data")
        print("  - GET    /api/evidence/health                      Health check")

    if CONVERSATIONS_ENABLED:
        print("\n💬 Conversation History Endpoints:")
        print("  - GET    /api/conversations              List conversations")
        print("  - POST   /api/conversations              Create conversation")
        print("  - GET    /api/conversations/<id>          Get conversation with messages")
        print("  - PUT    /api/conversations/<id>          Rename conversation")
        print("  - DELETE /api/conversations/<id>          Delete conversation")
        print("  - POST   /api/conversations/<id>/messages Append messages")

    print("\n📈 Other Endpoints:")
    print("  - GET  /api/stats            Metadata statistics")
    print("  - GET  /api/health           Health check")
    print("  - GET  /                     API info")

    print("\n" + "="*80)
    print("Server running at: http://0.0.0.0:5000")
    print("="*80 + "\n")

    app.run(
        host='0.0.0.0',
        port=5000,
        debug=os.getenv('FLASK_DEBUG', 'false').lower() == 'true',
    )

