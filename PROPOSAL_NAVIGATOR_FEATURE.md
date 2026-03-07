# Proposal Navigator Feature

## Overview

A new feature that allows users to navigate through nested folders in the S3 `i4di-proposals` bucket and query for documents where specific information is **NOT present**.

## Features

### 1. Folder Navigation
- Navigate through nested folder structure in S3
- View folders and files in the current directory
- Breadcrumb navigation for easy path tracking
- Support for deeply nested folder structures

### 2. Missing Information Query
- Search for documents in a specific folder that **do NOT contain** certain information
- Uses both sparse and dense Pinecone indexes for comprehensive search
- Compares folder contents with search results to identify missing information

## Architecture

### Backend API (`proposal_navigator_api.py`)

**Endpoints:**
- `GET /api/proposals/folders?path=<folder_path>` - List folders and files
- `POST /api/proposals/query-missing` - Find documents missing information
- `GET /api/proposals/health` - Health check

**Configuration:**
- `PROPOSAL_FOLDER` - S3 folder name (default: `i4di-proposals`)
- `PROPOSAL_SPARSE_INDEX` - Pinecone sparse index name (default: `index-proposal-sparse-ycflunf`)
- `PROPOSAL_DENSE_INDEX` - Pinecone dense index name (default: `index-proposal-dense-ycflunf`)

**How it works:**
1. Lists all documents in the specified folder from S3
2. Searches sparse and dense indexes for documents containing the query information
3. Returns documents that are in the folder but NOT in the search results

### Frontend Component (`ProposalNavigator.jsx`)

**Features:**
- Two-panel layout:
  - Left: Folder navigation with breadcrumbs
  - Right: Query interface for missing information
- Real-time folder browsing
- Visual indicators for documents with/without information
- File metadata display (size, last modified)

## Usage

### Accessing the Feature
Navigate to `/proposals` in the application or click "Proposals" in the navigation bar.

### Navigating Folders
1. Click on any folder to navigate into it
2. Use breadcrumbs to navigate back
3. Click "Back to Root" to return to the top level

### Querying for Missing Information
1. Navigate to the folder you want to search
2. Enter the information you're looking for (e.g., "budget information", "risk assessment")
3. Click "Find Missing Documents"
4. Results show:
   - Documents **without** the information (highlighted in yellow)
   - Documents **with** the information (for reference, in green)

## Example Use Cases

1. **Compliance Checking**: Find all proposals in a folder missing required budget information
2. **Quality Assurance**: Identify documents missing project timelines or risk assessments
3. **Documentation Gaps**: Discover which proposals lack specific sections or information

## Technical Details

### Pinecone Indexes
- Uses two separate indexes:
  - **Sparse Index**: Keyword-based search (BM25)
  - **Dense Index**: Semantic search (embeddings)
- Searches both indexes and combines results
- Filters results to only include documents in the target folder

### S3 Integration
- Lists objects using S3 paginator for efficient handling of large folders
- Uses delimiter-based listing to separate folders from files
- Retrieves file metadata (size, last modified) for display

### Error Handling
- Graceful fallback if Pinecone indexes are unavailable
- Clear error messages for user feedback
- Handles empty folders and missing documents

## Environment Variables

Add to your `.env` file (optional, defaults provided):

```bash
PROPOSAL_FOLDER=i4di-proposals
PROPOSAL_SPARSE_INDEX=index-proposal-sparse-ycflunf
PROPOSAL_DENSE_INDEX=index-proposal-dense-ycflunf
```

## Future Enhancements

Potential improvements:
- Download documents directly from the UI
- Batch operations on multiple documents
- Export query results
- Advanced filtering options
- Search history
- Bookmark frequently accessed folders





















