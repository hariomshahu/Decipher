# UI Architecture & Backend Connections

## Overview
The system has **two UI implementations**:
1. **React Frontend** (`rag-frontend/`) - Modern SPA with React Router
2. **Flask Template** (`new-rag/templates/comparison.html`) - Server-rendered HTML page

Both connect to the same Flask backend (`comparison_api.py` + `chat_api.py`).

---

## React Frontend (`rag-frontend/`)

### Entry Point
**`src/main.jsx`**
- Initializes React app
- Renders `<App />` component
- **Backend**: None (pure frontend)

---

### Main App Component
**`src/App.jsx`**
- **Purpose**: Main router and layout wrapper
- **Features**:
  - React Router setup (`/` and `/chat` routes)
  - Navigation bar
  - Page layout with gradient background
- **Routes**:
  - `/` → `ComparisonPage` component
  - `/chat` → `Chat` component
- **Backend**: None (routing only)

---

### Navigation
**`src/components/Navbar.jsx`**
- **Purpose**: Top navigation bar
- **Features**:
  - Links to Compare and Chat pages
  - Mobile-responsive hamburger menu
  - Active route highlighting
- **Backend**: None (UI only)

---

## Comparison Page (Retrieval Methods Comparison)

### Page Component
**`src/pages/ComparisonPage.jsx`**
- **Purpose**: Main page for comparing retrieval methods
- **State Management**:
  - `results`: Comparison results from API
  - `loading`: Loading state
  - `error`: Error messages
- **Functions**:
  - `handleCompare()`: Calls API and updates state
- **Backend API**: 
  - `POST /api/compare` (via `compareRetrievalMethods()` from `api.js`)
- **Backend Files**:
  - `comparison_api.py` → `compare_retrieval_methods()` function (line 79)
  - Uses `retrieval_comparison.py` → `compare_all_methods()`

---

### Form Component
**`src/components/ComparisonForm.jsx`**
- **Purpose**: Input form for comparison queries
- **Features**:
  - Query textarea
  - Top-K slider (5-50 results)
  - Submit button with loading state
- **Data Sent**:
  ```javascript
  {
    query: string,
    auto_extract_filters: true,
    manual_filters: null,
    top_k: number
  }
  ```
- **Backend API**: 
  - `POST /api/compare` (via `compareRetrievalMethods()`)
- **Backend Files**:
  - `comparison_api.py` → `compare_retrieval_methods()` (line 79)
  - `retrieval_comparison.py` → `compare_all_methods()`
  - `filter_extractor.py` → `extract_filters_from_query()`

---

### Results Display Component
**`src/components/ResultsDisplay.jsx`**
- **Purpose**: Display comparison results in multiple views
- **Features**:
  - Summary view (top 3 results per method)
  - Detailed view (all results with expandable details)
  - Performance metrics cards
  - Extracted filters display
  - Document links (S3 presigned URLs)
- **Data Structure**:
  ```javascript
  {
    data: {
      query: string,
      extracted_filters: object,
      methods: {
        method1: { results: [...], metrics: {...} },
        method2: { results: [...], metrics: {...} },
        ...
      }
    }
  }
  ```
- **Backend**: Receives data from `POST /api/compare`
- **Backend Files**:
  - `comparison_api.py` → `compare_retrieval_methods()` (line 79)
  - `comparison_api.py` → `add_document_urls()` (line 63) - Adds S3 presigned URLs

---

## Chat Page (AI Chat Interface)

### Chat Component
**`src/components/Chat.jsx`**
- **Purpose**: Interactive chat interface with RAG
- **State Management**:
  - `messages`: Conversation history
  - `input`: Current input text
  - `isLoading`: Loading state
  - `streamingStatus`: Real-time status updates
  - `uploadedFiles`: Files uploaded for context
- **Features**:
  - File upload (PDF, DOCX, TXT)
  - SSE (Server-Sent Events) streaming
  - Message history with sources
  - Source citations display
  - Auto-scroll to latest message
- **Backend APIs**:
  1. **File Upload**: `POST /api/chat/upload`
  2. **Chat Stream**: `POST /api/chat/stream`
- **Backend Files**:
  - `chat_api.py` → `chat_upload_file()` (line 260)
  - `chat_api.py` → `chat_stream()` (line 238)
  - Uses `retrieval_comparison.py` → `method5_hybrid_current()`
  - Uses `filter_extractor.py` → `extract_filters_from_query()`

---

## API Service Layer

### API Service
**`src/services/api.js`**
- **Purpose**: Centralized API communication layer
- **Base URL**: `http://localhost:5000` (configurable via `VITE_API_URL`)
- **Functions**:

#### 1. `compareRetrievalMethods(params)`
- **Endpoint**: `POST /api/compare`
- **Backend**: `comparison_api.py` → `compare_retrieval_methods()` (line 79)
- **Payload**:
  ```javascript
  {
    query: string,
    auto_extract_filters: boolean,
    manual_filters: object | null,
    top_k: number
  }
  ```

#### 2. `extractFilters(query)`
- **Endpoint**: `POST /api/extract-filters`
- **Backend**: `comparison_api.py` → `extract_filters()` (line 135)
- **Returns**: Extracted filters object

#### 3. `getTaxonomy()`
- **Endpoint**: `GET /api/taxonomy`
- **Backend**: `comparison_api.py` → `get_taxonomy()` (line 181)
- **Returns**: Available taxonomy values (regions, countries, sectors, beneficiaries)

#### 4. `healthCheck()`
- **Endpoint**: `GET /api/health`
- **Backend**: `comparison_api.py` → `health_check()` (line 219)

#### 5. `uploadFile(file)`
- **Endpoint**: `POST /api/chat/upload`
- **Backend**: `chat_api.py` → `chat_upload_file()` (line 260)
- **Payload**: FormData with file
- **Returns**: File metadata and extracted text

#### 6. `streamChatMessage(query, history, uploadedFiles, onEvent)`
- **Endpoint**: `POST /api/chat/stream`
- **Backend**: `chat_api.py` → `chat_stream()` (line 238)
- **Protocol**: Server-Sent Events (SSE)
- **Payload**:
  ```javascript
  {
    query: string,
    history: array,
    uploaded_files: array
  }
  ```
- **Event Types**:
  - `status`: Status updates
  - `answer`: Final answer with sources
  - `error`: Error messages
  - `done`: Stream complete

---

## Flask Template (Legacy/Alternative UI)

### Template File
**`new-rag/templates/comparison.html`**
- **Purpose**: Server-rendered HTML page for comparison
- **Features**:
  - Inline JavaScript (no React)
  - Direct API calls to `/api/compare`
  - Manual filters UI
  - Results grid display
  - Clickable document links
- **Backend API**: 
  - `POST /api/compare` (line 480 in template)
- **Backend Files**:
  - `comparison_api.py` → `compare_retrieval_methods()` (line 79)
  - `comparison_api.py` → `index()` (line 43) - Serves this template at `/`

---

## Backend API Endpoints Summary

### Comparison API (`comparison_api.py`)

| Endpoint | Method | Frontend Usage | Backend Function |
|----------|--------|----------------|-----------------|
| `/` | GET | Template render | `index()` (line 43) |
| `/api/compare` | POST | `ComparisonPage`, `comparison.html` | `compare_retrieval_methods()` (line 79) |
| `/api/extract-filters` | POST | Not currently used | `extract_filters()` (line 135) |
| `/api/taxonomy` | GET | Not currently used | `get_taxonomy()` (line 181) |
| `/api/health` | GET | Not currently used | `health_check()` (line 219) |

### Chat API (`chat_api.py`)

| Endpoint | Method | Frontend Usage | Backend Function |
|----------|--------|----------------|-----------------|
| `/api/chat/upload` | POST | `Chat.jsx` | `chat_upload_file()` (line 260) |
| `/api/chat/stream` | POST | `Chat.jsx` | `chat_stream()` (line 238) |
| `/api/chat/health` | GET | Not currently used | `chat_health()` (line 940) |

---

## Data Flow Examples

### Example 1: Comparison Query Flow
```
User Input (ComparisonForm)
  ↓
ComparisonPage.handleCompare()
  ↓
api.js.compareRetrievalMethods()
  ↓
POST /api/compare
  ↓
comparison_api.py.compare_retrieval_methods()
  ↓
retrieval_comparison.py.compare_all_methods()
  ↓
filter_extractor.py.extract_filters_from_query()
  ↓
Results with S3 URLs
  ↓
ResultsDisplay component
```

### Example 2: Chat Query Flow
```
User Input (Chat.jsx)
  ↓
Chat.handleSubmit()
  ↓
api.js.streamChatMessage()
  ↓
POST /api/chat/stream (SSE)
  ↓
chat_api.py.chat_stream()
  ↓
Query Classification (Nova Pro)
  ↓
retrieval_comparison.py.method5_hybrid_current()
  ↓
Relevance Filtering (Nova Pro)
  ↓
Final Answer Generation (Nova Pro)
  ↓
SSE Stream Events
  ↓
Chat.jsx event handler
  ↓
Message Display with Sources
```

### Example 3: File Upload Flow
```
User Selects File (Chat.jsx)
  ↓
Chat.handleFileUpload()
  ↓
api.js.uploadFile()
  ↓
POST /api/chat/upload (FormData)
  ↓
chat_api.py.chat_upload_file()
  ↓
File Extraction (PDF/DOCX/TXT)
  ↓
S3 Upload (optional)
  ↓
File Metadata Returned
  ↓
Chat.jsx adds to uploadedFiles state
```

---

## Key Backend Dependencies

### For Comparison Page:
- `retrieval_comparison.py` - Core retrieval logic
- `filter_extractor.py` - AI-powered filter extraction
- `deduplication.py` - Result deduplication (optional)

### For Chat Page:
- `retrieval_comparison.py` - Hybrid retrieval
- `filter_extractor.py` - Query filtering
- `chat_api.py` - Chat-specific logic
- AWS Bedrock (Nova Pro) - LLM inference
- AWS S3 - Document storage and presigned URLs

---

## UI Technology Stack

### React Frontend:
- **Framework**: React 18
- **Routing**: React Router v6
- **Styling**: Tailwind CSS
- **Build Tool**: Vite
- **State**: React Hooks (useState, useEffect)

### Flask Template:
- **Template Engine**: Jinja2
- **Styling**: Inline CSS
- **JavaScript**: Vanilla JS (no framework)

---

## Environment Configuration

### Frontend (`rag-frontend/.env`):
```env
VITE_API_URL=http://localhost:5000
```

### Backend (`new-rag/.env`):
```env
AWS_REGION=eu-north-1
S3_BUCKET=your-bucket-name
UPLOAD_BUCKET=your-upload-bucket
```

---

## File Structure Summary

```
rag-frontend/
├── src/
│   ├── main.jsx              # Entry point
│   ├── App.jsx                # Router & layout
│   ├── components/
│   │   ├── Navbar.jsx         # Navigation
│   │   ├── Chat.jsx            # Chat interface
│   │   ├── ComparisonForm.jsx # Comparison form
│   │   └── ResultsDisplay.jsx # Results display
│   ├── pages/
│   │   └── ComparisonPage.jsx # Comparison page
│   └── services/
│       └── api.js              # API service layer
│
new-rag/
├── templates/
│   └── comparison.html        # Flask template (alternative UI)
├── comparison_api.py          # Comparison endpoints
└── chat_api.py                # Chat endpoints
```

---

## Notes

1. **Two UI Options**: React frontend (modern) and Flask template (legacy)
2. **Shared Backend**: Both UIs use the same Flask API
3. **SSE Streaming**: Chat uses Server-Sent Events for real-time responses
4. **File Upload**: Chat supports PDF, DOCX, TXT files for context
5. **S3 Integration**: Both UIs display clickable document links via presigned URLs
6. **Source Filtering**: Chat filters sources based on citations and relevance scores

