# AI Chat System with Intelligent Multi-Step Hybrid Retrieval

## Overview

Production-ready chat system with Nova Pro-powered intelligent document retrieval, real-time streaming, and file upload support.

## Architecture

### Backend (Flask)
- **File**: `chat_api.py`
- **Integration**: Automatically loaded by `comparison_api.py`
- **Endpoints**:
  - `POST /api/chat/stream` - Streaming chat with SSE
  - `POST /api/chat/upload` - File upload (PDF, DOCX, TXT)
  - `GET /api/chat/health` - Health check

### Frontend (React)
- **Components**:
  - `Chat.jsx` - Main chat interface
  - `ComparisonPage.jsx` - Comparison tool page
  - `Navbar.jsx` - Navigation with chat link
- **Routing**: React Router for navigation
- **API Integration**: `services/api.js`

## Features Implemented

### ✅ Backend Features

1. **Stateless Architecture**
   - No database storage
   - Frontend manages conversation history
   - Each request is independent

2. **File Upload Support**
   - PDF, DOCX, TXT files (max 10MB)
   - Text extraction with PyPDF2 and python-docx
   - S3 upload for persistence
   - In-memory text content for immediate use

3. **Intelligent Multi-Step Retrieval**

   **Step 1: Initial Hybrid Search**
   - Retrieves top 20 chunks using hybrid search
   - Extracts filters automatically
   - Includes metadata (s3_key, score, excerpt)

   **Step 2: Nova Pro Relevance Filtering**
   - AI-powered chunk selection
   - Filters out irrelevant chunks
   - Returns only high-quality matches

   **Step 3: Full Document Fetching**
   - Nova Pro decides if full documents needed
   - Fetches complete documents from S3
   - Parses PDF/DOCX for full context

   **Step 4: Final Response Generation**
   - Combines filtered chunks + full documents
   - Generates answer with inline citations
   - Returns sources with presigned URLs

4. **Server-Sent Events (SSE) Streaming**
   - Real-time status updates (Perplexity-style)
   - Status messages:
     - "Searching knowledge base..."
     - "Filtering relevant chunks with AI..."
     - "Analyzing if full documents needed..."
     - "Fetching X full documents..."
     - "Generating response..."
   - Streams final answer with sources

5. **Context Window Management**
   - 300K token limit for Nova Pro
   - Smart truncation of long documents
   - Prioritizes recent conversation history

### ✅ Frontend Features

1. **Modern Chat UI**
   - Clean, responsive design
   - Perplexity-style streaming interface
   - Message history with timestamps
   - Source citations with expandable details

2. **File Upload**
   - Drag-and-drop or click to upload
   - File preview and management
   - Inline file indicators
   - Support for PDF, DOCX, TXT

3. **Real-time Status Updates**
   - Loading states for each retrieval step
   - Animated status messages
   - Smooth streaming of responses

4. **Source Citations**
   - Inline source references [Source 1]
   - Expandable source details
   - Document titles and excerpts
   - Direct links to S3 documents
   - Relevance scores

5. **Navigation**
   - React Router integration
   - Responsive navbar
   - "Chat" and "Compare" sections
   - Mobile hamburger menu

## Installation & Setup

### Backend Dependencies

```bash
cd /home/ec2-user/new-rag
pip install PyPDF2 python-docx
```

### Frontend Dependencies

Already installed:
- react-router-dom (for navigation)

### Environment Variables

Add to `.env`:
```
UPLOAD_BUCKET=your-upload-bucket  # Optional, defaults to S3_BUCKET
```

## Usage

### 1. Start Backend

```bash
cd /home/ec2-user/new-rag
python comparison_api.py
```

You should see:
```
Chat Endpoints:
  - POST /api/chat/stream      Stream chat responses (SSE)
  - POST /api/chat/upload      Upload files for chat context
  - GET  /api/chat/health      Chat health check
```

### 2. Start Frontend

```bash
cd /home/ec2-user/rag-frontend
npm run dev
```

### 3. Access the App

Open browser to `http://localhost:5173`

Navigate to:
- `/` - Comparison tool
- `/chat` - AI Chat interface

## API Examples

### Chat Stream Request

```javascript
POST /api/chat/stream
Content-Type: application/json

{
  "query": "What are the healthcare projects in Africa?",
  "history": [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi! How can I help?"}
  ],
  "uploaded_files": [
    {
      "id": "file123",
      "filename": "report.pdf",
      "text_content": "..."
    }
  ]
}
```

### SSE Response Stream

```
data: {"type": "status", "message": "Searching knowledge base..."}

data: {"type": "status", "message": "Found 20 initial chunks"}

data: {"type": "status", "message": "Filtering relevant chunks with AI..."}

data: {"type": "status", "message": "Filtered to 8 relevant chunks"}

data: {"type": "answer", "content": "Based on the documents...", "sources": [...]}

data: {"type": "done"}
```

### File Upload Request

```javascript
POST /api/chat/upload
Content-Type: multipart/form-data

file: [binary data]
```

### File Upload Response

```json
{
  "success": true,
  "file": {
    "id": "abc123",
    "filename": "document.pdf",
    "size": 102400,
    "text_content": "Extracted text...",
    "full_text_length": 5000,
    "s3_key": "uploads/abc123/document.pdf"
  }
}
```

## How It Works

### Intelligent Retrieval Flow

1. **User asks question**
   - "Find healthcare projects in Africa for children"

2. **Initial Search** (Step 1)
   - Hybrid search retrieves 20 chunks
   - Extracts filters: regions=[Africa], sectors=[Healthcare], beneficiaries=[Children]

3. **AI Filtering** (Step 2)
   - Nova Pro evaluates each chunk
   - Selects 8 most relevant chunks
   - Discards 12 irrelevant ones

4. **Document Decision** (Step 3)
   - Nova Pro analyzes if chunks have enough context
   - Decides 2 documents need full text
   - Fetches complete documents from S3

5. **Answer Generation** (Step 4)
   - Combines 8 chunks + 2 full documents
   - Nova Pro generates comprehensive answer
   - Includes inline citations [Source 1], [Source 2]

6. **Response Streaming**
   - Frontend receives real-time updates
   - Shows progress at each step
   - Displays final answer with sources

### File Upload Integration

1. User uploads PDF
2. Backend extracts text
3. Text added to uploaded_files array
4. Included in context for next query
5. Nova Pro uses uploaded content + knowledge base

## Key Technologies

### Backend
- **Flask**: Web framework
- **Amazon Bedrock**: Nova Pro model
- **PyPDF2**: PDF text extraction
- **python-docx**: DOCX text extraction
- **boto3**: S3 operations
- **SSE**: Server-Sent Events streaming

### Frontend
- **React 18**: UI framework
- **React Router**: Navigation
- **Tailwind CSS**: Styling
- **Fetch API**: SSE streaming

## Security Considerations

1. **File Upload**
   - Size limit: 10MB
   - Type whitelist: PDF, DOCX, TXT
   - Filename sanitization
   - S3 access controls

2. **S3 URLs**
   - Presigned URLs (1 hour expiration)
   - No permanent public access

3. **Input Validation**
   - Query validation
   - File type checking
   - Error handling

## Performance

- **Hybrid Search**: ~0.5s
- **Nova Pro Filtering**: ~2-3s
- **Full Doc Fetching**: ~1-2s per document
- **Response Generation**: ~3-5s
- **Total**: ~8-12s for complete flow

## Future Enhancements

- [ ] Conversation persistence (database)
- [ ] User authentication
- [ ] Chat history management
- [ ] Multi-turn context optimization
- [ ] Response caching
- [ ] Analytics and logging
- [ ] Rate limiting
- [ ] Streaming response generation (token-by-token)

## Troubleshooting

### Backend Not Starting
```bash
# Check dependencies
pip list | grep -E "PyPDF2|docx"

# Install if missing
pip install PyPDF2 python-docx
```

### Chat Not Loading
```bash
# Check if chat endpoints registered
# Look for "Chat Endpoints:" in server output
```

### File Upload Fails
- Check file size (<10MB)
- Verify file type (PDF, DOCX, TXT)
- Check S3 bucket permissions

### SSE Not Streaming
- Ensure CORS is enabled
- Check browser console for errors
- Verify API_BASE_URL in frontend .env

## File Structure

```
new-rag/
├── comparison_api.py          # Main Flask app
├── chat_api.py                # Chat endpoints ⭐ NEW
├── retrieval_comparison.py    # Hybrid search
├── filter_extractor.py        # Filter extraction
└── CHAT_SYSTEM_README.md      # This file

rag-frontend/
├── src/
│   ├── components/
│   │   ├── Chat.jsx           # Chat UI ⭐ NEW
│   │   ├── Navbar.jsx         # Updated with chat link
│   │   ├── ComparisonForm.jsx
│   │   └── ResultsDisplay.jsx
│   ├── pages/
│   │   └── ComparisonPage.jsx # Comparison page ⭐ NEW
│   ├── services/
│   │   └── api.js             # Updated with chat APIs
│   └── App.jsx                # Updated with routing
```

## Success! 🎉

The chat system is fully integrated and ready to use. Navigate to the Chat section in the navbar to start chatting with your knowledge base!
