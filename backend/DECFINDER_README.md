# Decfinder - Document Discovery System

## 📋 Overview

Decfinder is an AI-powered document discovery system that helps users find USAID documents stored in S3. It combines natural language search with intelligent metadata filtering to provide precise document retrieval.

## 🎯 Features

### 1. **AI-Based Search**
- Natural language queries (e.g., "health programs in Kenya from 2023")
- Automatic filter extraction from queries
- Intelligent understanding of user intent

### 2. **Manual Filters**
- **Region**: Filter by geographic region
- **Country**: Filter by specific countries
- **Sector**: Filter by development sectors
- **Fiscal Year**: Filter by fiscal year

### 3. **Document Listing**
- Paginated view of all documents
- Loads all documents from S3 on page load
- Efficient pagination (20 documents per page)

### 4. **Document Details**
Each document card displays:
- Title
- Summary (truncated)
- Region, Countries, Sectors, Fiscal Year, Document Date
- Direct S3 URL link to view/download document

## 🏗️ Architecture

### Backend (`decfinder_api.py`)

**Endpoints:**

1. **`GET /api/decfinder/list`** - List all documents with pagination
   - Query params: `page`, `per_page`, `region`, `country`, `sector`, `fiscal_year`
   - Returns: Paginated list of documents with metadata

2. **`POST /api/decfinder/search`** - Search documents with AI filters
   - Body: `{ query, filters, page, per_page }`
   - Returns: Search results with extracted filters and pagination

3. **`GET /api/decfinder/filters`** - Get available filter options
   - Returns: Lists of regions, countries, sectors, fiscal years from taxonomy

**Implementation Details:**
- Uses Pinecone metadata index for document retrieval
- Leverages `HybridRetriever` for search operations
- Uses `FilterExtractor` for AI-based filter extraction
- Applies taxonomy mappings for consistent filtering
- Generates presigned S3 URLs for document access

### Frontend (`Decfinder.jsx`)

**Components:**
- Search bar with natural language input
- AI-extracted filters display
- Manual filter dropdowns
- Document cards with metadata
- Pagination controls

**State Management:**
- `documents`: Current page of documents
- `filters`: Manual filter selections
- `searchQuery`: Natural language search query
- `pagination`: Current page and total counts
- `filterOptions`: Available filter values from taxonomy

## 🔄 Workflow

### Initial Load
1. Page loads → Calls `/api/decfinder/list?page=1`
2. Fetches filter options from `/api/decfinder/filters`
3. Displays first page of all documents

### Search Mode
1. User enters natural language query
2. Frontend sends to `/api/decfinder/search`
3. Backend extracts filters using AI (`FilterExtractor`)
4. Searches Pinecone metadata index with filters
5. Returns matching documents with extracted filters displayed

### Filter Mode
1. User selects manual filters
2. Clicks "Apply Filters"
3. Calls `/api/decfinder/list` with filter params
4. Returns filtered documents

## 🔍 Filter Logic

### AI-Based Filter Extraction
- Uses AWS Nova Pro to extract metadata from natural language
- Maps extracted values to standardized taxonomy
- Combines with manual filters (manual takes precedence)

### Pinecone Filter Construction
- **Region**: Exact match (`$eq`)
- **Country**: Array match (`$in`) - matches if country is in document's country array
- **Sectors**: Array match (`$in`) - matches if sector is in document's sectors array
- **Fiscal Year**: Array match (`$in`) - matches if fiscal year is in document's fiscal_year array
- **Document Date**: Regex match for year-only, exact match for full dates

### Multiple Filters
- Combined with `$and` operator
- All filters must match (AND logic across fields)
- Within a field, multiple values use OR logic (`$in`)

## 📊 Data Flow

```
User Query → FilterExtractor → Taxonomy Mapping → Pinecone Filter
                                                         ↓
User Filters → Direct Mapping → Pinecone Filter → Metadata Index Query
                                                         ↓
                                              Document Results
                                                         ↓
                                              Presigned S3 URLs
                                                         ↓
                                              Frontend Display
```

## 🚀 Usage

### Access Decfinder
Navigate to: `http://localhost:5173/decfinder`

### Search Examples
- "health programs in Kenya"
- "education initiatives from 2023"
- "agriculture projects in Sub-Saharan Africa"
- "women empowerment programs"

### Filter Examples
- Select "Sub-Saharan Africa" in Region
- Select "Kenya" in Country
- Select "Global Health" in Sector
- Select "FY2024" in Fiscal Year

## 🔧 Configuration

### Environment Variables
- `PINECONE_API_KEY`: Pinecone API key
- `S3_BUCKET`: S3 bucket name
- `METADATA_INDEX_NAME`: Pinecone metadata index name
- `AWS_REGION`: AWS region

### Dependencies
- `hybrid_retriever.py`: For search operations
- `filter_extractor.py`: For AI filter extraction
- `taxonomy_mappings_perfect.json`: For filter value standardization

## 📝 Notes

- Documents are deduplicated by `s3_key`
- Results are sorted by relevance score (for search) or alphabetically (for list)
- Presigned URLs expire after 1 hour
- Filter options are loaded from taxonomy mappings
- Supports pagination for large result sets

## 🎨 UI Features

- Clean, modern interface
- Responsive design
- Color-coded metadata tags
- Direct document access via presigned URLs
- Loading states and error handling
- Filter combination display







